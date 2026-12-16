# Contributing during review

Submit findings or a proposed branch; do not change the live station. Follow CLAUDE.md.
No transmission, real credential commits, archive deletion or service interruption.
Read TESTING.md before running anything. Keep source changes separate from deployment.

## Shared development workflow
All application updates start in the Git repository on a separate branch and PR,
so Codex and Claude can review the same source. Pull main before branching; do not
push directly to main or force-push. Link the review issue and update MANIFEST.sha256.
Fixes require regression tests in an isolated scratch copy. Production deployment
requires explicit operator authorization, a backup, no active reception and a
15-minute margin before the next recording. Record the deployed commit and rollback.
Never overwrite station config, credentials, images, or original audio. All passes
producing any image (complete or partial) retain source audio for manual decoding;
automatic deletion stays disabled. Merge only when the operator authorizes it.
