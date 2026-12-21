#!/usr/bin/env bash
# Stops this project's containers only. Data volumes survive unless
# DOWN_VOLUMES=1.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
if ! docker_up; then
  echo "SKIPPED: Docker daemon unreachable; nothing was stopped"
  exit 0
fi
if [ "${DOWN_VOLUMES:-0}" = 1 ]; then
  compose --profile observability down --volumes
else
  compose --profile observability down
fi
