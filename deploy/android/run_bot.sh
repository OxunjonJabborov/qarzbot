#!/bin/bash
# Runs inside Ubuntu (proot-distro). Keeps the bot alive: if it stops, it starts again.
cd /qarzbot || exit 1
while true; do
  if /opt/qarzbot-venv/bin/alembic upgrade head; then
    /opt/qarzbot-venv/bin/python -m qarzbot.main
  fi
  echo "$(date '+%F %T') bot to'xtadi, 15 soniyadan keyin qayta ishga tushadi"
  sleep 15
done
