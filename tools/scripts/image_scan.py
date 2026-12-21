"""Offline service launch guard and registry scans. Never run a scanned service."""
import argparse
import base64
import calendar
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from time import time_ns

import artifact_hashes
import check_env
import lint_pins

ROOT = Path(__file__).resolve().parents[2]
SBOM = ROOT / "build/sbom/onemarket.cdx.json"
ARCHIVE = ROOT / "build/dist/onemarket.tar.gz"
INCIDENT = ROOT / "docs/incidents/STOPLINE-1.md"
TOOL_INCIDENT = ROOT / "docs/incidents/STOPLINE-2.md"
# The owner writes this line when closing the incident. Agents cannot edit that file.
CLEARED = re.compile(r"Cleared-Scan-Manifest: sha256:([0-9a-f]{64})")
FLOOR = 4 << 30
# Keep this review input scannable, but never authorize the original build.
# Its recipe strips plugin signatures and enables an unsigned allowlist.
GRAFANA_BASE = "sha256:305b73887e68c016e513ff49e5fef704836c9ed0ce5088b1f346096fcca642b8"
DENIED = {
    "sha256:852a0d49fc4e656b022e7f23785411802c9a088c78a7c5e39f33969de9c227a7",
    "sha256:df4939fd88f9ee26401fafed5288c170bd5898da6bf640aa904192aed8f18c1c",
    # The first two proposed replacements also failed on both architectures.
    "sha256:833b867a9585a141da455dc2b57431c65cbccb27f11c91f694444cca9f777e0f",
    "sha256:69bacad2d537e24ac7f3e54cf875c3f0c2e8a985a40db3f63d27ab777748cd67",
    # Additional service findings in the December 14 review.
    "sha256:f490c33d873962c6f0cd5284ae35cb4f1672d7509098d75870d79909f61a2f92",  # clickhouse
    "sha256:01e431db4f26c46be5c9a038e52931e7a067066b4d1fa3cbf08f720481f8466d",  # object-store
    "sha256:e04987641b57704f408e31f6373ba4138ecf27cb4a165d24aabb6c38fddd0f06",  # prometheus
    "sha256:39092a1018366f304cecd4f819e26d5521d083b0b86f783fab6fd0bc3ba8944d",  # grafana
    # Also reject direct references to the scanned children (image-review.json).
    "sha256:a50f93acc0f45d8e9876a24ab6668010acfae6f897d9bdddd771002d88b67940",  # clickhouse amd64
    "sha256:8468e8de157294b01c74e320379821f038f5fd6096bda7f328342f0ceb2abbd5",  # clickhouse arm64
    "sha256:0d48da8af95e2ce80422102a17c7dada7b4b8afdec7458ed0a792846c3bb460d",  # object-store amd64
    "sha256:5e41bb5fbc6cfedd5a0a1536470ef005df6d2ffbc7fcccba02469f2df6d9edfd",  # object-store arm64
    "sha256:89c1a644817e9ad70fa2af76c84898e327c1de7063735f962e8313b1e28672c3",  # prometheus amd64
    "sha256:c523006440e714e0e53405b77e9f6ee668871d9855fc1c853fd43f5b990c34d2",  # prometheus arm64
    "sha256:65feeb036e45d80811c8d46801fc66497e22b51510b823523e79d5abef3a0226",  # grafana amd64
    "sha256:862149e5c9fc6bc4c7309de075ad6835fa1d94ed94552e5f06d5091ce5d84932",  # grafana arm64
    "sha256:8f325fc00143fed78eabe00b033a86747078bb06edc21345d06651f77ae44f30",  # kafka
    "sha256:44422f7e5faecb6785c6e909a2b5ffc890d68e0d20950b4baee80e2dd3c7854d",  # postgres
    "sha256:76af3d0116abbb33b4cd964af410d4921c33d1f663e7a95d5453a9c35a84869b",  # kafka-amd64
    "sha256:77b56ddfb7104fc5814a3d0127fcff49983220c7c7ad9bfc1f0af4d439228329",  # kafka-arm64
    "sha256:a47ffc115cc828d446c940effea9911ff81d845434449b821e260fbeab6bbf11",  # postgres-amd64
    "sha256:f1f9df4c9786240d91260ddd903d97f1886782bb61d93ac5d73efbb57efddc3c",  # postgres-arm64
} | lint_pins.BLOCKED_TOOLS


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def unique_fields(pairs):
    doc = dict(pairs)
    require(len(doc) == len(pairs), "duplicate field in image evidence")
    return doc


