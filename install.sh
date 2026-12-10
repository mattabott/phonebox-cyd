#!/usr/bin/env bash
# Linux: runs the bridge as a systemd user service, next to PhoneBox's own (phonebox.service).
#   ./install.sh            install or update, and start
#   ./install.sh uninstall  stop and remove
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
UNIT="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/phonebox-cyd.service"

if [[ "${1:-}" == "uninstall" ]]; then
  systemctl --user disable --now phonebox-cyd.service 2>/dev/null || true
  rm -f "$UNIT"
  systemctl --user daemon-reload
  echo "removed"
  exit 0
fi

PY="$(command -v python3)" || { echo "python3 not found"; exit 1; }
"$PY" -c 'import serial' 2>/dev/null || {
  echo "pyserial is missing: sudo apt install python3-serial   (or: pip install --user pyserial)"; exit 1; }
if ! id -nG | grep -qwE 'dialout|uucp'; then
  echo "note: to open the serial port without root run  sudo usermod -aG dialout $USER  then log out and back in"
fi

mkdir -p "$(dirname "$UNIT")"
sed -e "s|@PYTHON@|$PY|" -e "s|@BRIDGE@|$DIR/bridge/phonebox_cyd_bridge.py|" "$DIR/systemd/phonebox-cyd.service" > "$UNIT"
systemctl --user daemon-reload
systemctl --user enable phonebox-cyd.service >/dev/null
systemctl --user restart phonebox-cyd.service
echo "installed: $UNIT"
echo "logs: journalctl --user -u phonebox-cyd -f"
