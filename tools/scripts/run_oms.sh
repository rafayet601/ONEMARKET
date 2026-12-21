#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
mkdir -p build/oms
run="$(mktemp -d build/oms/session.XXXXXX)"
build/tools/omsrun tests/fixtures/sim/batch.json "$run" > "$run/first.json"
build/tools/omsrun tests/fixtures/sim/batch.json "$run" > "$run/recovered.json"
cmp "$run/first.json" "$run/recovered.json"
python3 -m json.tool "$run/result.json"
echo "Verified recovery in $run"
