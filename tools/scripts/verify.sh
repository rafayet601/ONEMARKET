#!/usr/bin/env bash
# Everything that can be checked at this milestone. Runs all steps, then
# summarises. Exits 1 if a step failed and 3 if a step is not implemented yet.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
summary=""
failed=0
incomplete=0
step() {
  local name="$1" status=0
  shift
  echo "==== $name"
  "$@" || status=$?
  last_status=$status
  case "$status" in
    0) summary="$summary  ok               $name"$'\n' ;;
    3) summary="$summary  NOT_IMPLEMENTED  $name"$'\n'; incomplete=1 ;;
    *) summary="$summary  FAILED ($status)       $name"$'\n'; failed=1 ;;
  esac
}
sanitizers() { bash "$SCRIPTS/build.sh" asan-ubsan && ctest --preset asan-ubsan; }

step bootstrap bash "$SCRIPTS/bootstrap.sh"
step lint bash "$SCRIPTS/lint.sh"
step gen-contracts bash "$SCRIPTS/gen_contracts.sh"
step seed-synthetic bash "$SCRIPTS/seed_synthetic.sh"
step run-sim bash "$SCRIPTS/run_sim.sh"
step test-unit bash "$SCRIPTS/test.sh" unit
step test-property bash "$SCRIPTS/test.sh" property
step run-posttrade make run-posttrade
step run-access make run-access
step multi-and-recovery make run-multi test-recovery
step load-smoke make bench-local BENCH_SECONDS=1 BENCH_JOURNAL_RUNS=1
step certification make certify
step dashboard make test-dashboard
step sanitizers sanitizers
step actionlint python3 deploy/actionlint/check.py
step secret-scan bash "$SCRIPTS/secret_scan.sh"
if [ "$last_status" -eq 0 ]; then
  step secret-scan-tests python3 "$SCRIPTS/secret_controls.py"
else
  summary="$summary  BLOCKED          secret-scan-tests (scanner failed)"$'\n'
fi
step sbom bash "$SCRIPTS/sbom.sh"
if [ "$last_status" -eq 0 ]; then
  step vuln-scan bash "$SCRIPTS/vuln_scan.sh"
else
  summary="$summary  BLOCKED          vuln-scan (fresh SBOM required)"$'\n'
fi

printf '\nverify summary\n%s' "$summary"
[ "$failed" -eq 0 ] || die "verify failed"
[ "$incomplete" -eq 0 ] || { echo "verify: INCOMPLETE, see NOT_IMPLEMENTED above" >&2; exit 3; }
echo "verify: ok"
