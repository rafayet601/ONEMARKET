#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
cmake --preset release
cmake --build --preset release --target exchange-sim
mkdir -p build/sim
run="$(mktemp -d build/sim/session.XXXXXX)"
fixtures=tests/fixtures/sim
bin=build/release/cpp/exchange_sim/exchange-sim
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
args=("$fixtures/session.json" "$fixtures/syn-book.r1.json" "$run/journal")
"$bin" run "${args[@]}" --events > "$run/report.json"
"$bin" replay - "$fixtures/syn-book.r1.json" "$run/journal" > "$run/replay.json"
python3 - "$run" "$fixtures" <<'PY'
import json, pathlib, sys
folder, fixtures = map(pathlib.Path, sys.argv[1:])
actual = json.loads((folder / "report.json").read_bytes())
if actual != json.loads((fixtures / "expected.json").read_bytes()):
    sys.exit("simulator differs from golden report")
summary = json.loads((folder / "replay.json").read_bytes())
if summary != {k: v for k, v in actual.items() if k not in ("events", "state")}:
    sys.exit("replay diverged")
print(json.dumps(summary, indent=2))
print("Verified replay and golden report in", folder)
PY
