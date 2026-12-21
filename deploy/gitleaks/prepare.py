"""Render the Gitleaks fallback recipes without running a publisher script or an image."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/scripts"))
import check_env

COMMIT = "772ab7e53ab1d30a591a963ef3526b327442b0d4"
URL = f"https://raw.githubusercontent.com/quenchworks/images/{COMMIT}/apps/gitleaks/"
SOURCES = {
    "apko.yaml": "69b2ce031d8d26ce5b596d671f20fcc82369726e40983e644f200fb1038bb9e3",
    "melange.yaml": "b5206b75e3da5ef34f3c30411b90abb1d382c11e4cb0daab00e9944db14be19c",
}
# Archive SHA-256 from apps/gitleaks/build.conf in the pinned publisher revision.
ARCHIVE = "e90fb266d75837e75894c778bf594ab8e2787f12dce5a62651f21b893eaf9abb"
PATCH = "98850e7e3f751f8f0e94e98328084a162e22bd01d57272fe35e04776b0991735"
RENDERED = "47d332925e04cd87c1acc270baefd113c53e5d84b961c9963f89e87734f735fe"


def checked(raw, expected, name):
    if hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError("unexpected SHA-256 for " + name)
    return raw


def prepare(source=None):
    env = ROOT / ".env.local"
    errors, _ = check_env.check(os.environ.get("ONEMARKET_ENV"), env if env.exists() else ROOT / ".env.example")
    if errors:
        raise ValueError("DEV or SIM required")
    recipes = {}
    for name, expected in SOURCES.items():
        if source is None:
            with urlopen(URL + name, timeout=30) as handle:
                raw = handle.read(65536)
        else:
            raw = (source / name).read_bytes()
        recipes[name] = checked(raw, expected, name)
    patch = checked(Path(__file__).with_name("brotli.patch").read_bytes(), PATCH, "brotli.patch")
    with tempfile.TemporaryDirectory() as tmp:
        spec = Path(tmp) / "melange.yaml"
        spec.write_bytes(recipes["melange.yaml"])
        subprocess.run(["patch", "-f", "-F", "0", "-p3"], cwd=tmp, input=patch, timeout=10,
                       check=True, stdout=subprocess.PIPE)
        rendered = spec.read_bytes().replace(b"__VER__", b"8.30.1").replace(b"__SHA256__", ARCHIVE.encode())
        checked(rendered, RENDERED, "rendered melange.yaml")
    parent = ROOT / "build/remediation"
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(prefix="gitleaks.", dir=parent))
    (folder / "melange.yaml").write_bytes(rendered)
    (folder / "apko.yaml").write_bytes(recipes["apko.yaml"])
    record = dict(upstream=URL, inputs=SOURCES, archive_sha256=ARCHIVE, patch_sha256=PATCH,
                  rendered_sha256=RENDERED, release_authorized=False)
    (folder / "source.json").write_text(json.dumps(record, indent=2) + "\n")
    return folder


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="offline apps/gitleaks directory from the pinned checkout")
    args = parser.parse_args()
    try:
        print(prepare(args.source))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"Gitleaks preparation refused: {exc}")
