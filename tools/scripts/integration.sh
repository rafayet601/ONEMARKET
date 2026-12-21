#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
python3 tests/integration/kafka_roundtrip.py
python3 tests/integration/postgres_roundtrip.py
python3 tests/integration/services_roundtrip.py
