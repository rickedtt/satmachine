# Claude Code instructions

This is the public, sanitized SATMACHINE source (GPL-3.0-or-later), separate from any live
station. Follow CLAUDE_REVIEW_PROMPT.md and TESTING.md.

- Review source and return ranked findings. Do not deploy or fix production.
- NEVER transmit/PTT, play synthetic signals, control antenna hardware, or open SDRs.
- Do not connect to the live dashboard, SMTP service, credentials or other computers.
- Do not execute bin scripts, systemctl, hardware tests or browser-control integration tests.
- Use only explicitly permitted offline tests in a disposable copy.
- Keep recordings, received images, credentials, databases and browser state out of Git.
- Report confirmed bugs separately from risks and unverified behavior.
- Repository housekeeping is allowed; application changes need separate authorization.

## Ongoing shared development
Follow CONTRIBUTING.md for all authorized changes: branch, isolated tests, manifest,
push and PR before deployment. Every update adds its entry to CHANGELOG.md
(see CONTRIBUTING.md); the release description is taken from it. Keep Codex/Claude work visible in the same repository.
Original pass audio is retained for every image, complete or partial; cleanup disabled.
Explicit operator authorization for a named feature/deployment takes precedence over
the original review-only scope above; it never authorizes transmission or private data
in Git. Do not merge another agent's PR without operator authorization.
