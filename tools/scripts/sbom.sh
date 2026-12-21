#!/usr/bin/env bash
# Keep the previous archive and SBOM intact until the new pair passes validation.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
tool_image syft >/dev/null || exit 1
docker_up || die "sbom needs Docker to run the pinned syft image; no SBOM was written"
mkdir -p build
work="$(mktemp -d build/package.XXXXXXXX)"
echo "SBOM work directory: $work"
bash "$SCRIPTS/package.sh" "$work/dist"
mkdir "$work/sbom"
scan_copy syft "$work/dist/stage" /stage scan dir:/stage --source-name onemarket -o cyclonedx-json > "$work/sbom/syft.cdx.json"
python3 "$SCRIPTS/sbom_merge.py" "$work/sbom/syft.cdx.json" "$work/sbom/onemarket.cdx.json" \
  "$work/dist/onemarket.tar.gz" "$work/dist/stage/src"
python3 "$SCRIPTS/artifact_hashes.py" --build "$work"
python3 "$SCRIPTS/publish_package.py" "$work"
