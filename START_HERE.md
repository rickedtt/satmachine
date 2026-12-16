# SATMACHINE — code review guide
> Reviewers only. To install and use the program, see [README.md](README.md).

Prepared from the deployed source on 2026-12-15 and now published under GPL-3.0-or-later
(see LICENSE). It now also installs as a desktop program (see README); the review material below is from the original station snapshot.

**Round 2 (2026-12-16):** `main` now also contains the changes merged after the first
review: decoder fixes (H1/H2), live station-speaker audio, optional WAV saving,
continuous ham listening with in-place retuning. Review the current `main`. See the
"Round 2" section of CLAUDE_REVIEW_PROMPT.md for what changed and where to look.
`review/SOURCE_HASHES.json` and `review/STATION_SNAPSHOT.json` are from the 2026-12-15
snapshot and are historical; `MANIFEST.sha256` matches the current files.

1. Give Claude Code CLAUDE_REVIEW_PROMPT.md.
2. Ask it to read this file, review/ARCHITECTURE.md, TESTING.md and OPERATIONS.md.
3. Have it return ranked findings with file/line references before proposing changes.

## Included
Current Python controller, receiver/tracker, decoder adapters, discovery, dashboard
and compact menus; preset/mode catalogs; actual user-unit definitions; Rust decoder
bridge source/lockfile; third-party receive sources/licenses; selected test source
and evidence; a screenshot; public orbit records; schema and offline fixture helper.
MANIFEST.sha256 hashes every included file except the manifest itself.
review/SOURCE_HASHES.json records hashes of original first-party input files where copied.

## Deliberately excluded
All credentials and live SMTP settings, Desktop Commander launcher/configuration,
live databases/outbox, original pass audio/IQ, received-image archives, browser state,
private station location/device identity, virtual environments, binaries and build caches.
config/station.example.toml and config/mail.example.toml are disabled review templates;
active config files are untracked and omitted. The isolated fixture helper creates its
local test config from the example.
Only exported copies were sanitized. review/REDACTIONS.json describes the changes.

## Important review context
- Receive-only. Never transmit/PTT; fixed antenna; no rotator.
- The active UMKA event has two date blocks and a technical break. Calendar boundary
  interpretation is an explicit provisional operator policy, not a published timezone.
- Discoveries remain pending until approved.
- 53 analog modes plus DRM were tested with file signals, not all on satellite RF.
- JAMX01 has unverified orbital identity/conflicting frequency reports.
- IO-86 has no accepted fresh orbit and is not enabled for tracking.
- AVT188/AVT125BW and KG-STV decoding remain unsupported.
- No physical reboot was tested; finite storage remains a material operating constraint.

## Do not run the whole tests directory
Some scripts launch the real SDR, control the live dashboard or launch transient services.
Read TESTING.md. Review code first; use only the explicitly isolated offline checks.
Never execute bin/satstation here: its deployed absolute path still points at production.
No services were stopped, restarted or reconfigured to create this package.
