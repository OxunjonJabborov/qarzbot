#!/data/data/com.termux/files/usr/bin/bash
# Makes one database backup in ~/qarzbot-backups (keeps the newest 14)
# and, if BACKUP_TO_TELEGRAM=1 in .env, sends it to the bot owner's Telegram chat.
set -euo pipefail
REPO_DIR="$HOME/qarzbot"
BACKUP_DIR="$HOME/qarzbot-backups"
ENV_FILE="$REPO_DIR/.env"
KEEP=14

env_get() { grep -m1 "^$1=" "$ENV_FILE" 2>/dev/null | cut -d= -f2- || true; }

mkdir -p "$BACKUP_DIR"
file="$BACKUP_DIR/qarzbot-$(date +%F_%H%M).dump"
pg_dump -U postgres -Fc -f "$file" qarzbot
echo "$(date '+%F %T') zaxira saqlandi: $file"

# Remove only old backup files made by this script, keeping the newest $KEEP.
ls -1t "$BACKUP_DIR"/qarzbot-*.dump | tail -n +$((KEEP + 1)) | while read -r old; do rm -f -- "$old"; done

if [ "$(env_get BACKUP_TO_TELEGRAM)" = "1" ]; then
  token="$(env_get BOT_TOKEN)"
  owner="$(env_get OWNER_TELEGRAM_ID)"
  if curl -sS --fail -o /dev/null \
      --form-string "chat_id=$owner" \
      --form-string "caption=Qarz bot zaxira nusxasi: $(date '+%F %H:%M')" \
      -F "document=@$file" \
      "https://api.telegram.org/bot$token/sendDocument"; then
    echo "Telegram'ga yuborildi."
  else
    echo "Telegram'ga yuborib bo'lmadi (fayl telefonda saqlandi)."
  fi
fi
