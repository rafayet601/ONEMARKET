#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
umask 077
mkdir -p build/posttrade
run="$(mktemp -d build/posttrade/session.XXXXXX)"
fixtures=tests/fixtures/posttrade
mkdir "$run/standard" "$run/activity"
build/tools/omsrun tests/fixtures/sim/batch.json "$run/standard" > "$run/broker.json"
build/tools/omsrun "$fixtures/activity.json" "$run/activity" > "$run/activity-broker.json"
for session in standard activity; do
  python3 tools/replayctl/replayctl.py capture "$run/$session/journal" "$run/$session-history" > "$run/$session.sha256"
done
for scenario in clean failure review; do
  session=standard
  if [ "$scenario" = review ]; then session=activity; fi
  args=("$run/$session" "$fixtures/$scenario.json" "$run/$scenario.json")
  build/tools/posttrade "${args[@]}" > "$run/$scenario-first.json"
  build/tools/posttrade "${args[@]}" > "$run/$scenario-replay.json"
  cmp "$run/$scenario-first.json" "$run/$scenario-replay.json"
done
python3 - "$run" "$fixtures" <<'PY'
import hashlib, json, sys
from pathlib import Path
run, fixtures = map(Path, sys.argv[1:])
for name in ("clean", "failure", "review"):
    report = json.loads((run / f"{name}.json").read_bytes())
    state = report["state"]
    data = json.dumps(state, sort_keys=True, separators=(",", ":")).encode()
    if hashlib.sha256(data).hexdigest() != report["state_hash"] or report != json.loads((fixtures / f"expected-{name}.json").read_bytes()):
        sys.exit("post-trade golden mismatch")
    history = run / ("activity-history" if name == "review" else "standard-history")
    if json.loads((history / "manifest.json").read_bytes())["journal_hash"] != state["journal_hash"]:
        sys.exit("wrong source journal")
    ticks = map(json.loads, (history / "ticks.ndjson").read_bytes().splitlines())
    prints = [e["payload"] for e in ticks if e["payload"]["kind"] == "TRADE"]
    ledger = state["ledger"]
    trades = [o["trade"] for o in ledger["obligations"]]
    def terms(rows):
        return [(r["instrument_id"], r["price_ticks"], r["qty_units"]) for r in rows]
    if terms(prints) != terms(trades) or not ledger["reconciled"]:
        sys.exit("market and settlement evidence disagree")
    print(name, "executions", len(trades), "settled", ledger["settled"], "exceptions",
          len(ledger["exceptions"]), "alerts", [c["pattern"] for c in state["review_cases"]])
print("Verified replay and three reference reports in", run)
PY
