#!/bin/bash
# Finder entry point for the local SIM checkout. Do not change system settings.
set -eu
cd "$(dirname "$0")"
export PATH="/usr/local/bin:/opt/homebrew/bin:/Applications/Docker.app/Contents/Resources/bin:$PATH"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
status=0
python3 -B tools/scripts/docker_check.py --start-desktop || status=$?
if [ "$status" -eq 0 ]; then
  echo "Docker is reachable from this Terminal. This check did not start OneMarket services."
fi
if [ -t 0 ]; then
  read -r -p "Press Return to close. " _ || true
fi
exit "$status"
