# SATMACHINE
Receive-only satellite and ham-band SSTV ground station for Linux and Windows. An SDR
receiver (RTL-SDR, or Airspy, HackRF, SDRplay, LimeSDR and others through SoapySDR) tracks satellites with Doppler correction, records whole passes, decodes the
pictures (53 analog modes plus a separate DRM receiver) and shows them in a desktop window.

**Early release (v0.3.0). Receive-only: it never transmits or keys a PTT.**

**Download:** [Windows installer](https://github.com/rickedtt/satmachine/releases/latest) ·
[Linux: `./install.sh`](#linux-debianubuntu-fedora-arch-opensuse) ·
[all releases](https://github.com/rickedtt/satmachine/releases)

![Main window: live spectrum, Doppler tracking and satellite map](docs/screenshots/main-window.png)
*Sample data, not a real station.*

## Features
- Continuous satellite Doppler tracking and full-pass original-audio recording.
- Public event discovery with approval, manual event entry, TLE refresh with fallback,
  pass scheduling and recovery.
- Separate ham-band and satellite presets, live spectrum, globe and footprint view,
  incoming-image previews; every received image keeps its source audio.
- Optional email outbox with retry handling and duplicate prevention.
- Optional live pass audio (**Listen to pass**).

## Screenshots
Rendered from sample data (`tools/make_screenshots.py`); the station, call sign and images are fictional.

| | |
|---|---|
| ![Received images](docs/screenshots/received-images.png) | ![Satellites](docs/screenshots/satellites.png) |
| Received images | Satellite and preset selection |
| ![Settings](docs/screenshots/settings.png) | ![Station](docs/screenshots/station.png) |
| Settings | Station controls and checks |

## Requirements
An SDR receiver and an antenna suited to the band. Python 3.11 or newer on Linux.

## Receivers
The program finds the receiver that is plugged in (at install, at start, and with
**Settings → Detect receivers** or `satmachine sdr`) and shows which one it uses.
RTL-SDR dongles use rtl_tcp/rtl_fm exactly as before, and an RTL-SDR always wins when one is
present. Anything else with a SoapySDR module (Airspy R2/Mini, Airspy HF+, HackRF, SDRplay,
LimeSDR, bladeRF, PlutoSDR, USRP, ...) is driven through a built-in receive-only SoapySDR
bridge. To force a type, set **SDR receiver type** in Settings (`auto`, `rtlsdr`, `airspy`,
`hackrf`, `sdrplay`, `lime`, ...); a serial or extra SoapySDR arguments go in the fields below.

**SDRplay** (RSP1, RSP1A, RSP1B, RSP2, RSPduo, RSPdx, RSPdx-R2) runs through SoapySDRPlay3 and
needs the SDRplay API 3.x, which only sdrplay.com may distribute: install it from
[sdrplay.com/api](https://www.sdrplay.com/api/) first. On Windows the program already carries
the SoapySDRPlay3 module. On Linux, run `install.sh` again after the API: it builds
SoapySDRPlay3 and enables the `sdrplay` API service. `satmachine sdr` and **Run checks** say
what an SDRplay still needs (API, service or module). The antenna port of an RSP2/RSPdx/RSPduo
is chosen with `antenna=...` in Extra SoapySDR arguments (e.g. `antenna=Antenna B`).

**Bias-T (LNA power).** Settings → **Bias-T power** sends DC up the antenna coax to an LNA or
other inline gear while the station receives. It is off by default: leave it off unless
something on the coax needs power, because DC can damage gear that shorts it. RTL-SDR Blog V3/V4
and other RTL-SDRs use `rtl_tcp -T`/`rtl_fm -T` (or `rtl_biast` with older tools; the V4 needs
rtl-sdr 2.0.2+ or the rtl-sdr-blog drivers, which the Windows build bundles). SoapySDR receivers
use the driver's own switch (Airspy, RTL-SDR, SDRplay RSP1A/RSP2/RSPduo/RSPdx, HackRF antenna
power, bladeRF); one without a switch reports an error instead of receiving unpowered. The
program switches Bias-T off every time the receiver stops; `satmachine sdr` shows its state.

## Install
You need an SDR receiver and an antenna. The program only ever receives.

### Linux (Debian/Ubuntu, Fedora, Arch, openSUSE)
```sh
git clone https://github.com/rickedtt/satmachine && cd satmachine
./install.sh            # options: --no-system, --no-autostart, --with-bridge, --qsstv FILE|URL
```
The installer adds the distro packages (rtl-sdr, PortAudio, libsndfile, bubblewrap, Qt
runtime, and SoapySDR with its receiver modules where the distribution has them), installs the program with `pipx`, adds a menu entry, the RTL-SDR udev rule and
DVB driver blacklist when missing, and starts the station engine at login. Python 3.11 or
newer is required. `./uninstall.sh` removes the program and keeps your station data.

Optional decoders: `--with-bridge` builds the PD decoder bridge (needs Rust/cargo);
`--qsstv` adds the QSSTV AppImage (checked against a pinned SHA-256) for its extra modes and
DRM. Without QSSTV, Auto uses the built-in decoder; QSSTV-only modes leave a note and keep
the audio.

### Windows 10/11
Download `SATMACHINE-Setup-0.3.0.exe` from the
[latest release](https://github.com/rickedtt/satmachine/releases/latest) and run it. Then install the WinUSB driver for the dongle with
[Zadig](https://zadig.akeo.ie). rtl_tcp/rtl_fm and SoapySDR with modules for Airspy, HackRF,
LimeSDR and others are bundled; other receivers use their maker's Windows driver. QSSTV and DRM are not
available on Windows.

### First run
Open **SATMACHINE**, enter your location in **Settings**, tick *Location is set* and save.
**Station → Run checks** tests the installation without opening the radio. Commands:
`satmachine` (window), `satmachine status`, `satmachine doctor`, `satmachine sdr` (receivers found), `satmachine start|stop`,
`satmachine autostart on|off`, `satmachine station list-passes` (old satstation commands),
`satmachine web` (legacy browser dashboard).

### Closing the window and using the SDR in another program
Reception runs in a background engine, so scheduled passes arrive with the window closed. While
it runs it holds the SDR. Closing the window asks whether to **Keep receiving** or **Stop and
release SDR**; *When this window closes* in the Station tab remembers a choice. `satmachine stop`
(Windows: `satmachine-cli.exe stop` in the program folder) also releases the SDR. With *Start
station at login* on, the engine starts again at the next login.

### MARINA packet images (IMGDROP)
MARINA (436.680 MHz) sends pictures as data packets, not SSTV. Its **Track** button arms the next
pass. To arm every pass of an event, and to fetch the MARINA team's image decoder beforehand:

    satmachine station refresh-tle --norad 69920
    satmachine station add-event --satellite MARINA --norad 69920 --start 2026-12-24T00:00:00Z --end 2027-01-07T00:00:00Z --frequency 436680000 --modulation GFSK9600 --bandwidth 16000 --mode IMGDROP --source "https://marina.druzica.sk/?tx=winter-holidays-2026"
    satmachine station rebuild-passes
    satmachine station imgdrop
    satmachine station list-passes

A picture needs its packets: with gaps, one partial picture is made after the pass if enough
arrived. Repeats within a pass, and your other
passes of the last 7 days, fill each other's gaps. `packets.log` in the pass folder lists
every packet heard. `satmachine station imgdrop FILES` decodes SatNOGS data files, audio or TNC
logs. Their decoder has no stated licence, so it is downloaded from their repository
(fixed commit, SHA-256 checked) rather than included here.

### Updates
**Station → Check for updates** (or `satmachine update`, `satmachine update --check`) looks up
the latest GitHub release. Installing it downloads the Windows installer or the Python wheel,
checks it against the release's `SHA256SUMS.txt`, stops the station engine and installs it
(Windows: silent installer, then the window reopens; Linux: upgrades the pipx/pip install and
restarts the engine). *Check for updates daily* only notifies; nothing installs without your
OK. Station data is never touched. A source checkout updates with `git pull`. Set
`SATMACHINE_NO_UPDATE_CHECK=1` to turn the daily check off everywhere.

Station data lives in `~/.local/share/satmachine` (Linux) or `%LOCALAPPDATA%\SATMACHINE`
(Windows); set `SATMACHINE_HOME` to use another folder, for example an existing
single-folder station. Logs are in `<station folder>/data/logs`.

## Status and limits
- **Not yet verified on real hardware:** `install.sh` and the dongle path of the packaged
  program have only been tested offline and in CI; the Windows installer is built and
  smoke-tested in CI without a dongle. Please report what you find.
- File tests do not establish field performance for every mode. AVT188/AVT125BW and
  KG-STV decoding are unsupported. QSSTV and DRM are Linux only.

## Legacy material
`systemd/`, `bin/satstation`, `OPERATIONS.md`, `START_HERE.md` and `review/` come from the
original single-station deployment (browser dashboard plus systemd units) and are kept
only as reference. New users do not need them; do not run `bin/satstation`.

## Station identity
Your call sign and place (display only) live in `config/station.toml` in the station folder:
```toml
[station]
callsign="N0CALL"
place="Your town · fixed antenna"
```

## Contributing and review
Source is public and sanitized: no live databases, credentials, recordings or station
location. See [CONTRIBUTING.md](CONTRIBUTING.md), [TESTING.md](TESTING.md),
[SECURITY.md](SECURITY.md) and, for code reviewers, [START_HERE.md](START_HERE.md) and
[CLAUDE_REVIEW_PROMPT.md](CLAUDE_REVIEW_PROMPT.md).

## License
GPL-3.0-or-later (see `LICENSE`). Bundled third-party receive code keeps its own license
and notices under `vendor/` (colaclanth/sstv GPL-3.0, Open-SSTV GPL-3.0-or-later,
slowrx MIT/ISC). The Windows installer bundles rtl-sdr-blog tools (GPL-2.0-or-later) and SoapySDR (BSL-1.0)
with conda-forge device modules (MIT, Apache-2.0, LGPL; listed in `soapy\PACKAGES.txt`).
