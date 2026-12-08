#!/data/data/com.termux/files/usr/bin/bash
# Makes a backup every day at 03:00. If the last backup is older than a day
# (for example the phone was off), it makes one right away.
BACKUP_DIR="$HOME/qarzbot-backups"
BACKUP="$HOME/qarzbot/deploy/android/backup.sh"

sleep 120  # give the bot and the database time to start
if [ -z "$(find "$BACKUP_DIR" -name 'qarzbot-*.dump' -mmin -1440 2>/dev/null | head -n 1)" ]; then
  bash "$BACKUP"
fi

while true; do
  now="$(date +%s)"
  next="$(date -d '03:00' +%s)"
  [ "$next" -le "$now" ] && next="$(date -d 'tomorrow 03:00' +%s)"
  sleep $((next - now))
  bash "$BACKUP"
done
