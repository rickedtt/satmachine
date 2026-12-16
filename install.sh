#!/usr/bin/env bash
# SATMACHINE installer for Linux (Debian/Ubuntu, Fedora, Arch, openSUSE). Receive only.
#   ./install.sh                     install system packages, the program, menu entry and autostart
#   ./install.sh --no-system         skip distro packages and udev changes (no sudo)
#   ./install.sh --no-autostart      do not start the station engine at login
#   ./install.sh --with-bridge       build the PD decoder bridge with cargo (Rust) into the station tools folder
#   ./install.sh --qsstv FILE|URL    add the optional QSSTV AppImage (SHA-256 checked) for extra modes/DRM
set -euo pipefail
cd "$(dirname "$0")"
QSSTV_SHA256=f0b975a2163863d23f0cc0852b2a94c37ca1b2b86dcc3b14cc94c0fb6560ef0a
SYSTEM=1 AUTOSTART=1 BRIDGE=0 QSSTV=""
while [ $# -gt 0 ]; do
  case "$1" in
    --no-system) SYSTEM=0;; --no-autostart) AUTOSTART=0;; --with-bridge) BRIDGE=1;;
    --qsstv) QSSTV="${2:?--qsstv needs a file or URL}"; shift;;
    -h|--help) sed -n '2,8p' "$0"; exit 0;;
    *) echo "unknown option $1" >&2; exit 2;;
  esac; shift
done
say(){ printf '\033[1;36m==>\033[0m %s\n' "$*"; }
[ "$(id -u)" -ne 0 ] || { echo "Run as your normal user (sudo is used only where needed)." >&2; exit 1; }
SUDO=sudo; command -v sudo >/dev/null || SUDO=""
. /etc/os-release
FAMILY=" ${ID:-} ${ID_LIKE:-} "

if [ "$SYSTEM" = 1 ]; then
  say "Installing system packages for ${PRETTY_NAME:-$ID}"
  case "$FAMILY" in
    *" debian "*|*" ubuntu "*)
      $SUDO apt-get update
      $SUDO apt-get install -y python3 python3-venv pipx rtl-sdr libportaudio2 libsndfile1 bubblewrap libxcb-cursor0 libegl1 alsa-utils
      if ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then
        $SUDO apt-get install -y python3.11 python3.11-venv || { echo "Python 3.11 or newer is required (Ubuntu 22.04: enable the jammy-updates/universe repositories)." >&2; exit 1; }
      fi;;
    *" fedora "*|*" rhel "*)
      $SUDO dnf install -y python3 pipx rtl-sdr portaudio libsndfile bubblewrap xcb-util-cursor alsa-utils;;
    *" arch "*)
      $SUDO pacman -S --needed --noconfirm python python-pipx rtl-sdr portaudio libsndfile bubblewrap xcb-util-cursor alsa-utils;;
    *" suse "*|*" opensuse "*)
      $SUDO zypper --non-interactive install python3 python3-pipx rtl-sdr portaudio libsndfile1 bubblewrap libxcb-cursor0 alsa-utils;;
    *) echo "Unknown distribution '$ID': install Python 3.11+, pipx, rtl-sdr, PortAudio, libsndfile, bubblewrap and xcb-util-cursor yourself, then rerun with --no-system." >&2; exit 1;;
  esac

  if ! ls /etc/udev/rules.d/*rtl* /usr/lib/udev/rules.d/*rtl* /lib/udev/rules.d/*rtl* >/dev/null 2>&1; then
    say "Adding RTL-SDR udev rule (lets your user open the dongle)"
    printf 'SUBSYSTEM=="usb", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838", MODE="0660", TAG+="uaccess"\nSUBSYSTEM=="usb", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2832", MODE="0660", TAG+="uaccess"\n' | $SUDO tee /etc/udev/rules.d/20-rtlsdr.rules >/dev/null
    $SUDO udevadm control --reload-rules && $SUDO udevadm trigger || true
  fi
  if ! grep -qs dvb_usb_rtl28xxu /etc/modprobe.d/*.conf /usr/lib/modprobe.d/*.conf; then
    say "Blacklisting the DVB-T TV driver so the dongle is free for SDR use"
    printf 'blacklist dvb_usb_rtl28xxu\nblacklist rtl2832\nblacklist rtl2830\n' | $SUDO tee /etc/modprobe.d/blacklist-rtl-sdr.conf >/dev/null
    $SUDO modprobe -r dvb_usb_rtl28xxu 2>/dev/null || true
  fi
fi

PY=""
for p in python3.13 python3.12 python3.11 python3; do
  if command -v "$p" >/dev/null && "$p" -c 'import sys; sys.exit(sys.version_info < (3, 11))'; then PY=$(command -v "$p"); break; fi
done
[ -n "$PY" ] || { echo "Python 3.11 or newer is required." >&2; exit 1; }
command -v pipx >/dev/null || { echo "pipx is required (install it, or rerun without --no-system)." >&2; exit 1; }

say "Installing SATMACHINE with pipx ($PY)"
pipx install --force --python "$PY" .
pipx ensurepath >/dev/null 2>&1 || true
BIN="${PIPX_BIN_DIR:-$HOME/.local/bin}/satmachine"
[ -x "$BIN" ] || BIN=$(command -v satmachine)

say "Adding the menu entry and icon"
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
install -Dm644 satmachine/gui/icon.png "$DATA/icons/hicolor/256x256/apps/satmachine.png"
install -d "$DATA/applications"
sed "s|^Exec=satmachine|Exec=$BIN|" packaging/linux/satmachine.desktop > "$DATA/applications/satmachine.desktop"
command -v update-desktop-database >/dev/null && update-desktop-database "$DATA/applications" || true

STATION_HOME=$("$BIN" home)
mkdir -p "$STATION_HOME/tools"

if [ "$BRIDGE" = 1 ]; then
  command -v cargo >/dev/null || { echo "--with-bridge needs Rust (cargo): https://rustup.rs" >&2; exit 1; }
  say "Building the PD decoder bridge"
  cargo build --release --manifest-path tools/decoder-bridge/Cargo.toml
  install -m755 tools/decoder-bridge/target/release/sstv-decoder-bridge "$STATION_HOME/tools/"
fi

if [ -n "$QSSTV" ]; then
  say "Adding QSSTV (optional decoder)"
  WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
  case "$QSSTV" in http*://*) curl -fL --proto '=https' -o "$WORK/qsstv.AppImage" "$QSSTV";; *) cp "$QSSTV" "$WORK/qsstv.AppImage";; esac
  echo "$QSSTV_SHA256  $WORK/qsstv.AppImage" | sha256sum -c - || { echo "QSSTV AppImage checksum mismatch; not installed." >&2; exit 1; }
  chmod +x "$WORK/qsstv.AppImage"
  (cd "$WORK" && ./qsstv.AppImage --appimage-extract >/dev/null)
  rm -rf "$STATION_HOME/tools/qsstv"; mv "$WORK/squashfs-root" "$STATION_HOME/tools/qsstv"
fi

"$BIN" doctor || true
if [ "$AUTOSTART" = 1 ]; then say "Starting the station engine at login"; "$BIN" autostart on; fi
say "Done. Open SATMACHINE from the menu (or run: satmachine). Set your station location in the Settings tab."
[ "$SYSTEM" = 1 ] && echo "If the dongle was plugged in before installing, unplug and replug it once."
