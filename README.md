# Polymarket weather bot — "day-before favorite"

## What the backtest found

Data: every resolved **"Highest temperature in <city> on <date>"** market on Polymarket from **Nov 6 to Dec 19, 2026**. That's 2,100 events across 49 cities and 23,100 temperature brackets. Hourly prices come from Polymarket's public price history. The forecasts are the archived GFS, ECMWF and best-match runs from Open-Meteo.

**1. Forecast model vs. the market: the forecast model LOSES.**
Free public forecasts, bias-corrected per city, scored worse than the market itself (Brier 0.072 vs 0.056). Trading where the model disagreed with the price returned **−16% to −21% per trade**. The market already prices the weather models better than a simple model can.

**2. Market structure: the favorite is underpriced the day before.**
At about **noon local time on the day before** the target date, the leading bracket wins more often than its price implies when it trades between **60¢ and 80¢**:

| Rule | Trades | Win rate | Avg cost | Return/trade |
|---|---|---|---|---|
| Leader 60–80¢ at noon, day before, +2¢ cost | 235 | 75.3% | 67.4¢ | **+11.6%** |
| same, +3¢ cost | 235 | 75.3% | 68.4¢ | +10.0% |
| same, +4¢ cost | 235 | 75.3% | 69.4¢ | +8.4% |
| Leader 65–80¢, +2¢ cost | 105 | 82.9% | 71.5¢ | +15.9% |
| Leader 55–85¢ at local midnight, +2¢ cost | 700 | 69.6% | 65.7¢ | +6.0% |

Main rule, week by week (+2¢ cost): **+25%, +23%, +1%, +5%, +17%, +4%, +22%**. Every week was positive. Nov came in at +11.9% and Dec at +11.4%. Most cities were positive, so the result isn't coming from one city.

This matches published research: on Polymarket, favorites tend to be slightly underpriced and longshots slightly overpriced.

## Honest caveats
- **It's only 44 days of data**, and I tested about 20 variants to find this rule. Some of the edge could be luck from the search. Adjacent hours and price bands also come out positive, which helps, but it isn't proof.
- **Prices in the history are hourly marks, not guaranteed fills.** Live spreads on leaders are about 2¢. The cost column assumes you pay that.
- **Edges like this fade** once people notice them.
- **Expect about 5 signals per day.** At $50 per trade the backtest implies roughly **+$800/month**. Treat **$300–600** as the realistic range. It could also be zero.

## How to run

```
pip install requests
python bot.py loop        # scans every 15 min, records PAPER trades, settles them
python bot.py report      # win rate, profit, ROI so far
```

Leave it running for **2–3 weeks in paper mode**. Only consider real money if `report` shows the win rate clearly above the average price paid.

Optional phone alerts: create a Telegram bot with @BotFather, then set
`TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` before running.

When a signal appears, you place it yourself: **Buy Yes, Limit, at the ask shown (never above 80¢)**. The bot never trades with your money.

## Settings (top of bot.py)
`MIN_PRICE` 0.60, `MAX_PRICE` 0.80, local window 10:00–14:00 on the day before, `STAKE_USD` 50 for paper accounting.
