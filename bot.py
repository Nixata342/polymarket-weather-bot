#!/usr/bin/env python3
"""
Polymarket weather bot: "day-before favorite" strategy (paper mode).

The idea comes from a backtest on 2,100 resolved "Highest temperature in <city>
on <date>" markets (Nov 6 - Dec 19, 2026):

    Around noon local time on the day BEFORE the target date, the leading
    temperature bracket is underpriced when it trades between 60c and 80c.
    It won 75% of the time while costing about 67c (incl. 2c spread/slippage):
    about +10-12% return per trade, positive in all 7 weeks tested.

What this bot does:
  scan    - find open markets where the rule triggers right now, print the signal,
            optionally send a Telegram alert, and record it as a PAPER trade.
  settle  - check resolved markets and mark paper trades as won/lost.
  report  - show paper results (trades, win rate, profit).
  loop    - scan + settle every N minutes, forever.

It never places real orders. You place them yourself, as limit orders.

Usage:
  pip install requests
  python bot.py loop                # runs every 15 minutes
  python bot.py scan                # one scan
  python bot.py settle && python bot.py report

Optional Telegram alerts: set TELEGRAM_TOKEN and TELEGRAM_CHAT_ID environment variables.
"""
import csv
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone, date
from zoneinfo import ZoneInfo

import requests

# ---------------------------------------------------------------- settings
MIN_PRICE = 0.60        # only buy the leader if its ask is >= this
MAX_PRICE = 0.80        # ... and <= this
WINDOW_START_H = 10     # local hour on the day before the target date
WINDOW_END_H = 14       # local hour (exclusive)
STAKE_USD = 50.0        # paper stake per trade
SCAN_EVERY_MIN = 15
TRADES_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "paper_trades.csv")

GAMMA = "https://gamma-api.polymarket.com"
CLOB = "https://clob.polymarket.com"

CITY_TZ = {
    "manila": "Asia/Manila", "karachi": "Asia/Karachi", "qingdao": "Asia/Shanghai",
    "guangzhou": "Asia/Shanghai", "kuala-lumpur": "Asia/Kuala_Lumpur", "busan": "Asia/Seoul",
    "shenzhen": "Asia/Shanghai", "chengdu": "Asia/Shanghai", "wuhan": "Asia/Shanghai",
    "beijing": "Asia/Shanghai", "chongqing": "Asia/Shanghai", "taipei": "Asia/Taipei",
    "singapore": "Asia/Singapore", "shanghai": "Asia/Shanghai", "tokyo": "Asia/Tokyo",
    "wellington": "Pacific/Auckland", "seoul": "Asia/Seoul", "panama-city": "America/Panama",
    "mexico-city": "America/Mexico_City", "san-francisco": "America/Los_Angeles",
    "los-angeles": "America/Los_Angeles", "denver": "America/Denver",
    "seattle": "America/Los_Angeles", "toronto": "America/Toronto",
    "buenos-aires": "America/Argentina/Buenos_Aires", "sao-paulo": "America/Sao_Paulo",
    "houston": "America/Chicago", "austin": "America/Chicago", "chicago": "America/Chicago",
    "miami": "America/New_York", "atlanta": "America/New_York", "dallas": "America/Chicago",
    "nyc": "America/New_York", "cape-town": "Africa/Johannesburg", "jeddah": "Asia/Riyadh",
    "helsinki": "Europe/Helsinki", "amsterdam": "Europe/Amsterdam", "istanbul": "Europe/Istanbul",
    "moscow": "Europe/Moscow", "madrid": "Europe/Madrid", "milan": "Europe/Rome",
    "tel-aviv": "Asia/Jerusalem", "munich": "Europe/Berlin", "lucknow": "Asia/Kolkata",
    "ankara": "Europe/Istanbul", "paris": "Europe/Paris", "london": "Europe/London",
    "warsaw": "Europe/Warsaw", "hong-kong": "Asia/Hong_Kong",
}

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august",
     "september", "october", "november", "december"], start=1)}

FIELDS = ["opened_utc", "slug", "city", "target_date", "bracket", "token_id",
          "price", "stake", "shares", "status", "pnl"]


# ---------------------------------------------------------------- helpers
def parse_slug(slug):
    """'highest-temperature-in-nyc-on-december-15-2026' -> ('nyc', date(2026,12,15))"""
    m = re.match(r"highest-temperature-in-(.+)-on-([a-z]+)-(\d{1,2})-(\d{4})$", slug)
    if not m or m.group(2) not in MONTHS:
        return None, None
    return m.group(1), date(int(m.group(4)), MONTHS[m.group(2)], int(m.group(3)))


def in_window(city, target, now_utc):
    """True if 'now' is between WINDOW_START_H and WINDOW_END_H local time on the day before target."""
    tz = CITY_TZ.get(city)
    if not tz:
        return False
    local = now_utc.astimezone(ZoneInfo(tz))
    return local.date() == target - timedelta(days=1) and WINDOW_START_H <= local.hour < WINDOW_END_H


def get(url, params=None):
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, timeout=20)
            if r.status_code == 200:
                return r.json()
        except requests.RequestException:
            pass
        time.sleep(2 * (attempt + 1))
    return None


