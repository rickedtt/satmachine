> Current reliability changes and verified limitations: see [OPERATIONS.md](OPERATIONS.md). Earlier test notes below are historical.

# KN4EWT Satellite SSTV Ground Station

Receive-only automated SSTV station on the local Omarchy machine. There is no
transmit, PTT, antenna-control, or rotator code.

## Historical initial state (2026-12-14; superseded by OPERATIONS.md)

- Controller, orbital refresh timer, localhost display, and authenticated
  Desktop Commander Remote are enabled as user services.
- Desktop Commander device name: `SATMACHINE` (Linux hostname remains `Kn4ewt`).
- Receiver: RTL-SDR Blog V4, R828D tuner, serial `00000001`.
- UMKA-1: `UMKA 1 (RS40S)`, NORAD 57172, 437.625 MHz. The satellite is
  operational, but no December 15 SSTV event is announced as of this check.
- **Not armed for real passes until station coordinates are configured.** Set
  `latitude`, `longitude`, `elevation_m`, and `location_configured = true` in
  `config/station.toml`, then run `bin/satstation rebuild-passes`.

Announcement sources checked and cached every six hours:

- UMKA operator feed: <https://telegraminformer.com/channels/onthe_air>
- R4UAB SSTV: <https://r4uab.ru/category/sstv/>
- ARISS: <https://www.ariss.org/press-releases.html>
- OscarWatch: <https://oscarwatch.org/sstv/events>

Orbital elements come from CelesTrak by NORAD catalog number. Source pages are
cached under `data/event-sources/`; cached TLEs are under `data/tle/`. The
controller continues with cached data during an outage but refuses elements
older than seven days.

## Design

The controller uses Python 3.14, Skyfield/SGP4, SQLite, `rtl_tcp`, NumPy/SciPy,
and a file-based SSTV decoder. The receiver stream is demodulated directly from
RTL-SDR IQ. It does not capture a microphone, a desktop monitor, or any other
PipeWire source.

During a pass, the receiver process:

1. Refuses to start below 2 GiB free space.
2. Takes an exclusive file lock so only one station pass can own the RTL-SDR.
3. Starts `rtl_tcp` on loopback and records 48 kHz mono PCM WAV.
4. Recomputes range rate and retunes once per second over the existing stream,
   so Doppler correction does not restart or interrupt recording.
5. Atomically updates the local live display with tuning and spectrum data.
6. Closes and validates the recording, then runs decoding independently.

A decoder crash or failure cannot stop recording. Partial WAV and metadata are
preserved. Recordings and images are never automatically deleted.

## Local display

Open <http://127.0.0.1:8765> on this machine. It shows live Doppler/tuning and a
spectrum trace during capture, then links decoded images. The server listens
only on `127.0.0.1`; it is not public and no router port is opened.

Desktop Commander Remote can retrieve the archive and images from work through
the authenticated `SATMACHINE` device.

## Everyday commands

```sh
# Overall status, storage, receiver, recording, and next scheduled pass
~/Satellite-SSTV/bin/satstation status

# Events and calculated passes
~/Satellite-SSTV/bin/satstation list-events
~/Satellite-SSTV/bin/satstation list-passes

# Current services and timer
systemctl --user status satellite-sstv.service
systemctl --user status desktop-commander-satmachine.service
systemctl --user status satellite-sstv-dashboard.service
systemctl --user list-timers satellite-sstv-refresh.timer

# Live/pass logs
journalctl --user -u satellite-sstv.service -f
systemctl --user list-units 'satellite-sstv-pass-*'

# Latest decoded image and today's images
find ~/Satellite-SSTV/latest -type l -printf '%T@ %p -> %l\n' | sort -nr | head -1
find ~/Satellite-SSTV/archive/"$(date +%F)" -path '*/images/*.png' -print 2>/dev/null

# Previous pass directories
find ~/Satellite-SSTV/archive -mindepth 2 -maxdepth 2 -type d -printf '%T@ %p\n' | sort -nr | head

# Storage
df -h /
du -sh ~/Satellite-SSTV/archive
```

## Add, override, or cancel an event

Times must include a timezone; UTC `Z` is recommended. Exact duplicates are
ignored, and source provenance is required.

