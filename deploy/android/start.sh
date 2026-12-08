#!/data/data/com.termux/files/usr/bin/bash
# Starts PostgreSQL, the bot and the daily backup. Safe to run again: it skips what already runs.
set -u
REPO_DIR="$HOME/qarzbot"
LOG_DIR="$HOME/qarzbot-logs"
PGDATA="$PREFIX/var/lib/postgresql"
mkdir -p "$LOG_DIR"

running() { [ -f "$1" ] && kill -0 "$(cat "$1")" 2>/dev/null; }
rotate()  { [ -f "$1" ] && [ "$(wc -c <"$1")" -gt 5000000 ] && mv -f "$1" "$1.1"; true; }

termux-wake-lock

if ! pg_ctl -D "$PGDATA" status >/dev/null 2>&1; then
  rotate "$LOG_DIR/postgres.log"
  pg_ctl -D "$PGDATA" -l "$LOG_DIR/postgres.log" -w start || { echo "PostgreSQL ishga tushmadi: $LOG_DIR/postgres.log"; exit 1; }
fi

if running "$LOG_DIR/bot.pid"; then
  echo "Bot allaqachon ishlayapti."
else
  rotate "$LOG_DIR/bot.log"
  nohup proot-distro login ubuntu --bind "$REPO_DIR:/qarzbot" -- bash /qarzbot/deploy/android/run_bot.sh \
    >>"$LOG_DIR/bot.log" 2>&1 &
  echo $! >"$LOG_DIR/bot.pid"
  echo "Bot ishga tushirildi."
fi

if ! running "$LOG_DIR/backup.pid"; then
  nohup bash "$REPO_DIR/deploy/android/backup_loop.sh" >>"$LOG_DIR/backup.log" 2>&1 &
  echo $! >"$LOG_DIR/backup.pid"
fi
