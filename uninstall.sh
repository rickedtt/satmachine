#!/usr/bin/env bash
# Remove the SATMACHINE program, menu entry and autostart. Station data (settings, recordings,
# images, databases) is always kept; the script prints where it is.
set -uo pipefail
BIN=$(command -v satmachine || echo "${PIPX_BIN_DIR:-$HOME/.local/bin}/satmachine")
if [ -x "$BIN" ]; then
  HOME_DIR=$("$BIN" home 2>/dev/null)
  "$BIN" autostart off || true
  "$BIN" stop || true
fi
pipx uninstall satmachine || true
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
rm -f "$DATA/applications/satmachine.desktop" "$DATA/icons/hicolor/256x256/apps/satmachine.png"
echo "SATMACHINE removed. Station data kept in: ${HOME_DIR:-$DATA/satmachine}"
echo "System packages, the RTL-SDR udev rule and the DVB blacklist were left in place."
