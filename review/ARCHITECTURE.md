# Review architecture and source map

## Receive path
systemd scheduler -> scheduled pass -> shared UNIX IQ feed -> production FM demodulator
-> full original WAV -> independent decoder -> PNG/sidecar/latest index -> independent
persistent SMTP outbox. The continuous tracker is the sole normal rtl_tcp owner.
A manual terrestrial rtl_fm service owns the receiver while ham listening is on and returns
to continuous tracking on request or 30 s before a reserved pass. Choosing another ham
preset while listening restarts rtl_fm on the new frequency without releasing the lock.

## Live audio path (added after the first review)
Ham listening: rtl_fm PCM -> 2-second ring file in $XDG_RUNTIME_DIR (ham_monitor) ->
audio_monitor.chunk() -> station_speaker.py (aplay to the default ALSA/PipeWire output,
or optional isolated CLIamp) and, on request, the dashboard's /api/audio for the browser.
Satellite pass: growing pass WAV -> audio_monitor.chunk() -> same consumers.
Ham WAV recording is opt-in per listening session (ham_record). With "save satellite WAV"
off, the pass WAV is written to $XDG_RUNTIME_DIR and removed only after a clean final decode
(pass_audio.release); archived original.wav files are never removed.

## Source map
| File | Review responsibility |
| --- | --- |
| src/station.py | Configuration, schema, CLI, source caching |
| src/reliability.py | Freshness, pass reconciliation, launch/retry/recovery |
| src/continuous.py | Hardware ownership, continuous Doppler, IQ bridge/backpressure |
| src/receive.py | Pass recording, IQ pairing/filter/demodulation, audio/metadata integrity |
| src/features.py | Pending approval, presets, target selection and arming guards |
| src/discovery.py | Public adapters, parsing, evidence/dedup, pending-only staging |
| src/orbit_data.py | CelesTrak/AMSAT/SatNOGS fallback and TLE validation |
| src/preset_catalog.py | Additive ham/satellite catalog |
| src/decoder_registry.py | Shared mode aliases/capability validation |
| src/workers.py | Existing decoder and persistent notification outbox |
| src/imgdrop.py | Packet images (MARINA): packets to pictures, official-decoder download and check |
| src/g3ruh.py | 9,600 baud G3RUH modem and AX.25 deframer for recorded audio |
| src/pd_decoder.py | slowrx file adapter and previews |
| src/general_decoder.py | QSSTV/Open-SSTV adapters, windows/offsets/completion |
| src/manual_receive.py | Ham-band reception, in-place retune, automatic return before passes |
| src/ham_monitor.py | Ham audio ring file, reservation check (`due`) |
| src/ham_record.py | Opt-in per-session ham WAV recording |
| src/audio_monitor.py | Bounded read-only PCM chunks for speakers/browser |
| src/station_speaker.py | Station speaker service: lifetime, gain, output reopen |
| src/cliamp_output.py | Optional isolated CLIamp output over a loopback stream |
| src/pass_audio.py | Save-WAV preference, transient decode input, release |
| src/audio_access.py | Shared/exclusive lock around original audio access |
| src/dashboard.py | Local HTTP and validated control API; embedded HTML |
| src/globe.py | Cached TLE position, footprint and direction track |
| static/dashboard.js | Live display, bounded spectrum rendering and image polling |
| static/controls.js | Presets, ham tune/retune, speaker/recording controls, approval, orbits |
| static/audio.js | Optional browser playback of live audio (manual button only) |
| static/menus.js | Five top menus/native dialog/focus and feedback |

## Operational data (excluded, except schema and public orbits)
Production SQLite: events, passes, TLE, attempts, candidates, sources and runtime selection.
Separate notification SQLite: persistent message states, retries and Message-ID identities.
Archive: per-attempt original.wav, tuning/orbital files, manifest, decode state and images.
Never delete originals as part of cleanup/retry/redecode.

## Runtime dependencies and provenance
Python 3.14 on the observed Omarchy/Arch host. Exact installed Python package name/version
inventory is in review/python-installed-versions.txt; it intentionally contains no pip
index credentials or direct-install URLs. Core dependencies include NumPy/SciPy/Pillow,
SoundFile/libsndfile, Skyfield/SGP4, BeautifulSoup and python-dateutil. PySSTV is a
FILE-ONLY test generator. See requirements-features.txt and included vendor metadata.

System tools: rtl_tcp and rtl_fm (RTL-SDR), user systemd, bubblewrap (broader decoder
isolation), a Linux browser for UI checks; Node was used for CDP browser validation.
No transmit-capable radio driver is used by the station controller.

Third-party components:
- colaclanth/sstv, originally pinned 3e556eee8ad4c4425799cb652bac26ee58f8e113;
  included receive source and GPL license under vendor/sstv.
- slowrx 0.9.0, MIT plus original slowrx ISC attribution, included source/NOTICE.
  Crate SHA256 adb2b89bcc519d2602fdbec7645d9c8ffc81c7303d7e7f1a78909c5c64e9e28f.
  Rust 1.91.1 was used with one build job for tools/decoder-bridge.
- QSSTV-Experimental 10.2 official x86_64 AppImage (NOT included):
  https://github.com/jbdubbs/QSSTV-Experimental/releases/tag/10.2
  SHA256 f0b975a2163863d23f0cc0852b2a94c37ca1b2b86dcc3b14cc94c0fb6560ef0a.
  The deployed code expects an extracted tools/squashfs-root/AppRun.
  Its production invocation is batch RECEIVE inside a no-radio-device/no-network
  bubblewrap sandbox. No GUI installation is needed for that adapter.
- Open-SSTV receive core, GPL-3.0-or-later, commit
  d05de1dd1efe8a7ae45bf2618fd1d37a77d03184, under vendor/open-sstv-rx.
- D3/TopoJSON are included local bundles with embedded upstream notices; map data is
  Natural Earth. Review attribution before a public release.

This is a snapshot of a station-specific application, not a portable distro package.
Absolute paths, system libraries, service installation/linger, dependency pinning and
reconstruction of optional binary backends are explicit review subjects.

## Tests and evidence
evidence/ holds selected existing logs, not rerun claims. Some evidence is from earlier
checkpoints, and logs are not proof that the current deployment works in every condition.
The screenshot is a UI illustration; visible images are earlier operator test results.
review/STATION_SNAPSHOT.json is a read-only snapshot from packaging time.

Operational notes in OPERATIONS.md are chronological. Later sections supersede earlier
limits; use the current source and this architecture map when resolving discrepancies.
