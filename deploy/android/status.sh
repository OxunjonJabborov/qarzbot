#!/data/data/com.termux/files/usr/bin/bash
# Shows whether everything runs, the last log lines and the latest backup.
LOG_DIR="$HOME/qarzbot-logs"
PGDATA="$PREFIX/var/lib/postgresql"
BACKUP_DIR="$HOME/qarzbot-backups"

if pg_ctl -D "$PGDATA" status >/dev/null 2>&1; then echo "PostgreSQL: ishlayapti"; else echo "PostgreSQL: TO'XTAGAN"; fi
if pgrep -f "qarzbot.main" >/dev/null; then echo "Bot:        ishlayapti"; else echo "Bot:        TO'XTAGAN"; fi
if pgrep -f "backup_loop.sh" >/dev/null; then echo "Zaxira:     yoqilgan"; else echo "Zaxira:     TO'XTAGAN"; fi
latest="$(ls -1t "$BACKUP_DIR"/qarzbot-*.dump 2>/dev/null | head -n 1)"
[ -n "$latest" ] || latest="hali yo'q"
echo "Oxirgi zaxira: $latest"
echo
echo "--- Bot logining oxirgi 15 qatori ---"
tail -n 15 "$LOG_DIR/bot.log" 2>/dev/null || echo "(log yo'q)"
