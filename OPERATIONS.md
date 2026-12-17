> **LEGACY:** operations log of the original systemd/browser-dashboard deployment. Not needed to install or use the desktop program; see README.md.

> CURRENT OPERATING MODE: continuous UMKA-1 RF reception and Doppler tracking, including below the horizon. See the final section. Earlier idle-between-passes behavior is historical.

# SATMACHINE operations — December 14, 2026 reliability update

Only device [device identifier omitted] (SATMACHINE) was accessed.
All operation is receive-only. No transmitter, PTT, antenna control, or rotator.

## Authoritative event and station settings

KN4EWT, [latitude omitted] N / [longitude omitted] E, fixed J-pole, minimum elevation 0 degrees.
Station elevation remains the pre-existing 0 m; it has not been surveyed.
User-facing times: America/Chicago.

UMKA-1 / RS40S / NORAD 57172, 437625000 Hz NFM, Robot 36, 200-second interval.
Published calendar dates: Dec 15-16 and Dec 19-20, 2026 active; Dec 17-18 technical break.
NO timezone or clock times were published. Local midnight boundaries are a user-approved
PROVISIONAL scheduling policy, not a claim about the announcement. Precautionary Dec 14
coverage is enabled due to the supplied early reception report.
Sources and both cautions are preserved in the events database and new pass manifests:
- https://facebook.com/groups/215192108812824/permalink/3208293149502690/
- https://facebook.com/groups/AMSATNA/permalink/3199097913612131/

## Components and supervision

- satellite-sstv.service: one-second scheduling, exclusive single receiver, recovery of
  dead pass processes, up to ten attempts with 30-second backoff while a window remains.
- satellite-sstv-refresh.timer: existing six-hour refresh; valid cached orbits survive
  download failures. Epoch, download age, NORAD identity and checksum are validated.
- satellite-sstv-decoder.service: independent resumable multi-image worker; checks growing
  WAV files every ten seconds, reuses the installed colaclanth/sstv decoder.
- satellite-sstv-notify.service: independent persistent email outbox; five-second collection.
- satellite-sstv-dashboard.service: localhost-only display; stale/live differentiation,
  upcoming Central time pass, email setup status, and HF audio spectrum during a test.
- desktop-commander-satmachine.service: unchanged remote access.

Enabled user services start through lingering; the controller retains its sleep inhibitor.
No real reboot was performed during these changes.
A failed recorder leaves its original WAV and metadata. If enough of the pass remains,
the controller starts a NEW archive attempt rather than overwriting or deleting earlier audio.

## Recording integrity

RTL-SDR is selected by configured serial, not incidental device index.
An exclusive file lock protects reception. A dedicated reader drains TCP, retains
odd-byte boundaries, and reports processing overruns. Header reads tolerate fragmentation.
Stateful RF channel filtering precedes FM discrimination and audio decimation.
Output: 48 kHz / mono / PCM16 WAV. No desktop or microphone audio is captured.
Recording begins 60 seconds before AOS and ends 30 seconds after LOS.
Capacity must cover the recording plus 2 GiB reserve; an emergency 128 MiB cutoff
preserves a partial recording instead of filling the filesystem.
No archive retention/deletion job exists.

## Decoder and image details

Every supported header is searched, not just the first image per pass.
Completed images may be decoded while recording continues. Incomplete tail images are
marked partial after the recording finishes. If calibration is detected but VIS decoding
fails, the worker uses the event's configured supported mode and preserves the result as
a best-effort partial image instead of discarding it. Decoding errors cannot stop reception.
Each PNG has a JSON sidecar with actual detected mode, audio offset, estimated header
reception time in UTC/Central, orbital elevation where applicable, and recording state.
Time/elevation use the audio sample clock and predicted orbit; they are not independent
measurements of propagation or satellite position. Receiver RMS dBFS is not calibrated
SNR or image-quality scoring. Do not describe it as such.

Historical initial decoder/discovery limitations were resolved by the December 15 feature
build documented at the end of this file: PD120 is now supported and tested, and public
announcement discovery stages pending candidates for explicit approval.
This known UMKA-1 event uses the user's verified manual entry. Do not silently replace
its data with older posts or different calendars.

## Email

