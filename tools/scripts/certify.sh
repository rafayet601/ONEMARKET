#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
resolve_go
export GO
umask 077
python3 tools/cert-harness/matrix.py --run
