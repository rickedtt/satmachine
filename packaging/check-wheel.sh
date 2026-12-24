#!/usr/bin/env bash
# Install a built wheel into a clean environment, away from the source tree, and check that the
# commands and the window start. Uses a scratch station folder; never starts the engine or a radio.
set -euo pipefail
WHEEL=$(realpath "$1")
WORK=$(mktemp -d); trap 'rm -rf "$WORK"' EXIT
python3 -m venv "$WORK/venv" && "$WORK/venv/bin/pip" install -q "$WHEEL"
cd "$WORK"
unset PYTHONPATH SATMACHINE_ROOT
export SATMACHINE_HOME="$WORK/home" SATMACHINE_NO_UPDATE_CHECK=1 QT_QPA_PLATFORM=offscreen
RUN="$WORK/venv/bin/satmachine"
"$RUN" --version
"$RUN" status
"$RUN" station list-passes
"$RUN" doctor > doctor.txt || true          # no receiver here, so some checks fail
grep -q "ok .*Station settings" doctor.txt || { cat doctor.txt; echo "the installed program cannot read its settings" >&2; exit 1; }
rc=0; timeout 15 "$RUN" gui || rc=$?        # 124: still open when stopped, as it should be
[ "$rc" = 124 ] || { echo "the window closed by itself (exit $rc)" >&2; exit 1; }
echo "wheel starts: $(basename "$WHEEL")"