Sender and recipient: operator@example.invalid.
SMTP: smtp.gmail.com / TLS 465. Password is stored ONLY in
/home/kn4ewt/.config/satellite-sstv/smtp-password, mode 600; never display it.
Mail settings: config/mail.toml.
The local hidden-input setup command is bin/setup-email.
A real Gmail test message and a test image attachment were accepted on Dec 14, 2026.

Outbox: data/notifications.sqlite3.
Stable unique keys prevent re-enqueueing the same pass/image; atomic claims avoid
multiple workers sending the same queued item. Definite failures back off from 30 sec
to 1 hour. SMTP outcomes that are ambiguous due to a crash/disconnect become 'uncertain'
for review instead of risking duplicate delivery. Email cannot provide mathematically
guaranteed exactly-once delivery. Stable Message-ID values support reconciliation.
Credentials and mail failures never block recording or decoding.
Start/end/failure emails and real image attachments are enabled; synthetic tests are
excluded from normal reception notifications. Do not confuse the setup example PNG
with a received image.

## Remote operator commands

bin/satstation status
bin/satstation list-passes
bin/satstation images --today
bin/satstation images --limit 1
bin/satstation history
bin/satstation redecode --archive /absolute/path/to/pass

Re-decoding writes a distinct redecode-TIMESTAMP directory, references the original WAV,
and preserves existing images. Latest images are indexed by symlinks in latest/.
Archive folders use UTC dates. 'images --today' filters image metadata using Central time.

## Validation evidence

- tests/test_reliability.py: TCP odd-byte alignment, fragmented header, stale epoch,
  idempotent schedule rebuilding and technical break, dead-pass retry, email retry/dedup.
- tests/robot36_integration.py: two complete synthetic Robot36 images decoded from one WAV,
  expected dimensions/colors, rescan creates no duplicates.
- tests/fm_chain_integration.py: known image -> file-only FM IQ -> quantized odd TCP reads ->
  exact production channel filtering/FM demodulation -> WAV -> correct Robot36 image.
- A 60-second real RTL-SDR capture ran alongside decoder testing, preserved valid
  48 kHz mono PCM audio, and passed capture-clock consistency checks.
- A bounded 14.230 MHz USB real-radio attempt uses bin/receive-hf-test.py with existing
  rtl_fm, shared receiver lock and original audio preservation. It claims no satellite
  identity or elevation. Its receiver internally tunes an offset IF as rtl_fm requires.
- tests/automatic_launch.py verifies an actual controlled scheduler-launched receiver
  after the HF test ends. The first trial caught a refactor error (removed unused counters); it was corrected.
  The second trial passed: start latency 3.327 s, valid audio 26.3509375 s, no recorder errors.
  See tests/automatic-launch-results-2.log.
- No actual satellite image reception has yet been established by these tests.

PySSTV 0.5.7 was added only to produce FILE-BASED validation signals. No signal was played
or transmitted. Generated validation images are outside the received-image index.

## Backups and coordination

Pre-change backups, including a consistent SQLite backup:
backups/reliability-20261214T202515Z/
Event-configuration backup:
backups/event-setup-20261214T202216Z/

Review this file before changing code with local Codex. Do not run competing receiver
processes, interrupt an active pass, expose credentials, or delete archives.

## HF attempt result

The Dec 14 14:34-14:44 CST 14.230 MHz USB attempt preserved 599.4667 seconds
of real audio without recorder errors, but no SSTV header/image was decoded.
Its automatic recording-finished email was accepted by Gmail. This is not proof
of antenna performance or successful satellite reception.

## Automatic gain update — Dec 14 afternoon

At the user's request, receiver.gain_mode is now "auto". rtl_tcp starts with
its built-in tuner automatic-gain setting; the control connection explicitly
requests tuner automatic gain and disables RTL digital AGC. The prior 28 dB
manual value remains as a rollback option, not the active gain setting.
Hardware AGC determines instantaneous gain internally; do not claim a measured
per-second gain value or guaranteed improvement in sensitivity/SNR.
No audio noise suppression, squelch, or image smoothing was introduced.
Doppler, full-pass recording, and event windows are unchanged.
Eight control/reliability checks pass, including auto/manual command encoding.
Actual receiver validation: tests/automatic-gain-live-test.log.
Backup: backups/automatic-gain-20261214T205415Z/.