def evidence_json(raw):
    return json.loads(raw, object_pairs_hook=unique_fields)


def disk():
    free = shutil.disk_usage(ROOT).free
    require(free >= FLOOR, f"scan paused, {free >> 20} MiB free, need at least {FLOOR >> 20} MiB. "
                           "Use a larger scanner host. No prior reports removed.")


def targets(candidates, arm=False):
    if candidates:
        entries = lint_pins.load(ROOT, "deploy/scan-candidates.yaml")["candidates"]
        require(set(entries) == {"kafka", "postgres"}, "expected Kafka and PostgreSQL candidates")
    else:
        rows = list(lint_pins.all_images(ROOT))
        entries = {name: {"image": image} for name, image in rows}
        require(len(entries) == len(rows), "duplicate service and tool name")
    result = {} if candidates else {"sbom": None}
    require(entries, "no image pins")
    for name, entry in entries.items():
        ref = entry["image"]
        require(re.fullmatch("[a-z0-9-]+", name) and not lint_pins.image_error(ref), "invalid pin")
        if candidates:
            require(set(entry) == {"image", "amd64", "arm64"} and
                    all(isinstance(entry[a], str) and re.fullmatch(r"sha256:[0-9a-f]{64}", entry[a])
                        for a in ("amd64", "arm64")) and
                    len({entry["amd64"], entry["arm64"], ref.split("@")[1]}) == 3,
                    f"{name}: require distinct platform manifest digests")
        for arch in (("amd64", "arm64") if arm or candidates else ("amd64",)):
            key = f"{name}-{arch}"
            require(key not in result, "duplicate image target")
            result[key] = (ref, arch, entry[arch] if candidates else None)
    return result


def check_sbom(expected, raw=None, archive=None):
    if raw is None:
        raw = SBOM.read_bytes()
    bom = evidence_json(raw)
    containers = {c["name"] + ":" + c["version"] for c in bom["components"] if c["type"] == "container"}
    require(bom["bomFormat"] == "CycloneDX" and containers == {v[0] for v in expected.values() if v},
            "SBOM does not match current image pins, run make sbom")
    require(artifact_hashes.archive_property(bom) == artifact_hashes.sha256(archive or ARCHIVE),
            "SBOM describes another archive, run make sbom")
    artifact_hashes.check_inventory(bom, ROOT)
    return digest(raw)


NS = 1_000_000_000
CLOCK_SKEW_NS = 5 * 60 * NS


def fresh(value, days):
    """Return an RFC3339 instant in nanoseconds without rounding at the cutoff."""
    match = isinstance(value, str) and re.fullmatch(
        r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?(Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)",
        value, re.ASCII)
    require(match, "invalid scan timestamp")
    clock, fraction, offset = match.groups()
    stamp = datetime.fromisoformat(clock + offset.replace("Z", "+00:00"))
    instant = calendar.timegm(stamp.utctimetuple()) * NS + int((fraction or "").ljust(9, "0"))
    require(-CLOCK_SKEW_NS <= time_ns() - instant <= days * 86400 * NS, "stale or future scan evidence")
    return instant


def check_database_time(updated, scanned):
    require(fresh(updated, 5) <= fresh(scanned, 1) + CLOCK_SKEW_NS,
            "database update postdates the scan")


