#!/usr/bin/env bash
# Runs every lint and reports all failures, not just the first.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
resolve_go
failed=""
run() { local name="$1"; shift; echo "== $name"; "$@" || failed="$failed $name"; }

check_gofmt() {
  local unformatted
  unformatted="$("$("$GO" env GOROOT)/bin/gofmt" -l go tools)" || return 1
  [ -z "$unformatted" ] || { echo "gofmt needed: $unformatted" >&2; return 1; }
}

run lint-self-tests python3 -m unittest discover -s "$SCRIPTS/tests"
run env check_env
run no-float python3 "$SCRIPTS/lint_no_float.py"
run pins python3 "$SCRIPTS/lint_pins.py"
run inventory python3 "$SCRIPTS/gen_backlog.py" --check
run adr python3 "$SCRIPTS/check_adr_immutability.py"
run guard-tests python3 .claude/hooks/test_guard.py
run gofmt check_gofmt
run go-vet "$GO" vet ./...

[ -z "$failed" ] || die "lint failed:$failed"
echo "lint: ok"