## Dec 15 local HT image test and UMKA restoration

A real Robot36 image transmitted by the user on 449.500 MHz was received through
this station's antenna/SDR/production FM demodulator and decoded with a valid VIS
header, complete=true, best_effort=false. The user confirmed it was usable.
The first nearby-HT attempt overloaded the input (~88-89% component clipping).
The successful attempt used MANUAL 0 dB for the diagnostic process ONLY.
The station configuration remains tuner AUTO gain for weak satellite signals.
Recording and received image preserved in:
archive/2026-12-15/HT-449500-TEST_20261215T174950Z/
The stopped recording is marked partial because the temporary test was stopped
intentionally; the saved Robot36 image itself is complete.

The decoder now renders growing-audio previews through its existing SSTV decoder,
with unreceived rows blanked, then finalizes normal archived PNGs. Dashboard has
Live SSTV image, header-search/mode/progress status and an explicit local-test label.
No vendor decoder code was changed. Completed test images are visible only when
explicitly allowed by display_test_images; synthetic validation fixtures remain hidden.
Test images do not produce normal satellite email alerts.
The HT service was stopped and the receiver released. Orbital data refreshed,
schedule reconciled and dashboard verified ARMED / UMKA-1 / 437.625 MHz.
Next Dec 15 passes: 19:15 CST (~3.8 degrees), 20:45 (~79.4 degrees), 22:21 (~4.5 degrees).
The local over-air test proves this path can receive/decode SSTV; it does not establish
successful satellite reception. No cause is yet proven for the earlier satellite failures.

## Continuous Doppler tracking — user requested Dec 15

The radio no longer shuts down between passes. satellite-sstv-tracker.service
owns one rtl_tcp child and continuously recomputes range rate and commands the
Doppler-corrected frequency about once per second, irrespective of visibility.
Default target is receiver.continuous_norad_id = 57172 (UMKA-1), nominal 437.625 MHz.
Gain remains tuner AUTO; digital AGC remains off. There is NO transmit capability.

Config receiver.shared_stream = true makes scheduled pass recorders attach to
an owner-only Unix-domain IQ feed at data/receiver-stream.sock. They reuse the
same hardware stream and production FM demodulator, rather than opening or
retuning a second receiver. IQ boundaries are aligned before client fanout.
The tracker can select a scheduled recording's target; outside recordings it
returns to the default UMKA-1 target. The stream is not exposed over the network.

Tracker startup uses systemd READY notification; scheduled recorders Wants/After
this service. Receiver ownership and recording ownership have separate exclusive
locks. Client queues are bounded; a stalled recorder is disconnected and its
partial audio retained, while continuous tracking remains running. Normal recording
start/end does not restart the tracker or rtl_tcp. Tracker failure drops clients;
existing controller recovery can retry within the remaining window. Reboot was
not physically tested; the tracker is enabled under the existing lingering user.

Full audio recording/decoding and email start/end alerts remain SCHEDULED-PASS based.
No continuous all-day WAV or IQ archive is written. This avoids exhausting storage.
Live telemetry updates data/tracking-status.json and the idle live-status.json;
while a pass records, its live-status takes priority. The dashboard now displays
TRACKING with actual commanded frequency, offset and live spectrum below the horizon.
A below-horizon trace is not evidence of a received satellite signal.

Future local HT/HF tests must first stop satellite-sstv-tracker.service so their
standalone receiver can acquire the hardware lock, then restart it when finished.
Do not run competing receivers or stop it during a real satellite recording.

Checks: ten regression checks pass, including byte alignment and a default target
without visible passes. tests/continuous-recording-results.log verifies a real
scheduled recording through the shared feed: 1.902 s startup, 27.92894 s WAV,
no recorder errors, same rtl_tcp/tracker PID before/during/after recording.
After a final alignment refinement, repeated live test evidence is in
 tests/continuous-recording-final.log. Backup before changes:
backups/continuous-tracking-20261215T180008Z/.

Final continuous-feed recording test passed: 1.774 s startup; 27.92894 s valid WAV; no recorder errors; same hardware/tracker process and advancing sample counter across recording. Below-horizon frequency commands and dashboard updates independently verified.

## Dec 15 dashboard globe and performance update

