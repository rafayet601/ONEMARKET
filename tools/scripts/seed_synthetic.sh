#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
resolve_go
mkdir -p build/fixtures
tmp="$(mktemp build/fixtures/duplicate.XXXXXX)"
trap 'rm -f "$tmp"' EXIT
"$GO" run ./tools/fixturegen > "$tmp"
cmp "$tmp" tests/fixtures/duplicate-execution.json
mv "$tmp" build/fixtures/duplicate-execution.json
echo "Verified build/fixtures/duplicate-execution.json"
