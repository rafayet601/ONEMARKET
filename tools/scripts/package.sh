#!/usr/bin/env bash
# Stage the source and service binaries in a new directory, never over old evidence.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
dist="${1:-build/dist}"
[[ "$dist" = build/dist || "$dist" =~ ^build/package\.[a-zA-Z0-9]+/dist$ ]] || die "invalid staging path"
bash "$SCRIPTS/build.sh" release
mkdir "$dist" || die "package needs a fresh output directory"
stage_sources "$dist/stage/src"
mkdir "$dist/stage/bin"
if [ -d build/go ]; then cp build/go/* "$dist/stage/bin/"; fi
cmake --install build/release --prefix "$ROOT/$dist/stage" >/dev/null
python3 "$SCRIPTS/deterministic_tar.py" "$dist/stage" "$dist/onemarket.tar.gz"
