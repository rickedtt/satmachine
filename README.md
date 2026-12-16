# Satellite SSTV
A receive-only SSTV ground-station controller and dark local dashboard for Linux,
developed on an Omarchy/Arch Chromebox with an RTL-SDR and fixed antenna.

**Public source, early stage — not yet an installable release. Receive-only: never transmit/PTT.**

![Station dashboard](review/dashboard.png)

## What is here
- Continuous satellite Doppler tracking and full-pass original-audio recording.
- Approval-based public event discovery, manual event entry, TLE refresh/fallback,
  pass scheduling and recovery.
- Separate ham-band and satellite presets, compact top menus, live spectrum,
  globe/footprint/direction track, incoming-image previews and preserved images.
- Existing decoder components covering 53 analog modes plus a separate DRM receiver.
- Independent email outbox with retry handling and duplicate prevention.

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
Receive-only. Runs today on one Linux station; installable packages for other distros and a
Windows build are planned. See TESTING.md for offline checks.

## License
GPL-3.0-or-later (see `LICENSE`). Bundled third-party receive code keeps its own license and
notices under `vendor/` (colaclanth/sstv GPL-3.0, Open-SSTV GPL-3.0-or-later, slowrx MIT/ISC).