def resolve_indexes(expected, indexes):
    """Authenticate the raw indexes and select unambiguous Linux image descriptors."""
    refs = {target[0] for target in expected.values() if target}
    require(isinstance(indexes, dict) and set(indexes) == refs, "missing or extra image indexes")
    resolved = {}
    for ref, encoded in indexes.items():
        raw = base64.b64decode(encoded, validate=True)
        pin = ref.split("@")[1]
        require("sha256:" + digest(raw) == pin, f"{ref}: registry index digest mismatch")
        index = evidence_json(raw)
        require(index["schemaVersion"] == 2 and index["mediaType"] in (
            "application/vnd.oci.image.index.v1+json",
            "application/vnd.docker.distribution.manifest.list.v2+json")
            and isinstance(index["manifests"], list)
            and all(isinstance(m, dict) and isinstance(m.get("platform", {}), dict)
                    for m in index["manifests"]), f"{ref}: invalid image index")
        # Ignore attestations and unrelated platforms. Never choose between
        # multiple variants of a requested platform on the scanner's behalf.
        children = set()
        for arch in ("amd64", "arm64"):
            matches = [m for m in index["manifests"] if m.get("platform", {}).get("os") == "linux"
                       and m["platform"].get("architecture") == arch]
            require(len(matches) == 1, f"{ref}: missing or ambiguous linux/{arch}")
            entry = matches[0]
            child = entry["digest"]
            require(entry["mediaType"] in ("application/vnd.oci.image.manifest.v1+json",
                                           "application/vnd.docker.distribution.manifest.v2+json")
                    and type(entry["size"]) is int and entry["size"] > 0
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", child)
                    and child not in children and child != pin and child not in DENIED,
                    f"{ref}: invalid, duplicate or flagged linux/{arch} child")
            children.add(child)
            resolved[ref, arch] = entry
    return resolved


def check_image(source, target, indexes=None):
    """Check Grype's embedded image bytes against its labels and the requested pin."""
    ref, arch, expected = target
    meta = source["target"]
    require(source["type"] == "image" and meta["userInput"] == ref and
            meta["os"] == "linux" and meta["architecture"] == arch and
            (expected is None or meta["manifestDigest"] == expected), "wrong image or platform")
    tagged, index = ref.split("@")
    child = meta.get("manifestDigest", "")
    require(re.fullmatch(r"sha256:[0-9a-f]{64}", child) and child != index
            and child not in DENIED, "missing, invalid or previously flagged child manifest")
    # Registry scans emit an untagged digest, with Docker Hub canonicalized.
    repo = tagged.rsplit(":", 1)[0]
    allowed = {repo + "@" + index}
    if repo.startswith("docker.io/"):
        allowed.add("index." + repo + "@" + index)
    pulled = meta["repoDigests"]
    require(isinstance(pulled, list) and pulled and all(item in allowed for item in pulled),
            "report describes another image digest or repository")

    raw = base64.b64decode(meta["manifest"], validate=True)
    require("sha256:" + digest(raw) == child, "embedded manifest digest mismatch")
    if indexes is not None:
        entry = indexes[ref, arch]
        require(entry["digest"] == child and entry["size"] == len(raw),
                f"{ref}: scanned linux/{arch} child does not match pinned index")
    manifest = evidence_json(raw)
    raw = base64.b64decode(meta["config"], validate=True)
    descriptor = manifest["config"]
    require("sha256:" + digest(raw) == meta["imageID"] == descriptor["digest"]
            and len(raw) == descriptor["size"], "embedded image config mismatch")
    config = evidence_json(raw)
    require(config["os"] == "linux" and config["architecture"] == arch,
            "wrong embedded image platform")
    # Grype lists the uncompressed layer digests in config order. The manifest
    # instead identifies compressed layers, so only its layer count is comparable.
    layers = meta["layers"]
    require(isinstance(layers, list) and layers and isinstance(manifest["layers"], list)
            and len(layers) == len(manifest["layers"])
            and [layer["digest"] for layer in layers] == config["rootfs"]["diff_ids"],
            "scan layers do not match image config")


