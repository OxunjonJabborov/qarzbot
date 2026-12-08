#!/data/data/com.termux/files/usr/bin/bash
# Gets the newest code from GitHub (main branch) and restarts the bot. Data is kept.
set -euo pipefail
REPO_DIR="$HOME/qarzbot"

bash "$REPO_DIR/deploy/android/backup.sh" || echo "Ogohlantirish: zaxira olinmadi, davom etilmoqda."
bash "$REPO_DIR/deploy/android/stop.sh"
git -C "$REPO_DIR" pull --ff-only
chmod +x "$REPO_DIR"/deploy/android/*.sh
proot-distro login ubuntu --bind "$REPO_DIR:/qarzbot" -- bash /qarzbot/deploy/android/ubuntu_setup.sh
bash "$REPO_DIR/deploy/android/start.sh"
echo "Yangilandi."