The dashboard now uses a dark mission-control layout, with spectrum and globe
side-by-side in one tracking panel (stacking on narrow screens).
The globe shows the live satellite subpoint, station marker when on the visible
hemisphere, and a geometric footprint circle. Follow satellite is the default;
Station view and drag-to-rotate are available. Skyfield calculates geodetic lat/lon,
altitude and station elevation from the current cached TLE. Footprint uses a
mean-radius spherical Earth and configured minimum elevation; it is geometric,
not a guarantee of reception. Orbital API is cached 5 seconds. Low-resolution
Natural Earth land polygons and pinned D3/TopoJSON bundles are served locally;
normal operation does not require map/CDN access.

Performance: status/spectrum snapshots 1 Hz, bounded 10 Hz display interpolation,
128 displayed spectral points (max-pooled to retain narrow peaks), no changes to
receiver IQ rate, recording, Doppler, or the decoder. Image metadata polls every
10 seconds, and unchanged received images are not rebuilt/reloaded. Live decoder
preview polls every 2 seconds. Globe refresh is every 5 seconds with no continuous
3D animation. Hidden tabs pause drawing and slow polling to 10 seconds. Canvas
pixel density is capped at 1.25. All controls use local assets and no external fonts.

Validation: JS syntax checked with node; footprint geometry and live API ranges
checked; headless Chrome rendered the actual dashboard, current globe position,
footprint and preserved image previews. Screenshot: tests/globe-dashboard.png.
Actual receiver/tracker PIDs remained 908474/908467 throughout this UI-only update.
Backup: backups/globe-panel-20261215T180931Z/.

## Globe direction line — Dec 15

Added a 15-minute past ground track (muted solid line) and 30-minute future ground
track (cyan dashed line). Direction arrowheads follow increasing orbital time.
Points are calculated together with vectorized Skyfield at 30-second spacing and
reuse the existing 5-second globe cache. D3 clips paths and arrows at the visible
hemisphere and handles longitude wrapping. Current position joins past/future
segments exactly. Validated point counts, lat/lon bounds, current-position join,
JS syntax and an actual Chrome screenshot: tests/globe-ground-track.png.
Only the dashboard service restarted; receiver/tracker remained uninterrupted.

## December 15 feature build: discovery, presets, quick selection, PD decoding

Receive-only remains enforced by design: no transmit, PTT, rotator or antenna-control
interfaces were added. All work was performed through Desktop Commander on SATMACHINE.
Pre-change source/configuration and consistent SQLite backup:
backups/features-20261215T231725Z/. Existing archives and SMTP credentials were preserved.

### Dashboard controls
The existing dark dashboard, spectrum/globe pair, live preview and image history remain.
The Satellite setup panel adds watch-list-driven frequency presets and Track & arm buttons.
At the first feature checkpoint the watch list contained UMKA-1 and ISS;
the catalog expansion at the end of this file supersedes that limit:
- UMKA-1: nominal 437.625 MHz, default Robot 36.
- ISS: nominal 145.800 MHz, default PD120.
An explicitly approved event frequency/mode takes precedence over these defaults.
A preset loads the receiver setup draft without retuning or changing a recording.
Track & arm selects the receiver target, starts continuous TLE-based Doppler correction
on the existing RTL-SDR owner, and reserves the next visible pass in the existing scheduler.
If that pass is already covered, its existing reservation and event parameters are reused.
Otherwise this is an operator-approved ONE-PASS LISTENING reservation, not an announcement
or promise that the satellite will transmit. It preserves the standard 60 s / 30 s margins.

Runtime selection/setup persist in SQLite receiver_control / receiver_setup, leaving
config/station.toml unchanged. Running pass selection always overrides the idle selection.
Target changes are blocked during a running pass or within 90 seconds of a reserved
recording start. Invalid/unknown satellites and stale TLEs are rejected.
Controls remain localhost-only with Host/Origin validation and a per-process request token.
They are available through the same existing dashboard access; no public port was opened.

### Automatic event discovery and approval
satellite-sstv-discovery.timer runs after boot and hourly, independent of reception.
satellite-sstv-discovery.service uses deterministic adapters for ARISS press releases,
ARISS SSTV events, AMSAT RSS, R4UAB SSTV RSS/articles and OscarWatch listings.
"Check public sources now" queues that same bounded oneshot asynchronously.
Fetch limits/timeouts, low process priority, independent failures and source-check history
prevent source outages from interfering with reception. Cache: data/discovery-cache/.

