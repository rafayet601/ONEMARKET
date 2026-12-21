#!/usr/bin/env bash
# Checks the contracts, then that the test vectors, the sample manifest and the
# values quoted in the ADRs still match their generator. Runs both and reports both.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
[ -f tools/schemactl/main.go ] || not_implemented M0 "tools/schemactl does not exist yet"
resolve_go
failed=""
"$GO" run ./tools/schemactl check || failed="$failed schemactl"
python3 tools/schemactl/testdata/gen_vectors.py --check || failed="$failed gen_vectors"
[ -z "$failed" ] || die "gen-contracts failed:$failed"
