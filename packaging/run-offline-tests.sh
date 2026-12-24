#!/usr/bin/env bash
# Run the explicitly offline test suites (TESTING.md) in a disposable scratch copy.
# Never touches an SDR, audio device, the network, SMTP or systemd.
set -euo pipefail
REPO=$(cd "$(dirname "$0")/.." && pwd)
SCRATCH=$(mktemp -d); trap 'rm -rf "$SCRATCH"' EXIT
tar -C "$REPO" --exclude=.git --exclude=data --exclude=archive --exclude=latest --exclude=config/station.toml --exclude=config/mail.toml -cf - . | tar -C "$SCRATCH" -xf -
cd "$SCRATCH"
unset SATMACHINE_HOME
export SATMACHINE_NO_UPDATE_CHECK=1
export QT_QPA_PLATFORM=offscreen PYTHONPATH=src:vendor/sstv
python review/init_offline_fixture.py
status=0
for t in reliability features discovery_sources orbit_updates decode_windows audio_monitor dashboard_access speaker_keepalive manual_retune station_identity sdr_devices desktop updater text_encoding changelog imgdrop; do
  echo "== tests/test_$t.py"
  python "tests/test_$t.py" || status=1
done
exit $status