Results are ONLY event_candidates with status pending; discovery never activates,
cancels or rewrites any scheduler event. Sources/evidence are preserved in candidate_sources;
equivalent reports are deduplicated while changed parameters/windows remain reviewable.
Separate date blocks remain separate. The actual Dec 15 R4UAB UMKA announcement produced
Dec 15-16 and Dec 19-20 pending blocks, without merging the Dec 17-18 break.
It did NOT replace the user's existing verified event, source cautions or provisional
Central-time scheduling policy. That article does not explicitly identify the SSTV mode;
the proposed Robot 36 value is visibly flagged as a watch-list default requiring review.

Review shows evidence, sources, dates, warnings, frequency and mode. Calendar-only dates
have no invented clock boundaries: start/end inputs remain empty and approval requires
explicit timezone-aware timestamps. Inputs display America/Chicago with the correct offset.
Approve creates an existing-format active events row and invokes the existing reconciler;
an already covering approved event is linked instead. Partial overlaps are blocked for
review rather than creating duplicate reservations. Dismiss never activates an event.
CLI manual add-event remains available.

Limits: this is conservative parsing, not general natural-language understanding.
It recognizes configured watch-list birds and supported explicit date/time/calendar-range
formats; ambiguous mixed-satellite bulletins, image-only announcements, Facebook/private
posts and unfamiliar wording may not produce a candidate. No claim of discovering every
announcement is warranted. Source-check success means fetched/parsed, not proof that no
event exists. Inspect sources and use manual entry when needed. No AI/API account is needed.

### Added PD decoder
Added slowrx 0.9.0 (MIT; original slowrx attribution ISC preserved in vendor NOTICE.md)
alongside the existing colaclanth/sstv Robot decoder. Vendored crate SHA256:
adb2b89bcc519d2602fdbec7645d9c8ffc81c7303d7e7f1a78909c5c64e9e28f.
Source: https://github.com/jasonherald/slowrx.rs .
src/pd_decoder.py and tools/decoder-bridge/ adapt this existing library; DSP is upstream.
PD120 / PD180 / PD240 event recordings use this adapter; Robot 36/72 remain on the
previous working decoder. PD120 is locally validated; PD180/240 are upstream-supported
but have NOT been independently validated here and should not be described as tested.
The PD adapter bounds reads to 300 seconds, throttles growing-WAV scans, downsamples to
the library working rate and runs separately from recording. It preserves originals,
supports multiple images, partial final images, duplicate prevention, metadata and
latest indexing. The preview pads a temporary decoder input only, masks unreceived rows,
and never reports padded audio as a complete received image. No padded audio is archived.
The decoder sync-quality score is not RF SNR. Existing image email collection applies.

Project-local tools/slowrx/bin/slowrx-cli is also available for diagnostics.
Rust 1.91.1 minimal compiler and cargo reside under tools/ (no system Rust install).
Rebuild bridge:
RUSTUP_HOME="$PWD/tools/rustup" CARGO_HOME="$PWD/tools/cargo" CARGO_BUILD_JOBS=1
tools/cargo/bin/cargo build --release --manifest-path tools/decoder-bridge/Cargo.toml
Dependency pins: requirements-features.txt. Never pipe encoded test audio to a radio,
speaker, microphone or transmitter; all signal tests here used files only.

### Validation and remaining limitations
- tests/test_reliability.py: 10 existing recovery/recording/gain/orbit/email checks passed.
- tests/test_features.py: 7 isolated database/control/approval/scheduler tests passed.
- tests/test_discovery_sources.py: 4 real-source/ambiguity/redirect checks passed.
- tests/fm_chain_integration.py and live_preview_integration.py: production Robot 36
  FM IQ/demod/decode path and partial-to-complete preview passed.
- tests/pd120_integration.py: file-only known image -> quantized FM IQ -> odd packet
  boundaries -> production channel filter/demod -> growing WAV -> PD120 preview and
  complete 640x496 image, color checks, no duplicate on rescan, original WAV hash unchanged.
  Final log: tests/pd120-results-final.log.
- tests/pd120_multi_integration.py: two back-to-back PD120 images decoded; repeated
  scan produced no duplicates (42.47 seconds including both scans).
