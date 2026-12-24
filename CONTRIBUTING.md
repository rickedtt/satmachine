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

## Change log
Every PR that changes the program, installer or packaging adds a line under
`## [Unreleased]` in CHANGELOG.md, ending with the PR number. A release renames that
heading to `## [X.Y.Z] - YYYY-MM-DD` in the same commit that bumps pyproject.toml and
satmachine/__init__.py. The CI release job publishes that section as the GitHub release
description (tools/changelog_section.py) and refuses a tag without one;
tests/test_changelog.py fails when the current version has no entries.

## Publishing a release
Each release needs the operator's OK. After that, merge a PR that sets `packaging/RELEASE` to the
version in pyproject.toml: CI tests and builds main, then creates the tag and the GitHub release
with its files. Merges that leave that file alone, or name a version already tagged, publish
nothing (tools/release_gate.py). Pushing or publishing a `v*` tag by hand still works.
