#!/usr/bin/env bash
# Run once from a freshly extracted private pilot kit. Never reuse a build.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
[ "${ONEMARKET_ENV-}" = SIM ] || die "set ONEMARKET_ENV=SIM"
[ "$(uname -sm)" = "Linux x86_64" ] || die "the pinned history wheel needs Linux x86-64 for this run"
[ "$(id -u)" != 0 ] || die "run the browser checks as an ordinary user"
[ -f SHA256SUMS ] && [ ! -L SHA256SUMS ] || die "extract the private pilot kit first"
for required in python3.12 go gcc-14 g++-14 make node sha256sum; do
  command -v "$required" >/dev/null || die "missing $required"
done

umask 077
sha256sum --strict --quiet -c SHA256SUMS
mkdir build || die "use a fresh extraction and retain the previous run"
export CC=gcc-14 CXX=g++-14 GOTOOLCHAIN=local GOWORK=off
export PYTHONNOUSERSITE=1 PYTHONDONTWRITEBYTECODE=1
unset PYTHONPATH PYTHONHOME MAKEFLAGS MFLAGS MAKEFILES
python3.12 -m venv build/venv
export PATH="$ROOT/build/venv/bin:$PATH"
export MARKETS_PYTHON=python3
python3 -m pip install --require-hashes --only-binary=:all: \
  -r tools/scripts/requirements.txt -r tools/scripts/requirements-ci.txt
python3 -m pip install --require-hashes --only-binary=:all: --no-deps \
  --target build/md-python -r tools/replayctl/requirements.txt
python3 -m pip install --require-hashes --only-binary=:all: --no-deps \
  -r dashboard/requirements-markets.txt
go mod download
go mod verify
make bootstrap
make pilot-preflight
python3 -B -m unittest discover -s tools/scripts/tests

# Check the one new report even on failure, preserving both exit codes.
collected=0
PILOT_STEP_SUMMARY=1 GITHUB_STEP_SUMMARY="$ROOT/build/pilot-summary.md" \
  make pilot-evidence || collected=$?
shopt -s nullglob
runs=(build/pilot/run.*)
[ "${#runs[@]}" -eq 1 ] || die "expected exactly one fresh pilot run"
checked=0
make pilot-checkpoint PILOT_RUN="${runs[0]}" || checked=$?
sha256sum --strict --quiet -c SHA256SUMS
[ "$collected" -eq 0 ] && [ "$checked" -eq 0 ] ||
  die "pilot incomplete (collection $collected, checkpoint $checked)"
summary=build/pilot-summary.md
digest=$(sha256sum "${runs[0]}/report.json")
# Reject a stale or ambiguous summary even when the named run itself is valid.
[[ -f "$summary" && ! -L "$summary" &&
   "$(grep '^Report SHA-256' "$summary")" == "Report SHA-256 \`${digest%% *}\`" ]] ||
  die "expected one summary digest matching the checked pilot report"
printf '%s\n' "$digest"
echo "Retain build/pilot-summary.md, ${runs[0]}, the dashboard and receipt reports privately."