- tests/dashboard_control_integration.py: authenticated actual HTTP controls, preset
  without retune, live ISS hardware tuning/Doppler and next-pass reservation verified;
  UMKA restored, test-only ISS reservation cancelled with history retained.
- tests/dashboard_browser_integration.cjs: actual isolated Chromium rendered both presets,
  quick-select buttons and two pending blocks; clicked preset and UMKA tracking successfully,
  no JS exceptions. Screenshot: tests/SATMACHINE_Features.png.
- tests/automatic_launch.py: existing scheduler launched real receiver in 1.827 s,
  28.535 s valid audio, no capture errors. Test recording preserved, test event cancelled.
- Original real-event technical break remains covered by existing reconciliation tests.

Tests establish software paths and real receive hardware operation, not successful UMKA
image reception, guaranteed event activity, antenna performance, or delivery of future mail.
No reboot/power-loss test was performed. Existing enabled services and the new enabled
discovery timer provide boot startup; continuous runtime selection is persistent in SQLite.
No archives/images are automatically deleted. Disk reserve checks remain unchanged.

Final observed state, Dec 15 17:31 CST: scheduler/tracker/decoder/mail/dashboard, orbit
refresh timer and discovery timer active. Last discovery succeeded for all five sources.
UMKA continuous tracking restored; next AOS 19:15 CST, then 20:45 CST (~79.4 deg).
No running pass at close of work. About 3.0 GiB free; 2 GiB recording reserve remains.
No physical reboot was attempted.

## December 15 expansion: ham bands, complete installed mode catalog, all-satellite Keps

This section supersedes the earlier two-satellite/PD-only feature checkpoint.
All access remained on SATMACHINE through Desktop Commander. Station coordinates,
original config/station.toml, recordings, received images and credentials were preserved.
Backup: backups/expanded-presets-20261215T233621Z/ (source, config, consistent SQLite).

### Presets and satellite catalog
config/presets.json is an additive, source-backed catalog; station.config() merges its
verified NORAD entries with the existing original watch list. It does not rewrite
config/station.toml. The dashboard separates:
- Ham-band SSTV: 32 profiles with frequency, USB/LSB/NFM, mode and regional labels.
  Five prominent ARRL entries: 3.845 LSB, 7.171 LSB, 14.230 USB, 21.340 USB, 28.680 USB.
  Other profiles include regional analog, narrowband, DRM/EasyPal and a clearly marked
  KG-STV frequency. Loading a KG-STV frequency does NOT imply an installed KG-STV decoder.
- Satellite downlinks: 16 profiles for 14 catalog satellites (ISS has two downlinks;
  JAMX01 has conflicting published frequencies displayed as separate caveated profiles).
- Quick-select: verified fresh-orbit targets can track/arm immediately; unavailable
  orbits are disabled. Freshness changes update the controls without a page reload.

Catalog: UMKA-1, ISS, GALAPAGOS-UTE-SWSU/HC1PX, IO-86/LAPAN-A2,
SAKHACUBE-CHOLBON, UTMN-2, VIZARD-METEO, MONITOR-4, MONITOR-3, LOBACHEVSKY,
LUCA-1, QMR-KWT-2, SONATE-2, JAMX01.
Catalog membership means documented SSTV capability, NOT a continuous transmission.
Only an approved event or explicit manual listening reservation arms reception.

Sources checked Dec 15:
https://www.amsat.org/image-transmitting-satellites/
https://db.satnogs.org/api/satellites/
https://www.arrl.org/band-plan
https://www.pa8s.nl/knowledge-base/frequencies-for-sstv
https://www.slowscantv.com/information/sstv-frequencies.php
SONATE-2 operator: https://www.informatik.uni-wuerzburg.de/en/space-technology/projects/active/sonate-2/information-for-radio-amateurs/
JAMX01 IARU: https://iaru.amsat-uk.org/formal_detail.php?serialnum=1009

JAMX01: IARU coordinates SSTV at 435.075 MHz and FM digipeater at 435.175 MHz;
AMSAT lists the latter for SSTV. No verified NORAD identity was available.
The SatNOGS temporary identifier was NOT substituted for a verified NORAD ID.
RF presets are visible with caveats; pass prediction/tracking stays disabled.
IO-86: verified NORAD 40931, but all checked public orbit sources were stale.
It is never given fabricated fresh epochs/passes. Its low inclination also limits visibility.