def validate(report, target, indexes=None):
    desc = report["descriptor"]
    db = desc["db"]["status"]
    require(desc["name"] == "grype" and desc["version"] == "0.122.1" and db["valid"] is True,
            "wrong scanner or invalid database")
    check_database_time(db["built"], desc["timestamp"])
    # Grype moves a match here when a rule suppresses it. Nothing may be suppressed.
    require(report.get("ignoredMatches") in (None, []), "report contains suppressed matches")
    source = report["source"]
    if target:
        check_image(source, target, indexes)
    else:
        require(source == {"type": "file", "target": "onemarket"}, "wrong project target")
    require(isinstance(report["matches"], list), "missing vulnerability results")
    findings = [str(m["vulnerability"]["severity"]).lower() for m in report["matches"]]
    require(set(findings) <= {"unknown", "negligible", "low", "medium", "high", "critical"},
            "unrecognized scanner severity")
    return sum(level in ("high", "critical") for level in findings)


def pins(expected):
    """The scanned targets as JSON data. Tuples become lists, as they do in a file."""
    return {name: list(target) if target else None for name, target in expected.items()}


def verify(folder, expected):
    """Check all evidence and return the SHA-256 of the manifest that was checked."""
    reports = folder / "reports"
    content = (folder / "manifest.json").read_bytes()
    manifest = evidence_json(content)
    require(set(manifest["reports"]) == set(expected) and
            {p.name for p in reports.iterdir()} == {k + ".json" for k in expected},
            "missing or extra scan targets")
    require(manifest.get("pins") == pins(expected), "reports were made for other image pins")
    indexes = None
    if "sbom" in expected:
        require(manifest["sbom_sha256"] == check_sbom(expected), "project SBOM changed")
        indexes = resolve_indexes(expected, manifest.get("indexes"))
    blocked = 0
    children = set()
    for name, target in expected.items():
        raw = (reports / (name + ".json")).read_bytes()
        require(digest(raw) == manifest["reports"][name], "changed scan output")
        report = evidence_json(raw)
        blocked += validate(report, target, indexes)
        if target:
            child = report["source"]["target"]["manifestDigest"]
            require((target[0], child) not in children, "same child manifest for different platforms")
            children.add((target[0], child))
    require(not blocked, f"{blocked} High or Critical matches")
    return digest(content)


def safe_pins(images):
    require(all(t[0].split("@")[1] != GRAFANA_BASE for t in images.values() if t),
            "Grafana review base has unsigned plugins, require a signed replacement")
    require(all(t[0].split("@")[1] not in DENIED for t in images.values() if t),
            "previously flagged image digest still present")


def review_full(folder):
    """Verify the evidence before an owner decision. This never authorizes startup."""
    images = targets(False, arm=True)
    safe_pins(images)
    return verify(folder, images)


def incident_closed(images):
    """Return the manifest hash the owner cleared, or refuse."""
    record = INCIDENT.read_bytes().decode("utf-8")
    require(record.splitlines()[0].endswith(" · CLOSED"),
            "STOP-LINE 1 is open. See docs/incidents/STOPLINE-1.md")
    # Anything that resembles the line counts, so a second or damaged one refuses.
    lines = [line for line in record.split("\n") if "cleared-scan-manifest" in line.lower()]
    cleared = CLEARED.fullmatch(lines[0]) if len(lines) == 1 else None
    require(cleared, "the closed incident needs exactly one valid Cleared-Scan-Manifest line")
    safe_pins(images)
    require(TOOL_INCIDENT.read_text(encoding="utf-8").splitlines()[0].endswith(" · CLOSED"),
            "STOP-LINE 2 is open. See docs/incidents/STOPLINE-2.md")
    return cleared.group(1)


def clearance():
    images = targets(False, arm=True)
    cleared = incident_closed(images)
    folder = os.environ.get("ONEMARKET_SCAN_REPORTS")
    require(folder, "set ONEMARKET_SCAN_REPORTS to the reviewed full scan directory")
    require(verify(Path(folder), images) == cleared, "the owner cleared a different scan manifest")
    return images


