# Claude Code review handoff — SATMACHINE Satellite SSTV

Review this receive-only Linux SSTV station. Begin with START_HERE.md,
review/ARCHITECTURE.md, TESTING.md, and OPERATIONS.md. This is a sanitized review
snapshot, not an installation package or a production backup.

## Boundaries
- REVIEW ONLY. Report findings and recommendations; do not fix or deploy changes yet.
- NEVER transmit, key PTT, play encoded test audio, or control antennas/rotators.
- Do not connect to the live station, its dashboard, SDR, email service, or any other computer.
- Do not run systemctl, hardware tests, dashboard-control tests, setup-email, or bin scripts.
- Preserve every original recording, decoded image, credential and configuration.
- Do not infer that an enabled/running service proves the receive chain works.
- Use only an isolated copy for allowed offline tests. Read TESTING.md first.
- No credentials, live SQLite databases, pass audio or received-image archives are included.

## Requested review
Return actionable findings ranked Critical / High / Medium / Low, with exact paths,
line numbers, trigger/reproduction, impact, and a concrete proposed correction.
Separate confirmed bugs, design risks, untested assumptions and optional improvements.
Do not change source merely to satisfy stylistic preferences.

Priorities:
1. Receive-only enforcement and a single owner of the RTL-SDR.
2. Unattended AOS/LOS scheduling, event approval, technical breaks, competing passes,
   retry/recovery, stale processes, reboot startup and clock/timezone boundaries.
3. Full original audio preservation: sample/byte alignment, demodulation, disk reserves,
   interrupted WAV recovery, retry naming and prevention of overwrite/deletion.
4. Constant Doppler below/above horizon, tracker-to-recorder IQ bridge, target switching,
   preset/manual listening races, service conflicts and automatic return before a pass.
5. Per-satellite orbit freshness, NORAD/checksum validation, fallback sources,
   older-data rejection and isolation of unavailable optional targets.
6. Event discovery parsing, ambiguous/missing timezone handling, source dedup/provenance,
   cancellation/correction behavior, and never activating candidates without approval.
7. Decoder routing and aliases; valid unknown VIS vs damaged VIS; growing audio previews,
   multi-image offsets, partial/completion classification, long modes, bounded CPU/RAM,
   re-decode idempotency and output metadata accuracy.
8. Notification independence, stable keys/Message-ID, retries and uncertain SMTP outcomes.
   Consider timing/elevation fields when exact image sample positions are unavailable.
9. Local HTTP controls: Host/Origin/token validation, CSRF/DNS rebinding, path traversal,
   file/symlink access, input validation and error feedback in menu dialogs.
10. Portability, reproducible dependencies, absolute paths, unit ordering/linger behavior,
    licensing/attribution and practical storage on a small Chromebox.

Please specifically examine:
- Commit/transaction boundaries between approving an event and rebuilding passes.
- Protection against a manual-listen request racing a scheduled recorder.
- Startup failure or SIGTERM in manual_receive.py and restoration of the tracker.
- Full-pass file-clock continuity and backpressure through continuous.py / receive.py.
- Overlapping 480-second general-decoder windows and unknown-offset narrowband/DRM images.
- Third-party private decoder APIs, forced fallback and false-complete/duplicate images.
- The difference between configured/synthetically tested modes and actual RF validation.
- The additive presets catalog, unsupported catalog targets, and hard-coded station paths.

## Report format
1. Executive assessment (ready / ready with conditions / not ready, with reasons).
2. Ranked findings with evidence.
3. Requirement-to-test coverage and important missing tests.
4. Minimal recommended fix order, protecting the next real receive pass.
5. Remaining questions that cannot be answered from this snapshot.

## Established limitations — do not report these as new discoveries
- Some calendars give dates without times/timezones; explicit review is required.
- JAMX01 orbital identity and its conflicting downlink listing are unresolved.
- IO-86/LAPAN-A2 currently has no accepted fresh orbit; tracking is disabled.
- 53 analog modes plus DRM were file-tested, not all field-tested from satellites.
- Legacy AVT188 / AVT125BW and KG-STV decoding are unsupported.
- A real satellite image from the new feature build and a physical reboot were not verified.
- Recordings/images are never automatically deleted; a finite disk can eventually stop capture.
- The archive deliberately omits production mail settings, credentials and private station data.
