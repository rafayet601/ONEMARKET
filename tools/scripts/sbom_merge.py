#!/usr/bin/env python3
"""sbom_merge.py <in> <out> <archive> [staged-source]: add what syft cannot see to a CycloneDX SBOM.

Adds vendored code (cmake/third_party/components.json) and pinned container
images (deploy/docker-compose.yml, deploy/tool-images.yaml), and records the
SHA-256 of the archive the SBOM was made for.
"""
import json
from pathlib import Path
import sys

import yaml

import artifact_hashes

ROOT = Path(__file__).resolve().parents[2]


def load(root, rel):
    with root.joinpath(rel).open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)  # JSON is valid YAML


def declared(root):
    for item in load(root, "cmake/third_party/components.json")["components"]:
        yield {
            "type": "library",
            "bom-ref": item["purl"],
            "name": item["name"],
            "version": item["version"],
            "purl": item["purl"],
            "licenses": [{"license": {"id": item["license"]}}],
            "hashes": [{"alg": "SHA-256", "content": item["sha256"]}],
            "description": item["scope"],
        }
    groups = (("local service", load(root, "deploy/docker-compose.yml")["services"]),
              ("build tool", load(root, "deploy/tool-images.yaml")["tools"]))
    for role, entries in groups:
        for entry in entries.values():
            ref, digest = entry["image"].split("@")
            name, tag = ref.rsplit(":", 1)
            purl = "pkg:oci/%s@%s?repository_url=%s&tag=%s" % (name.split("/")[-1], digest.replace(":", "%3A"), name, tag)
            yield {
                "type": "container",
                "bom-ref": purl,
                "name": name,
                "version": "%s@%s" % (tag, digest),
                "purl": purl,
                "description": role + ", not distributed",
            }


def main():
    source, out, archive = sys.argv[1:4]
    root = Path(sys.argv[4]) if len(sys.argv) == 5 else ROOT
    with open(source, encoding="utf-8") as handle:
        bom = json.load(handle)
    if bom.get("bomFormat") != "CycloneDX":
        raise SystemExit("sbom_merge: %s is not a CycloneDX document" % source)
    components = bom.setdefault("components", [])
    found = len(components)
    extra = list(declared(root))
    components += extra
    bom.setdefault("metadata", {}).setdefault("properties", []).append(
        {"name": artifact_hashes.PROPERTY, "value": artifact_hashes.sha256(archive)})
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(bom, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("sbom: wrote %s (%d from syft, %d declared)" % (out, found, len(extra)))


if __name__ == "__main__":
    main()