```sh
~/Satellite-SSTV/bin/satstation add-event \
  --satellite UMKA-1 --norad 57172 \
  --start 2026-12-15T00:00:00Z --end 2026-12-16T00:00:00Z \
  --frequency 437625000 --modulation NFM --bandwidth 20000 \
  --mode 'Robot 36' --cadence 120 \
  --source 'https://announcement.example/' --source-title 'Operator announcement'

~/Satellite-SSTV/bin/satstation rebuild-passes
~/Satellite-SSTV/bin/satstation cancel-event --id EVENT_ID --reason 'Operator cancelled event'
```

Frequency, mode, cadence, and time arguments are the manual override mechanism.
Never enter speculative event data: preserve the actual announcement URL.

## Archive

Real and simulated captures use:

```text
archive/YYYY-MM-DD/SATELLITE_NORAD_UTC/
  original.wav
  manifest.json
  orbital-elements.txt
  event-sources.json
  receiver-settings.json
  tuning.csv
  reception.log
  decoder.log
  images/
```

Successful decoded images are symlinked into `latest/`, so images are not
duplicated.

Offline re-decode:

```sh
~/Satellite-SSTV/.venv/bin/sstv -d PASS_DIR/original.wav -o PASS_DIR/images/redecoded.png
```

## Tests completed

- Btrfs storage recovered from 182 MiB free to 4.9 GiB before station installs.
- RTL-SDR Blog V4 detected; 240 kS/s test reported zero lost samples.
- Real 14.18-second 48 kHz mono PCM receiver recording validated by FFprobe.
- Known Martin 1 test signal decoded to a valid 320×256 PNG.
- Simulated UMKA pass captured real RF noise with one-second uninterrupted
  Doppler retuning and complete metadata.
- Database schedule was detected by the controller, launched as a transient
  user unit, stopped automatically, and archived.
- Intentional/no-signal decoder failure occurred only after WAV completion;
  recording remained intact.
- Controller restart recovery and persistent user services verified.
- The controller holds a user-level sleep inhibitor while armed; screen locking
  remains available, but suspend cannot cause a missed pass. No global power
  setting was changed.
- Desktop Commander OAuth session restored automatically after the original
  foreground terminal closed. User lingering is enabled, so enabled user
  services survive logout and start at boot without a login password.
- Local display verified live with spectrum, signal level, tuning, and Doppler.

Test captures are explicitly named `UMKA-1-TEST` and are simulations, not
satellite receptions.

## Installed components

- `rtl-sdr` 2.0.3 (official Arch package, Blog V4 support)
- `usbutils` 019 (official Arch package)
- FFmpeg 9.0.1, PipeWire 1.6.8, WirePlumber 0.5.15 (pre-existing)
- Skyfield 1.55, NumPy 2.5.5, SciPy 1.18.1, Pillow 13.0.0 in `.venv`
- `colaclanth/sstv` commit `3e556eee8ad4c4425799cb652bac26ee58f8e113`
- Desktop Commander Remote 0.3.6 via its official `npx` distribution

## Codex compatibility repair

The Codex 0.176 app-server core dump faults at offset `0x11628448`, whose exact
instruction is AVX `vmovdqa`. This Celeron 3867U has no AVX CPU flag. In
`~/.codex/config.toml`, `[features] daemon_auto_start = false` keeps the working
0.169 CLI in documented no-daemon mode. A normal CLI launch was tested without a
new core dump. History, authentication, and configuration were preserved.

## Rollback

Disable the station without deleting recordings:

```sh
systemctl --user disable --now satellite-sstv.service satellite-sstv-refresh.timer satellite-sstv-dashboard.service
systemctl --user disable --now desktop-commander-satmachine.service
```

To revoke Desktop Commander authentication, run the official logout command
manually only when revocation is desired:

```sh
npm_config_cache=~/.cache/desktop-commander-npm npx @wonderwhy-er/desktop-commander@latest remote --logout
```

Do not remove `archive/` during rollback. To restore Codex daemon behavior on a
future AVX-compatible app-server build, remove only `daemon_auto_start = false`
from `[features]` in `~/.codex/config.toml`.
