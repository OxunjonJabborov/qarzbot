#!/data/data/com.termux/files/usr/bin/bash
# Run once in Termux:  bash ~/qarzbot/deploy/android/install.sh
# Safe to run again: it skips what is already done and never deletes data.
set -euo pipefail

REPO_DIR="$HOME/qarzbot"
LOG_DIR="$HOME/qarzbot-logs"
PGDATA="$PREFIX/var/lib/postgresql"
ENV_FILE="$REPO_DIR/.env"
ROOTFS="$PREFIX/var/lib/proot-distro/installed-rootfs/ubuntu"

say()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m!! %s\033[0m\n' "$*"; }
env_get() { grep -m1 "^$1=" "$ENV_FILE" 2>/dev/null | cut -d= -f2- || true; }

mkdir -p "$LOG_DIR"

say "1/7 Telefon tekshirilmoqda"
ARCH="$(uname -m)"
echo "Arxitektura: $ARCH"
if [ "$ARCH" != "aarch64" ]; then
  warn "Telefon 64-bit emas ($ARCH). O'rnatish ancha uzoq davom etadi (kutubxonalar kompilyatsiya qilinadi)."
fi

say "2/7 Termux paketlari yangilanmoqda (bir necha daqiqa)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get -y -o Dpkg::Options::=--force-confnew full-upgrade
apt-get -y -o Dpkg::Options::=--force-confnew install git postgresql proot-distro curl procps

say "3/7 PostgreSQL tayyorlanmoqda"
if [ ! -f "$PGDATA/PG_VERSION" ]; then
  mkdir -p "$PGDATA"
  initdb -D "$PGDATA" -U postgres --auth-local=trust --auth-host=scram-sha-256 -E UTF8 --no-locale
fi
if ! pg_ctl -D "$PGDATA" status >/dev/null 2>&1; then
  pg_ctl -D "$PGDATA" -l "$LOG_DIR/postgres.log" -w start
fi

say "4/7 Bot sozlamalari (.env)"
if [ -f "$ENV_FILE" ]; then
  echo ".env allaqachon bor, o'zgartirilmaydi."
  DB_PASSWORD="$(env_get DATABASE_URL | sed -E 's#^.*://qarzbot:([^@]*)@.*$#\1#')"
else
  echo "BotFather bergan tokenni joylang (uzoq bosing -> Paste) va Enter bosing:"
  while true; do
    read -r BOT_TOKEN
    [[ "$BOT_TOKEN" =~ ^[0-9]+:[A-Za-z0-9_-]{30,}$ ]] && break
    warn "Token noto'g'ri ko'rinishda. Qaytadan joylang:"
  done
  echo "O'zingizning Telegram ID raqamingizni yozing (faqat raqam) va Enter bosing:"
  while true; do
    read -r OWNER_ID
    [[ "$OWNER_ID" =~ ^[0-9]+$ ]] && break
    warn "Faqat raqam bo'lishi kerak. Qaytadan yozing:"
  done
  DB_PASSWORD="$(tr -dc 'A-Za-z0-9' </dev/urandom | head -c 32 || true)"
  umask 077
  cat > "$ENV_FILE" <<EOF
# Created by deploy/android/install.sh. Never share this file.
BOT_TOKEN=$BOT_TOKEN
OWNER_TELEGRAM_ID=$OWNER_ID
DATABASE_URL=postgresql+asyncpg://qarzbot:$DB_PASSWORD@127.0.0.1:5432/qarzbot
TIMEZONE=Asia/Tashkent
REMINDER_POLL_SECONDS=30
# 1 = send the daily database backup to the owner's Telegram chat, 0 = keep it only on the phone
BACKUP_TO_TELEGRAM=1
EOF
  umask 022
  echo ".env yaratildi."
fi

if [ -z "$DB_PASSWORD" ]; then
  warn ".env ichida DATABASE_URL topilmadi. Uni tekshiring va skriptni qayta ishga tushiring."
  exit 1
fi
if [ "$(psql -U postgres -d postgres -tAc "SELECT 1 FROM pg_roles WHERE rolname='qarzbot'")" = "1" ]; then
  psql -U postgres -d postgres -v ON_ERROR_STOP=1 -qc "ALTER ROLE qarzbot LOGIN PASSWORD '$DB_PASSWORD'"
else
  psql -U postgres -d postgres -v ON_ERROR_STOP=1 -qc "CREATE ROLE qarzbot LOGIN PASSWORD '$DB_PASSWORD'"
fi
if [ "$(psql -U postgres -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname='qarzbot'")" != "1" ]; then
  createdb -U postgres -O qarzbot qarzbot
fi

say "5/7 Ubuntu muhiti o'rnatilmoqda (10-30 daqiqa, internet tezligiga bog'liq)"
if [ ! -d "$ROOTFS/usr" ]; then
  proot-distro install ubuntu
fi
proot-distro login ubuntu --bind "$REPO_DIR:/qarzbot" -- bash /qarzbot/deploy/android/ubuntu_setup.sh

say "6/7 Telefon yonganda avtomatik ishga tushirish (Termux:Boot)"
mkdir -p "$HOME/.termux/boot"
cat > "$HOME/.termux/boot/qarzbot.sh" <<'EOF'
#!/data/data/com.termux/files/usr/bin/sh
termux-wake-lock
bash "$HOME/qarzbot/deploy/android/start.sh"
EOF
chmod +x "$HOME/.termux/boot/qarzbot.sh" "$REPO_DIR"/deploy/android/*.sh

say "7/7 Bot ishga tushirilmoqda"
bash "$REPO_DIR/deploy/android/start.sh"

say "Tayyor! Telegram'da botga /start yozib tekshiring."
echo "Holatni ko'rish:  bash ~/qarzbot/deploy/android/status.sh"
