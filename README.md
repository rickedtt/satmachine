# Satellite SSTV
A receive-only SSTV ground-station program for Linux and Windows: an RTL-SDR tracks
satellites with Doppler correction, records passes and decodes the pictures, shown in a
desktop window. Developed on an Omarchy/Arch Chromebox with an RTL-SDR and fixed antenna.

**Public source, early stage (0.3). Receive-only: never transmit/PTT.**

![Station dashboard](review/dashboard.png)

## What is here
- Continuous satellite Doppler tracking and full-pass original-audio recording.
- Approval-based public event discovery, manual event entry, TLE refresh/fallback,
  pass scheduling and recovery.
- Separate ham-band and satellite presets, compact top menus, live spectrum,
  globe/footprint/direction track, incoming-image previews and preserved images.
- Existing decoder components covering 53 analog modes plus a separate DRM receiver.
- Independent email outbox with retry handling and duplicate prevention.

## Install
You need an RTL-SDR dongle and an antenna. The program only ever receives.

### Linux (Debian/Ubuntu, Fedora, Arch, openSUSE)
```sh
git clone https://github.com/rickedtt/satmachine && cd satmachine
./install.sh            # options: --no-system, --no-autostart, --with-bridge, --qsstv FILE|URL
```
The installer adds the distro packages (rtl-sdr, PortAudio, libsndfile, bubblewrap, Qt
runtime), installs the program with `pipx`, adds a menu entry, the RTL-SDR udev rule and
DVB driver blacklist when missing, and starts the station engine at login. Python 3.11 or
newer is required. `./uninstall.sh` removes the program and keeps your station data.

Optional decoders: `--with-bridge` builds the PD decoder bridge (needs Rust/cargo);
`--qsstv` adds the QSSTV AppImage (checked against a pinned SHA-256) for its extra modes and
DRM. Without QSSTV, Auto uses the built-in decoder; QSSTV-only modes leave a note and keep
the audio.

### Windows 10/11
Download `SATMACHINE-Setup-<version>.exe` from the
[releases](https://github.com/rickedtt/satmachine/releases) page (or the latest `build`
workflow run) and run it. Then install the WinUSB driver for the dongle with
[Zadig](https://zadig.akeo.ie). rtl_tcp/rtl_fm are bundled. QSSTV and DRM are not
available on Windows.

### First run
Open **SATMACHINE**, enter your location in **Settings**, tick *Location is set* and save.
**Station → Run checks** tests the installation without opening the radio. Commands:
`satmachine` (window), `satmachine status`, `satmachine doctor`, `satmachine start|stop`,
`satmachine autostart on|off`, `satmachine station list-passes` (old satstation commands),
`satmachine web` (legacy browser dashboard).

Station data lives in `~/.local/share/satmachine` (Linux) or `%LOCALAPPDATA%\SATMACHINE`
(Windows); set `SATMACHINE_HOME` to use another folder, for example an existing
single-folder station. Logs are in `<station folder>/data/logs`.

## Start the review
Read [CLAUDE_REVIEW_PROMPT.md](CLAUDE_REVIEW_PROMPT.md), [START_HERE.md](START_HERE.md),
[architecture](review/ARCHITECTURE.md), [TESTING.md](TESTING.md), and [OPERATIONS.md](OPERATIONS.md).

This repository contains sanitized source/configuration examples and selected prior
test evidence. It excludes live databases, credentials, recordings, received-image
archives, browser state, toolchains and binary decoder bundles. Config examples are
disabled; copy them only into an isolated scratch environment after reading TESTING.md.
Never run bin/satstation from a review checkout: it retains the deployed absolute path.

## Important limits
File tests do not establish satellite field performance for every mode. Some event
announcements omit times/timezones. JAMX01 identity/frequency and IO-86 fresh orbital
data remain unresolved. AVT188/AVT125BW and KG-STV decoding are unsupported. A physical
reboot was not tested. This is station-specific source, not a Linux distribution package.

Licensed GPL-3.0-or-later (see License below); third-party licenses/notices are included.

The original packaged snapshot's SHA256 is recorded in review/PACKAGE_PROVENANCE.md.
Repository setup does not deploy changes or alter the operating station.

## Optional pass audio
The tracking console includes **Listen to pass**, **Stop listening**, and a volume
slider. Sound starts only after a user click and plays on the computer/phone displaying
the dashboard. Leave it enabled to hear the next scheduled recording. Between passes
it waits silently; it does not create a new receiver or record all-day audio.
Playback reads short, bounded PCM snapshots from the existing pass WAV, with modest
buffering and backlog dropping. Turning it off or closing the page stops playback.
Recording, image decoding and original audio preservation operate independently.
The dashboard remains loopback-only; use your existing authorized remote access.
No microphone, transmit, or radio-control path is involved.

## Ham-band listening
Selecting a ham frequency enables audio on the current dashboard tab. Load only skips tuning. Recording defaults off for each session. Start recording enables WAV capture and decoding. Stop recording closes and preserves that WAV while sound continues. Listening continues from a two-second RAM buffer until Return to satellite tracking or a scheduled pass. Choosing another ham frequency while listening retunes the receiver directly. Stop listening mutes playback only. Monitor gain affects speakers only. The manual service requires the updated runtime limit.

## Satellite audio saving
Save satellite WAV defaults to On. The preference persists and is read once per pass at capture start.
Off keeps the same reception, listening, decoder and image archive paths, but uses a private temporary
WAV in the user runtime directory instead of an archived original. The buffer is released only after
a successful final scan. Re-decoding later requires saving enabled. Changing the preference during
a pass does not truncate the current capture. Live decoder state still uses recording internally for
reception safety. No automatic deletion of archived WAVs or images is enabled.

## Speaker output
The dashboard follows the browser device's system default sound output by default.
Use Sound on after a refresh. Selecting a ham preset also starts sound.
Where browser support and permissions allow, the output menu offers a per-browser
override. Select System default to follow system changes again. No microphone
access is requested. Mute audio stops only playback. If the dashboard restarts,
the audio client renews its session token on the next rejected request.

## Station speakers
Ham tuning starts satellite-sstv-speaker.service for the current session using aplay and the system default ALSA output (44.1 kHz float stereo). The station speaker level starts at 25% and scales only receiver samples. Mute station speakers stops this process. It also exits at session end. Play in browser is a separate option. During satellite reception station speaker playback is opt-in. Install the speaker unit alongside the dashboard and receiver modules. The speaker service does not own the SDR or record audio.

## Station identity
Set your call sign and place (display only) in `config/station.toml`:
```toml
[station]
callsign="N0CALL"
place="Your town · fixed antenna"
```

## Status
Receive-only. The desktop program replaces the systemd units in `systemd/` and
`bin/satstation`, which are kept only as a legacy reference. See TESTING.md for offline checks.

## License
GPL-3.0-or-later (see `LICENSE`). Bundled third-party receive code keeps its own license and
notices under `vendor/` (colaclanth/sstv GPL-3.0, Open-SSTV GPL-3.0-or-later, slowrx MIT/ISC).
