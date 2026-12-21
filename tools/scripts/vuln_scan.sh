#!/usr/bin/env bash
# Run a full scan or isolate replacement candidates. Prior evidence is retained.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
case "${1:-}" in
  ""|--candidates|--also-arm64) ;;
  *) die "usage: bash tools/scripts/vuln_scan.sh [--candidates|--also-arm64]" ;;
esac
[ "$#" -le 1 ] || die "expected at most one scan mode"
python3 "$SCRIPTS/image_scan.py" "$@"