### Automatic Kepler/TLE updates for each satellite
The enabled satellite-sstv-refresh.timer starts after boot (3 min plus random delay)
and once a day plus jitter (each satellite at most once a day; CelesTrak blocks frequent downloads). The existing refresh.service runs source refresh,
orbital refresh, then pass reconciliation. All verified catalog NORAD IDs and active
event NORAD IDs are included automatically, not just ISS/UMKA.

src/orbit_data.py tries CelesTrak, AMSAT and SatNOGS independently for each target.
It validates NORAD identity, both 69-column checksums and the orbital epoch (seven-day
maximum). Cached orbit data is kept on failures; an older incoming epoch cannot
replace a newer still-valid cache. One unavailable optional catalog target does not
block scheduling for targets with usable orbits. Required targets with neither a
valid download nor usable cache remain an explicit failure.
SQLite orbital_checks retains per-target outcome; data/orbit-sources/ retains the
last validated source record. The dashboard shows epoch, last successful download
and last check per target in Central time, plus a Refresh Keps now button.
No refresh itself activates a discovered event or overrides a running recording.

Actual complete systemd refresh succeeded during this build: 12 of 13 verified
catalog identities fresh, IO-86 unavailable. JAMX01 is a separate unverified identity.
The enabled timer and its next trigger were checked. A physical reboot was not performed.

### Manual ham-band reception
Listen & record uses the existing receive-only rtl_fm with the loaded modulation.
satellite-sstv-manual.service conflicts with the continuous hardware owner and uses
the same receiver lock. A running/reserved satellite capture blocks the action.
A session is bounded to five minutes and shortened to end 20 seconds before the
next reserved recording start. On success, failure or explicit stop, ExecStopPost
restores satellite-sstv-tracker automatically. The scheduler can also start the
tracker and thereby stop the conflicting manual service; its partial audio is kept.
Return to satellite tracking is available explicitly.

Every session keeps original.wav, manifest and decoder images in the normal archive.
The 2 GiB recording reserve and emergency storage cutoff apply. No retention deletion
was added. Audio spectrum is labeled as AUDIO and plotted in kHz; it is not an RF
spectrum or calibrated SNR. A satellite globe can still show its predicted position
while the receiver is in a clearly labeled terrestrial session.
No transmit/PTT/rotator interfaces were added.

### Installed receive decoders
The dashboard mode dropdown and approval validation use config/decoder-modes.json.
There are 53 installed analog modes, plus a separate DRM/EasyPal receive choice:
- Martin M1/M2/M3/M4; Scottie S1/S2/S3/S4/DX.
- Robot color 24/36/72; black-and-white 8/12/24.
- PD50/90/120/120W/160/180/240/290.
- Wraase SC2-60/120/180; Pasokon P3/P5/P7.
- MP73/115/140/175; MR73/90/115/140/175; ML180/240/280/320.
- Narrow MP73/110/140 and MC110/140/180.
- AVT24/90/94; FAX480; JB60.

Components:
1. Existing colaclanth/sstv remains the proven Robot36/72 and common-mode path.
2. Existing slowrx 0.9.0 remains the PD120/180/240 path and adds Robot24 B/W.
3. QSSTV-Experimental 10.2 headless --batch provides 48 analog modes plus DRM.
   Official AppImage SHA256:
   f0b975a2163863d23f0cc0852b2a94c37ca1b2b86dcc3b14cc94c0fb6560ef0a
   tools/squashfs-root/AppRun is used without installing a desktop application.
   Source/attribution: https://github.com/jbdubbs/QSSTV-Experimental (GPLv3).
4. Open-SSTV receive core adds M3/M4/S3/S4, pinned commit
   d05de1dd1efe8a7ae45bf2618fd1d37a77d03184, receive modules only, encoder omitted.
   https://github.com/bucknova/Open-SSTV (GPL-3.0-or-later), vendor/open-sstv-rx/.