def scan(candidates, arm):
    disk()
    require(not os.environ.get("ONEMARKET_GRYPE_ARCHIVE"),
            "STOP-LINE 2: native Grype is quarantined, including for candidate scans")
    expected = targets(candidates, arm)
    scanner = lint_pins.tool_image(ROOT, "grype")
    manifest = {"reports": {}, "pins": pins(expected), "sbom_sha256": None if candidates else check_sbom(expected)}
    subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, check=True, timeout=15)
    parent = ROOT / "build/vuln"
    parent.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=parent, prefix="candidates." if candidates else "full."))
    print("Grype evidence", folder, flush=True)
    reports = folder / "reports"
    reports.mkdir()
    with tempfile.TemporaryDirectory(dir=parent) as tmp:
        temp = Path(tmp)
        indexes = None
        if not candidates:
            # Keep the exact registry bytes in the owner-reviewed manifest, so
            # launch verification never needs Docker, Buildx or network access.
            manifest["indexes"] = {}
            for ref in sorted({target[0] for target in expected.values() if target}):
                raw = subprocess.run(["docker", "buildx", "imagetools", "inspect", "--raw", ref],
                                     cwd=temp, stdout=subprocess.PIPE, timeout=90, check=True).stdout
                manifest["indexes"][ref] = base64.b64encode(raw).decode("ascii")
            indexes = resolve_indexes(expected, manifest["indexes"])
        # A fresh bind mount avoids both a root-owned named volume and reuse
        # of a database written by the quarantined scanner.
        cache = temp / "db"
        cache.mkdir()
        user = f"{os.getuid()}:{os.getgid()}" if os.getuid() else "1001:1001"
        if not os.getuid():
            os.chown(cache, 1001, 1001)
        command = ["docker", "run", "--rm", "-i", "--cap-drop=ALL",
                   "--security-opt=no-new-privileges", "--user", user, "-v", f"{cache}:/cache",
                   "-e", "GRYPE_DB_CACHE_DIR=/cache", "-e", "GRYPE_CHECK_FOR_APP_UPDATE=false",
                   scanner]
        for name, target in expected.items():
            disk()
            # Feed Grype the same bytes that passed the archive and image checks.
            payload = b"" if target else SBOM.read_bytes()
            if not target:
                require(check_sbom(expected, payload) == manifest["sbom_sha256"], "SBOM changed during scan")
            print("scanning", name, target or "CycloneDX", flush=True)
            args = ["registry:" + target[0], "--platform", "linux/" + target[1]] if target else []
            output = reports / (name + ".json")
            with output.open("xb") as dst:
                subprocess.run([*command, *args, "--quiet", "-o", "json"], cwd=temp,
                               input=payload, stdout=dst, timeout=600, check=True)
            raw = output.read_bytes()
            validate(evidence_json(raw), target, indexes)
            manifest["reports"][name] = digest(raw)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    subprocess.run([sys.executable, Path(__file__).with_name("vuln_report.py"), reports], check=True)
    verify(folder, expected)
    if candidates:
        print("Candidate screening only. No integration clearance.")
    else:
        # A new scan has a new manifest, so only its presence in the record is checked
        # here. clearance() compares the hash before anything starts.
        incident_closed(expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--candidates", action="store_true")
    options.add_argument("--also-arm64", action="store_true")
    options.add_argument("--check-launch", action="store_true")
    options.add_argument("--review-full", type=Path, metavar="DIRECTORY",
                         help="check a complete scan before owner review, without running Docker")
    args = parser.parse_args()
    try:
        env_file = ROOT / ".env.local"
        errors, _ = check_env.check(os.environ.get("ONEMARKET_ENV"),
                                    env_file if env_file.exists() else ROOT / ".env.example")
        require(not errors, "DEV or SIM required")
        if args.review_full:
            print("Full scan manifest sha256:" + review_full(args.review_full))
            print("Evidence only. Both owner decisions and launch verification still apply.")
        elif args.check_launch:
            clearance()
        else:
            # Historical --also-arm64 remains valid. Release evidence always covers both.
            scan(args.candidates, arm=True)
    except (ValueError, TypeError, KeyError, IndexError, OSError, subprocess.SubprocessError) as err:
        sys.exit(f"image scan refused: {err}")
