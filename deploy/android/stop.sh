#!/data/data/com.termux/files/usr/bin/bash
# Stops the bot and the backup loop. Add "--all" to stop PostgreSQL too. No data is deleted.
LOG_DIR="$HOME/qarzbot-logs"
PGDATA="$PREFIX/var/lib/postgresql"

for name in backup bot; do
  if [ -f "$LOG_DIR/$name.pid" ]; then
    kill "$(cat "$LOG_DIR/$name.pid")" 2>/dev/null
    rm -f "$LOG_DIR/$name.pid"
  fi
done
pkill -f "deploy/android/run_bot.sh" 2>/dev/null
pkill -f "deploy/android/backup_loop.sh" 2>/dev/null
pkill -INT -f "qarzbot.main" 2>/dev/null
sleep 3
pkill -f "qarzbot.main" 2>/dev/null
echo "Bot to'xtatildi."

if [ "${1:-}" = "--all" ]; then
  pg_ctl -D "$PGDATA" -m fast stop && echo "PostgreSQL to'xtatildi."
  termux-wake-unlock
fi
