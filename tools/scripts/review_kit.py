"""Export only the inputs for independent registry review. Never publish or launch."""
import gzip
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile

ROOT = Path(__file__).resolve().parents[2]

# Explicit paths only. No build output, incident records, checkout history,
# developer settings, registry credentials, or local environment overrides.
FILES = (
    ".env.example", ".github/workflows/ci.yml", ".gitignore", ".gitleaks.toml",
    "go.mod", "cmake/third_party/components.json", "tools/replayctl/requirements.txt",
    "dashboard/requirements-markets.txt",
    "deploy/docker-compose.yml", "deploy/tool-images.yaml", "deploy/scan-candidates.yaml",
    "deploy/grafana/prepare.py", "deploy/grafana/plugin-signing-key.asc",
    "deploy/grafana/Dockerfile", "deploy/grafana/.dockerignore", "deploy/grafana/README.md",
    "deploy/actionlint/Dockerfile", "deploy/actionlint/.dockerignore",
    "deploy/actionlint/check.py", "deploy/actionlint/requirements.txt",
    "deploy/gitleaks/brotli.patch", "deploy/gitleaks/prepare.py", "deploy/gitleaks/README.md",
    "deploy/clickhouse/remove-default.xml", "deploy/clickhouse/low-memory.xml",
    "deploy/observability/prometheus.yaml", "deploy/observability/grafana/datasources.yaml",
    "deploy/observability/otel-collector.yaml",
    "docs/architecture/image-remediation.md", "docs/architecture/scanner-rebuild.md",
    "docs/certification/image-review.json",
    "tests/integration/isolated.py", "tests/integration/services_roundtrip.py",
    "tools/scripts/requirements.txt", "tools/scripts/requirements-ci.txt",
    "tools/scripts/artifact_hashes.py", "tools/scripts/check_env.py",
    "tools/scripts/common.sh", "tools/scripts/secret_scan.sh", "tools/scripts/sbom_merge.py",
    "tools/scripts/image_scan.py", "tools/scripts/lint_pins.py", "tools/scripts/publish_package.py",
    "tools/scripts/review_images.py", "tools/scripts/scanner_rebuild.py",
    "tools/scripts/tests/test_grafana_plugin.py", "tools/scripts/tests/test_grafana_receipt.py",
    "tools/scripts/tests/test_image_scan.py", "tools/scripts/tests/test_package_publication.py",
    "tools/scripts/tests/test_review_images.py", "tools/scripts/tests/test_services_roundtrip.py",
    "tools/scripts/tests/test_scanner_rebuild.py",
    "tools/scripts/tests/test_secret_scan_native.py", "tools/scripts/tests/test_tool_replacements.py",
    "docs/runbooks/image-review-kit.md",
)


def bundle(root, out):
    payload = {}
    for name in FILES:
        path = root.joinpath(name)
        if not path.is_relative_to(root) or ".." in path.parts or path.resolve(strict=True) != path or not path.is_file():
            raise ValueError("unsafe review input: " + name)
        key = "REVIEW.md" if name == "docs/runbooks/image-review-kit.md" else name
        payload[key] = path.read_bytes()
    payload["SHA256SUMS"] = "".join(
        f"{hashlib.sha256(data).hexdigest()}  {key}\n" for key, data in sorted(payload.items())
    ).encode()
    with gzip.GzipFile("", "wb", fileobj=out, mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w", format=tarfile.USTAR_FORMAT) as archive:
            for key, data in sorted(payload.items()):
                entry = tarfile.TarInfo("review-kit/" + key)
                entry.mode, entry.size = 0o644, len(data)
                archive.addfile(entry, io.BytesIO(data))


def main():
    parent = ROOT / "build/remediation"
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="kit.", dir=parent))
    path = folder / "review-kit.tar.gz"
    with path.open("xb") as out:
        bundle(ROOT, out)
    print(hashlib.sha256(path.read_bytes()).hexdigest(), path.relative_to(ROOT))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(f"review kit refused: {exc}")
