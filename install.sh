#!/usr/bin/env bash
# SATMACHINE installer for Linux (Debian/Ubuntu, Fedora, Arch, openSUSE). Receive only.
#   ./install.sh                     install system packages, the program, menu entry and autostart
#   ./install.sh --no-system         skip distro packages and udev changes (no sudo)
#   ./install.sh --no-autostart      do not start the station engine at login
#   ./install.sh --with-bridge       build the PD decoder bridge with cargo (Rust) into the station tools folder
#   ./install.sh --qsstv FILE|URL    add the optional QSSTV AppImage (SHA-256 checked) for extra modes/DRM
#   ./install.sh --grid LOCATOR      set the station location from a Maidenhead grid square (e.g. EM10dg);
#                                    without it you are asked once (Enter skips; never asked when not on a terminal)
set -euo pipefail
cd "$(dirname "$0")"
QSSTV_SHA256=f0b975a2163863d23f0cc0852b2a94c37ca1b2b86dcc3b14cc94c0fb6560ef0a
SYSTEM=1 AUTOSTART=1 BRIDGE=0 QSSTV="" GRID="${SATMACHINE_GRID:-}"
while [ $# -gt 0 ]; do
  case "$1" in
    --no-system) SYSTEM=0;; --no-autostart) AUTOSTART=0;; --with-bridge) BRIDGE=1;;
    --qsstv) QSSTV="${2:?--qsstv needs a file or URL}"; shift;;
    --grid) GRID="${2:?--grid needs a Maidenhead locator}"; shift;;
    -h|--help) sed -n '2,10p' "$0"; exit 0;;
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
      $SUDO dnf install -y --refresh python3 pipx rtl-sdr portaudio libsndfile bubblewrap xcb-util-cursor alsa-utils;;
    *" arch "*)
      PKGS="python python-pipx rtl-sdr portaudio libsndfile bubblewrap xcb-util-cursor alsa-utils soapysdr"
      PACMAN_YES=""; [ -t 0 ] || PACMAN_YES=--noconfirm
      if command -v omarchy >/dev/null 2>&1 || grep -qis '^\(ID\|NAME\|PRETTY_NAME\)=.*omarchy' /etc/os-release; then
        # Omarchy: system upgrades belong to 'omarchy update' (a pacman hook blocks direct ones, and it
        # needs 10 GiB free). Don't upgrade here: install only what is missing, against the current database.
        MISSING=$(pacman -T $PKGS || true)
        if [ -z "$MISSING" ]; then
          say "Omarchy: all required packages are already installed"
        else
          say "Omarchy: installing $(echo $MISSING)"
          LOG=$(mktemp)
          $SUDO env OMARCHY_ALLOW_DIRECT_PACMAN=1 pacman -S --needed $PACMAN_YES $MISSING 2>&1 | tee "$LOG" || true
          if [ -n "$(pacman -T $MISSING || true)" ]; then
            if grep -qiE "404|failed retrieving file|could not satisfy|conflicting files|not found" "$LOG"; then
              echo "The package database is older than the mirrors. Run 'omarchy update' first, then rerun ./install.sh." >&2
            else
              echo "pacman could not install: $(echo $MISSING). Install them yourself, then rerun ./install.sh --no-system." >&2
            fi
            rm -f "$LOG"; exit 1
          fi
          rm -f "$LOG"
        fi
      else
        # Arch does not support partial upgrades: sync and upgrade together (-Syu), or a stale package
        # database makes pacman fetch versions the mirrors have already dropped (404) or hit file
        # conflicts. On a terminal, pacman shows the upgrade and asks before going ahead.
        $SUDO pacman -Syu --needed $PACMAN_YES $PKGS || {
          echo "pacman could not update the system and install the packages. Run 'sudo pacman -Syu' on its own," >&2
          echo "fix anything it reports (for example a file conflict after an earlier partial upgrade), then rerun ./install.sh." >&2
          exit 1; }
      fi;;
    *" suse "*|*" opensuse "*)
      $SUDO zypper --non-interactive refresh
      $SUDO zypper --non-interactive install python3 python3-pipx rtl-sdr portaudio libsndfile1 bubblewrap libxcb-cursor0 alsa-utils;;
    *) echo "Unknown distribution '$ID': install Python 3.11+, pipx, rtl-sdr, PortAudio, libsndfile, bubblewrap and xcb-util-cursor yourself, then rerun with --no-system." >&2; exit 1;;
  esac

  # Other receivers (Airspy, HackRF, SDRplay, LimeSDR, bladeRF, PlutoSDR, ...) through SoapySDR.
  # Best effort, one package at a time: names differ between releases and none is required for RTL-SDR.
  say "Adding SoapySDR support for receivers other than RTL-SDR (optional)"
  case "$FAMILY" in
    *" debian "*|*" ubuntu "*) SOAPY="soapysdr-tools python3-soapysdr python3-numpy soapysdr-module-all soapysdr0.8-module-all"; PM="$SUDO apt-get install -y";;
    *" fedora "*|*" rhel "*) SOAPY="SoapySDR python3-SoapySDR python3-numpy soapy-rtlsdr soapy-airspy soapy-hackrf soapy-lms7 soapy-uhd"; PM="$SUDO dnf install -y";;
    *" arch "*) SOAPY="soapysdr python-numpy soapyrtlsdr soapyhackrf soapyairspy soapylms7 soapyuhd"; PM="$SUDO env OMARCHY_ALLOW_DIRECT_PACMAN=1 pacman -S --needed --noconfirm";;
    *" suse "*|*" opensuse "*) SOAPY="soapy-sdr python3-SoapySDR python3-numpy soapysdr0.8-module-rtlsdr soapysdr0.8-module-airspy soapysdr0.8-module-hackrf soapysdr0.8-module-lms7"; PM="$SUDO zypper --non-interactive install";;
  esac
  for pkg in $SOAPY; do $PM "$pkg" >/dev/null 2>&1 || echo "  (package $pkg not available here; skipped)"; done

  # SDRplay (RSP1/1A/1B/2/duo/dx/dx-R2): needs the SDRplay API 3.x, which only sdrplay.com may
  # distribute (it asks you to accept its licence), plus the SoapySDRPlay3 module built against it.
  SDRPLAY_API=$(ls /usr/local/lib/libsdrplay_api.so* /usr/lib/libsdrplay_api.so* /usr/lib64/libsdrplay_api.so* 2>/dev/null | head -n1 || true)
  SDRPLAY_USB=$(grep -lsx 1df7 /sys/bus/usb/devices/*/idVendor 2>/dev/null | head -n1 || true)
  SDRPLAY_MOD=$(ls /usr/lib*/SoapySDR/modules*/libsdrPlaySupport.so /usr/lib/*/SoapySDR/modules*/libsdrPlaySupport.so /usr/local/lib*/SoapySDR/modules*/libsdrPlaySupport.so 2>/dev/null | head -n1 || true)
  if [ -n "$SDRPLAY_API" ] && [ -z "$SDRPLAY_MOD" ]; then
    say "SDRplay API found: building the SoapySDRPlay3 module"
    case "$FAMILY" in
      *" debian "*|*" ubuntu "*) BUILD="git cmake g++ libsoapysdr-dev";;
      *" fedora "*|*" rhel "*) BUILD="git cmake gcc-c++ SoapySDR-devel";;
      *" arch "*) BUILD="git cmake gcc make";;
      *" suse "*|*" opensuse "*) BUILD="git cmake gcc-c++ soapy-sdr-devel";;
    esac
    for pkg in $BUILD; do $PM "$pkg" >/dev/null 2>&1 || echo "  (package $pkg not available here; skipped)"; done
    SRC=$(mktemp -d)
    # Pinned commit of https://github.com/pothosware/SoapySDRPlay3 (MIT).
    if git clone -q https://github.com/pothosware/SoapySDRPlay3 "$SRC/SoapySDRPlay3" \
       && git -C "$SRC/SoapySDRPlay3" checkout -q f8cbb81a5215e16da2334bd5215f8d95d50675f1 \
       && cmake -S "$SRC/SoapySDRPlay3" -B "$SRC/build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr/local >/dev/null \
       && cmake --build "$SRC/build" -j"$(nproc 2>/dev/null || echo 2)" >/dev/null \
       && $SUDO cmake --install "$SRC/build" >/dev/null; then
      $SUDO ldconfig 2>/dev/null || true
      echo "  SoapySDRPlay3 installed in /usr/local."
    else
      echo "  SoapySDRPlay3 could not be built here; see https://github.com/pothosware/SoapySDRPlay3/wiki"
    fi
    rm -rf "$SRC"
  elif [ -z "$SDRPLAY_API" ]; then
    if [ -n "$SDRPLAY_USB" ]; then
      say "SDRplay receiver found, but the SDRplay API is not installed"
      echo "  Download the API 3.x for Linux from https://www.sdrplay.com/api/, run it with sudo"
      echo "  (sh SDRplay_RSP_API-Linux-3.*.run), then run this installer again to add SoapySDRPlay3."
    else
      echo "  SDRplay receivers: install the SDRplay API from sdrplay.com/api, then rerun this installer."
    fi
  fi
  if [ -n "$SDRPLAY_API" ] && command -v systemctl >/dev/null 2>&1 && systemctl list-unit-files sdrplay.service >/dev/null 2>&1; then
    $SUDO systemctl enable --now sdrplay.service >/dev/null 2>&1 && echo "  SDRplay API service enabled." || true
  fi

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

if [ -n "$GRID" ]; then
  say "Setting the station location from grid square $GRID"
  "$BIN" location "$GRID" || { echo "Not a valid grid square: $GRID (use 4, 6 or 8 characters, e.g. EM10dg)." >&2; exit 2; }
elif "$BIN" location >/dev/null 2>&1; then
  say "Station location already set ($("$BIN" location)); change it in the Settings tab"
elif [ -t 0 ]; then
  say "Station location (used to predict passes and point the tracker)"
  while :; do
    read -r -p "Your Maidenhead grid square, e.g. EM10dg (Enter to skip): " GRID || GRID=""
    [ -n "$GRID" ] || { echo "Skipped. The program will ask on first start, or set it in Settings."; break; }
    "$BIN" location "$GRID" && break
  done
else
  say "No grid square given (non-interactive install); the program will ask on first start"
fi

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
say "Detecting SDR receivers"
"$BIN" sdr || true
if [ "$AUTOSTART" = 1 ]; then say "Starting the station engine at login"; "$BIN" autostart on; fi
say "Done. Open SATMACHINE from the menu (or run: satmachine). Set your station location in the Settings tab."
[ "$SYSTEM" = 1 ] && echo "If the dongle was plugged in before installing, unplug and replug it once."