def fnum(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def pick_leader(markets):
    """Return (market, ask) for the bracket with the highest price, using the midpoint to rank."""
    best, best_mid = None, -1.0
    for m in markets:
        bid, ask = fnum(m.get("bestBid")), fnum(m.get("bestAsk"))
        last = fnum(m.get("lastTradePrice"))
        mid = (bid + ask) / 2 if bid is not None and ask is not None else (last or 0)
        if mid > best_mid:
            best, best_mid = m, mid
    if not best:
        return None, None
    return best, fnum(best.get("bestAsk"))


def ask_depth(token_id, max_price):
    """USD available to buy at or below max_price, from the live order book."""
    book = get(f"{CLOB}/book", {"token_id": token_id})
    if not book:
        return None
    return sum(float(a["price"]) * float(a["size"]) for a in book.get("asks", [])
               if float(a["price"]) <= max_price)


def load_trades():
    if not os.path.exists(TRADES_FILE):
        return []
    with open(TRADES_FILE, newline="") as f:
        return list(csv.DictReader(f))


def save_trades(rows):
    with open(TRADES_FILE, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def alert(text):
    print(text)
    token, chat = os.environ.get("TELEGRAM_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    if token and chat:
        try:
            requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                          data={"chat_id": chat, "text": text}, timeout=15)
        except requests.RequestException:
            pass


# ---------------------------------------------------------------- commands
def open_events():
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    events, offset = [], 0
    while True:
        page = get(f"{GAMMA}/events", {"tag_slug": "highest-temperature", "closed": "false",
                                       "end_date_min": now, "limit": 100, "offset": offset})
        if not page:
            break
        events += page
        if len(page) < 100:
            break
        offset += 100
    return events


def scan():
    now = datetime.now(timezone.utc)
    trades = load_trades()
    seen = {t["slug"] for t in trades}
    found = 0
    for ev in open_events():
        slug = ev.get("slug", "")
        city, target = parse_slug(slug)
        if not city or slug in seen or not in_window(city, target, now):
            continue
        leader, ask = pick_leader(ev.get("markets", []))
        if leader is None or ask is None or not (MIN_PRICE <= ask <= MAX_PRICE):
            continue
        token = json.loads(leader.get("clobTokenIds") or "[]")[0]
        depth = ask_depth(token, ask + 0.01)
        shares = round(STAKE_USD / ask, 2)
        trades.append({"opened_utc": now.strftime("%Y-%m-%d %H:%M"), "slug": slug, "city": city,
                       "target_date": target.isoformat(), "bracket": leader.get("groupItemTitle"),
                       "token_id": token, "price": f"{ask:.3f}", "stake": f"{STAKE_USD:.2f}",
                       "shares": shares, "status": "open", "pnl": ""})
        found += 1
        depth_txt = f"${depth:,.0f} available at <= {ask + 0.01:.2f}" if depth is not None else "depth unknown"
        alert(f"SIGNAL {city} {target}: BUY YES '{leader.get('groupItemTitle')}' "
              f"limit {ask:.2f} ({depth_txt}). https://polymarket.com/event/{slug}")
    save_trades(trades)
    print(f"[{now:%H:%M} UTC] scan done, {found} new signal(s)")


def settle():
    trades = load_trades()
    changed = 0
    for t in trades:
        if t["status"] != "open":
            continue
        ev = get(f"{GAMMA}/events", {"slug": t["slug"]})
        if not ev or not ev[0].get("closed"):
            continue
        for m in ev[0].get("markets", []):
            if json.loads(m.get("clobTokenIds") or "[]")[:1] == [t["token_id"]]:
                won = json.loads(m.get("outcomePrices") or "[0,0]")[0] in ("1", 1)
                stake, shares = float(t["stake"]), float(t["shares"])
                t["status"] = "won" if won else "lost"
                t["pnl"] = f"{(shares - stake) if won else -stake:.2f}"
                changed += 1
    save_trades(trades)
    print(f"settled {changed} trade(s)")


def report():
    trades = load_trades()
    done = [t for t in trades if t["status"] in ("won", "lost")]
    open_ = [t for t in trades if t["status"] == "open"]
    if not done:
        print(f"no settled trades yet ({len(open_)} open)")
        return
    pnl = sum(float(t["pnl"]) for t in done)
    staked = sum(float(t["stake"]) for t in done)
    wins = sum(t["status"] == "won" for t in done)
    print(f"settled: {len(done)}  open: {len(open_)}")
    print(f"win rate: {wins / len(done):.1%}  (break-even ~ average price "
          f"{sum(float(t['price']) for t in done) / len(done):.2f})")
    print(f"profit: ${pnl:,.2f} on ${staked:,.2f} staked  ->  ROI {pnl / staked:+.1%}")


def loop():
    while True:
        try:
            settle()
            scan()
        except Exception as e:  # keep running through network hiccups
            print("error:", e)
        time.sleep(SCAN_EVERY_MIN * 60)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "loop"
    def run_once():  # one settle + scan, for schedulers like GitHub Actions or cron
        settle()
        scan()
        report()
    {"scan": scan, "settle": settle, "report": report, "loop": loop,
     "run": run_once}.get(cmd, loop)()
