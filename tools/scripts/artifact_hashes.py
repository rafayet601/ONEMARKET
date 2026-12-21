#!/usr/bin/env python3
"""Print the SHA-256 of the archive and of its SBOM as GitHub step outputs.

Fails if the SBOM was not made for this archive, or if either hash differs from
the expected one. CI uses it so that the files that are scanned and attested are
the files that were built.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
PROPERTY = "onemarket:archive-sha256"
MARKETS = "dashboard/requirements-markets.txt"


def sha256(path):
    value = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def archive_property(document):
    """The archive hash that sbom_merge.py recorded in this exact document."""
    properties = document["metadata"]["properties"]
    values = [p["value"] for p in properties if p["name"] == PROPERTY]
    if len(values) != 1:
        raise ValueError("SBOM must name exactly one archive")
    return values[0]


def markets_packages(root):
    """A missing or truncated Markets manifest must not shrink the inventory."""
    path = root.joinpath(MARKETS)
    if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
        raise ValueError(f"{MARKETS}: missing or not a regular file")
    pins = {}
    for raw in path.read_text().replace("\\\n", " ").splitlines():
        line = raw.partition("#")[0].strip()
        if not line:
            continue
        pin = re.fullmatch(r"([A-Za-z0-9_.-]+)==([0-9]+(?:\.[0-9]+)*)(?:\s+--hash=sha256:[a-f0-9]{64})+", line)
        if not pin:
            raise ValueError(f"{MARKETS}: expected an exact version and SHA-256 hash for each requirement")
        name = re.sub(r"[-_.]+", "-", pin[1]).lower()
        if name in pins:
            raise ValueError(f"{MARKETS}: duplicate pin for {name}")
        pins[name] = pin[2]
    if "websockets" not in pins:
        raise ValueError(f"{MARKETS}: missing required websockets pin")
    for name, version in pins.items():
        yield f"pkg:pypi/{name}@{version}"


def required_packages(root):
    """Check the project's pinned dependencies even when a scanner misses them."""
    # This repo uses both single-line and grouped Go require declarations.
    block = False
    for raw in (root / "go.mod").read_text().splitlines():
        line = raw.partition("//")[0].strip()
        if not line:
            continue
        if line == "require (":
            block = True
        elif line == ")":
            block = False
        elif block or line.startswith("require "):
            name, version = line.removeprefix("require ").split()
            yield f"pkg:golang/{name}@{version}"

    yield from markets_packages(root)
    for folder in ("tools", "deploy", "dashboard"):
        for path in root.joinpath(folder).rglob("requirements*.txt"):
            if path == root.joinpath(MARKETS):
                continue
            for raw in path.read_text().splitlines():
                line = raw.strip()
                if not line or line.startswith(("#", "--hash=")):
                    continue
                name, version = line.split()[0].split("==")
                name = re.sub(r"[-_.]+", "-", name).lower()
                yield f"pkg:pypi/{name}@{version}"

    vendored = json.loads((root / "cmake/third_party/components.json").read_bytes())
    for item in vendored["components"]:
        yield item["purl"]


def check_inventory(document, root):
    """A syntactically valid list of just the container pins is insufficient."""
    meta = document["metadata"]
    if meta["component"]["name"] != "onemarket" or not any(
            tool.get("name") == "syft" and tool.get("version") == "1.57.2"
            for tool in meta["tools"]["components"]):
        raise ValueError("wrong project or Syft version")
    present = {c.get("purl", "").partition("?")[0] for c in document["components"]
               if c["type"] == "library"}
    missing = set(required_packages(root)) - present
    if missing:
        raise ValueError("incomplete SBOM inventory: " + ", ".join(sorted(missing)))


def described_archive(sbom):
    with open(sbom, encoding="utf-8") as handle:
        return archive_property(json.load(handle))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--build", type=Path, default=ROOT / "build")
    parser.add_argument("--expect-archive")
    parser.add_argument("--expect-sbom")
    args = parser.parse_args()
    archive, sbom = args.build / "dist/onemarket.tar.gz", args.build / "sbom/onemarket.cdx.json"
    try:
        hashes = {"archive": sha256(archive), "sbom": sha256(sbom)}
        if described_archive(sbom) != hashes["archive"]:
            raise ValueError("SBOM describes another archive")
        # An empty expectation is a missing job output, not a request to skip.
        for name, expected in (("archive", args.expect_archive), ("sbom", args.expect_sbom)):
            if expected is not None and expected != hashes[name]:
                raise ValueError("%s is not the one that was built" % name)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print("artifact_hashes: FAILED, %s" % error, file=sys.stderr)
        return 1
    for name, value in hashes.items():
        print("%s_sha256=%s" % (name, value))
    return 0


if __name__ == "__main__":
    sys.exit(main())