General-mode work reads bounded 480-second windows at 12 kHz and throttles live
snapshots. P7 (406 seconds) therefore fits. Existing decoder service low priority
is inherited by child processes. QSSTV is restricted with bubblewrap: read-only
filesystem except its own work/config directories, a private /dev with no radios,
audio or serial devices, and no network. Production invokes batch RECEIVE only.
File-based encoder tests were also run in the device/network isolation; no waveform
was played, sent to a microphone, or transmitted.

Valid unknown VIS codes in the older decoder route to the broader automatic decoder
instead of being wrongly forced into Robot36. Damaged-VIS Robot36 best-effort recovery
remains available. Multiple images, previews, archive sidecars, latest indexing,
re-decoding and the independent mail outbox remain in place.

Do not claim literally every historical/proprietary SSTV format: AVT188/AVT125BW,
KG-STV and other unsupported formats remain gaps. DRM is a separate selection;
Auto means analog VIS detection, not automatic classification of every digital format.
Narrowband/DRM results whose upstream CLI does not expose a sample position carry an
explicit recording/window-time estimate and no invented orbital elevation. Their
completeness is conservatively marked rather than inferred from full-size raster alone.
The same timing caveat is included in image email details. FAX480's upstream saved
raster is 512x500 (nominal display is 480 lines); this is recorded in the catalog.
AVT header timing includes the upstream 32x17-bit digital header.

### Validation
- Existing reliability (10), feature/approval (7), source parsing (4) and new orbit
  fallback/cache/checksum/epoch (5) tests passed.
- All 48 QSSTV modes passed isolated FILE round trips: decoded image, expected native
  dimensions and color check where applicable. tests/qsstv-mode-validation/results-final.json.
  FAX480 was checked again against its actual 512x500 saved raster.
- Four added Open-SSTV modes and Robot24 B/W passed the actual archive adapter with
  partial preview, complete expected dimensions/colors, duplicate prevention and
  original WAV preservation. PD50 also passed this path even when the manifest hint
  said Robot36 (valid VIS selected the actual mode).
  tests/expanded-decoder-results-final.log.
- DRM file waveform -> actual station adapter -> archived image, original hash and
  rescan dedup passed. tests/drm-integration-results-final.log.
- All twelve fresh-orbit quick-select targets passed isolated DB/SGP4 target/arming
  checks; stale IO-86 was rejected. Real ISS tuning/Doppler was checked previously.
- Actual browser verified 32 ham profiles, 16 satellite downlinks, 53-mode dropdown,
  preset/mode changes, Keps freshness display and UMKA selection, no JS exceptions.
  tests/expanded-browser-results-final.log.
- Actual hardware manual FM session preserved 14.42 s of valid original audio and
  returned automatically to UMKA tracking/Doppler. Test flag excluded normal mail.
  tests/manual-listen-results.log.
- No active reception was interrupted. The real UMKA event and Dec17-18 break remain
  unchanged; discoveries remain pending. Original config/station.toml is byte-identical.
- Screenshots: tests/SATMACHINE_Current.png (before expansion) and
  tests/SATMACHINE_Expanded_Presets.png (updated dashboard).

File round trips establish software behavior, not real satellite field performance
in every mode. No new satellite SSTV image reception or physical reboot is claimed.

## Compact top menus — Dec 15 evening

Moved all setup controls into five top menu sections: Satellites, Ham bands,
Decoder, Events, Keps. The main dashboard now shows the status cards, next pass,
spectrum/globe and decoded images directly, without the large setup panel.
Native dialog provides a bounded, scrollable sheet with tabs, Close, Escape and
focus return; pending-event and fresh-orbit counts remain visible in the top bar.
Existing DOM IDs, API routes and all reception/approval guards are preserved.
Successful Track/Listen actions close the sheet and show brief action feedback.
Responsive layout checked at 390 px; menu opening never retunes the receiver.

Only satellite-sstv-dashboard was restarted, after checking no active reception.
Tracker/RTL hardware ownership remained uninterrupted; UMKA remained selected.
Browser verification: all five menus, all 32 ham/16 satellite presets, 53 analog
mode choices plus Auto/DRM, pending events, presets, Escape/Close, action closing,
mobile width and absence of JavaScript exceptions passed.
Log: tests/compact-menu-results.log. Screenshot: tests/SATMACHINE_Compact_Dashboard.png.
Backup: backups/compact-menus-20261216T001816Z/. No recordings/images/config/credentials
were removed or changed.
