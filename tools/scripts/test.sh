#!/usr/bin/env bash
# test.sh unit|property
# C++ suites are selected by CTest label. Go property tests are those named
# TestProperty*. A run that would execute nothing is never reported as a pass.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
kind="${1:?unit or property}"
resolve_go

bash "$SCRIPTS/build.sh" release
cpp_count="$(ctest --preset release -N -L "^$kind\$" | sed -n 's/^Total Tests: //p')"
go_pattern='^TestProperty'
go_names="$("$GO" test -list '^Test' ./...)"

# `go test` exits 0 when it ran nothing, so count what passed. Skipped tests do
# not count.
run_go() {
  local log="build/go-$kind.log" passed
  "$GO" test -v -count=1 "$@" ./... > "$log" 2>&1 || { cat "$log"; die "Go $kind tests failed"; }
  passed="$(grep -c '^--- PASS' "$log" || true)"
  grep '^ok' "$log" || true
  [ "$passed" -gt 0 ] || die "no Go $kind test ran"
  echo "Go $kind tests passed: $passed"
}

case "$kind" in
  unit)
    [ "$cpp_count" -gt 0 ] || die "no C++ unit tests found"
    ctest --preset release --no-tests=error -L '^unit$'
    run_go -skip "$go_pattern"
    ;;
  property)
    go_count="$(grep -c "$go_pattern" <<< "$go_names" || true)"
    if [ "$cpp_count" -eq 0 ] && [ "$go_count" -eq 0 ]; then
      not_implemented M1 "no property tests exist yet"
    fi
    if [ "$cpp_count" -gt 0 ]; then ctest --preset release --no-tests=error -L '^property$'; fi
    if [ "$go_count" -gt 0 ]; then run_go -run "$go_pattern"; fi
    ;;
  *) die "unknown test kind '$kind'" ;;
esac
