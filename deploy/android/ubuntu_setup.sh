#!/bin/bash
# Runs inside the Ubuntu (proot-distro) environment. Called by install.sh and update.sh.
# Installs Python 3.12 with uv and the bot into /opt/qarzbot-venv. Safe to run again.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive

apt-get update -y
apt-get install -y --no-install-recommends ca-certificates curl
if [ "$(uname -m)" != "aarch64" ]; then
  # No ready-made packages for 32-bit ARM: some libraries are compiled on the phone.
  apt-get install -y --no-install-recommends build-essential
fi

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 INSTALLER_NO_MODIFY_PATH=1 sh
fi

export UV_PYTHON_INSTALL_DIR=/opt/uv-python
if [ ! -x /opt/qarzbot-venv/bin/python ]; then
  uv venv --python 3.12 /opt/qarzbot-venv
fi
uv pip install --python /opt/qarzbot-venv/bin/python --reinstall-package qarzbot /qarzbot

cd /qarzbot
/opt/qarzbot-venv/bin/alembic upgrade head
echo "Ubuntu tomoni tayyor."
