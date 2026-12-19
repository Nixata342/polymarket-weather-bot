#!/bin/bash
# Startup script for the Google Cloud VM: installs and runs the weather bot as a service.
set -e
apt-get update -y
apt-get install -y python3-requests curl
mkdir -p /opt/weatherbot
cd /opt/weatherbot
curl -fsSL https://raw.githubusercontent.com/Nixata342/polymarket-weather-bot/main/bot.py -o bot.py
cat > /etc/systemd/system/weatherbot.service <<'EOF'
[Unit]
Description=Polymarket weather bot (paper mode)
After=network-online.target
Wants=network-online.target

[Service]
WorkingDirectory=/opt/weatherbot
EnvironmentFile=-/opt/weatherbot/env
ExecStart=/usr/bin/python3 -u /opt/weatherbot/bot.py loop
Restart=always
RestartSec=30

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable weatherbot
systemctl restart weatherbot
