#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
mkdir -p build/md
run="$(mktemp -d build/md/session.XXXXXX)"
fixtures=tests/fixtures/sim
build/release/cpp/exchange_sim/exchange-sim run "$fixtures/session.json" \
  "$fixtures/syn-book.r1.json" "$run/journal" > "$run/exchange.json"
ctl=tools/replayctl/replayctl.py
pin="$(python3 "$ctl" capture "$run/journal" "$run/history")"
cmp "$run/history/manifest.json" tests/fixtures/md/expected.json
cmp "$run/history/ticks.ndjson" tests/fixtures/md/expected.ndjson
echo "$pin" > "$run/manifest.sha256"
args=(replay "$run/history" "$pin" sim-analyst)
python3 "$ctl" "${args[@]}" > "$run/replay.json"
python3 "$ctl" "${args[@]}" --recover > "$run/recovered.json"
cmp "$run/replay.json" "$run/recovered.json"
cat "$run/replay.json"
echo "Verified feed and checkpoint recovery in $run"
