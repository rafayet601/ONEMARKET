"""Collect independent evidence for both STOP-LINE reviews without starting a target.

Run on a trusted host with independently provisioned Cosign and Trivy. This
writes a separate review directory. It cannot create launch evidence.
"""
import argparse
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from typing import NamedTuple
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import artifact_hashes
import check_env
import image_scan
import lint_pins
import scanner_rebuild
from image_scan import ROOT, digest, disk, evidence_json, fresh, require, unique_fields

SERVICES = {"clickhouse": "clickhouse", "object-store": "seaweedfs",
            "prometheus": "prometheus", "grafana": "grafana"}
TOOLS = {"syft", "grype", "gitleaks"}
INPUTS = {"go", "shellcheck", "python"}
ARCHES = ("amd64", "arm64")
REPO = "https://github.com/quenchworks/images"
PREFIX = "ghcr.io/quenchworks/images/"
SLSA = "https://slsa.dev/provenance/v1"
SPDX = "https://spdx.dev/Document/v2.3"
SHA = re.compile(r"sha256:[0-9a-f]{64}")
ISSUER = "https://token.actions.githubusercontent.com"
COSIGN_VERSION = "3.1.6"
TRIVY_VERSION = "0.77.0"
RECEIPT_SCHEMA = "onemarket.review.v1"
RECEIPT_FILES = ("review.json", "tool-hashes.json", "tool-versions.json")
METADATA_LIMIT = 2 << 20
# Paths come from the publisher recipes. The Grafana executable is a symlink
# under /usr/bin, so inspect the actual file under /usr/share.
GO_TARGETS = {"grype": "usr/bin/grype", "syft": "usr/bin/syft", "gitleaks": "usr/bin/gitleaks",
              "grafana": "usr/share/grafana/bin/grafana", "prometheus": "usr/bin/prometheus",
              "seaweedfs": "usr/bin/weed"}


def package_name(app, version):
    if app in ("go", "python"):
        return app + "-" + version.rsplit(".", 1)[0]
    return "quench-" + app


def package_version(actual, expected):
    # Wolfi's packaging revision is numeric. Splitting at "-r" would also
    # silently accept a prerelease such as 1.2.3-rc1 for a stable 1.2.3 pin.
    return isinstance(actual, str) and re.fullmatch(re.escape(expected) + r"(?:-r[0-9]+)?", actual) is not None


def grafana_input(recipe):
    ref = PREFIX + "grafana:13.4.0@" + image_scan.GRAFANA_BASE
    stages = re.findall(r"^[ \t]*FROM\b.*$", recipe, re.M | re.I)
    require(stages == [f"FROM {ref} AS publisher", "FROM scratch"], "unrecognized Grafana base or stage")
    return ref


def proposals():
    services = lint_pins.load(ROOT, "deploy/docker-compose.yml")["services"]
    tools = lint_pins.load(ROOT, "deploy/tool-images.yaml")["candidates"]
    require(set(tools) == TOOLS, "incomplete tool proposals")
    pins = {app: services[key]["image"] for key, app in SERVICES.items()}
    # The reviewed publisher image is an input, even after a signed rebuild
    # replaces the original in Compose. Never enroll a local rebuild as a
    # publisher image or assume its attestations carry over.
    pins["grafana"] = grafana_input((ROOT / "deploy/grafana/Dockerfile").read_text())
    pins.update({key: entry["image"] for key, entry in tools.items()})
    recipe = (ROOT / "deploy/actionlint/Dockerfile").read_text()
    bases = re.findall(r"^[ \t]*FROM[ \t]+(\S+)", recipe, re.M | re.I)
    require(len(bases) == len(INPUTS), "unexpected actionlint inputs")
    for ref in bases:
        pins[ref.split(":")[0].split("/")[-1]] = ref
    require(set(pins) == set(SERVICES.values()) | TOOLS | INPUTS, "missing review input")
    for app, ref in pins.items():
        require(not lint_pins.image_error(ref) and ref.startswith(PREFIX + app + ":")
                and ref.split("@")[1] not in image_scan.DENIED, f"{app}: unexpected publisher or pin")
    return pins


class NoRedirect(HTTPRedirectHandler):
    # Return the redirect response without copying headers or reading an
    # unbounded response body. Only the GHCR blob request may follow one.
    def http_error_302(self, req, fp, code, msg, headers):
        return fp

    http_error_301 = http_error_303 = http_error_307 = http_error_308 = http_error_302


def get(url, limit=METADATA_LIMIT, **headers):
    request = Request(url, headers=headers)
    require(request.type == "https" and request.host == "ghcr.io", "unexpected registry origin")
    opener = build_opener(NoRedirect())
    for hop in (0, 1):
        with opener.open(request, timeout=40) as response:
            if response.status == 200:
                raw = response.read(limit)
                require(len(raw) < limit, "oversized registry metadata or blob")
                return raw
            locations = response.headers.get_all("Location", [])
            require(hop == 0 and "/blobs/" in request.selector and response.status in (301, 302, 303, 307, 308)
                    and len(locations) == 1, "unexpected registry response or redirect")
            target = urlsplit(locations[0])
            require(target.scheme == "https" and target.netloc == "pkg-containers.githubusercontent.com"
                    and not target.fragment, "unsafe registry redirect")
            # Signed storage URLs require neither GHCR credentials nor the
            # manifest Accept header. Never record the redirect URL.
            request = Request(locations[0])


def manifests(app, pin, folder):
    """Use only anonymous pull credentials for manifests and configuration blobs."""
    repo = "quenchworks/images/" + app
    auth = evidence_json(get("https://ghcr.io/token?service=ghcr.io&scope=repository:" + repo + ":pull"))

    def fetch(sha, filename, resource):
        headers = {"Authorization": "Bearer " + auth["token"]}
        if resource == "manifests":
            headers["Accept"] = "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json"
        return get("https://ghcr.io/v2/" + repo + "/" + resource + "/" + sha, **headers)

    return resolve_index(pin, fetch, output=folder)


def collect_rebuild(app, commit, platforms, folder):
    """Fetch only authenticated child layers and the two reviewed source files."""
    repo = "quenchworks/images/" + app
    auth = evidence_json(get("https://ghcr.io/token?service=ghcr.io&scope=repository:" + repo + ":pull"))

    def read(name, limit, resource):
        if resource is None:
            return folder.joinpath(name).read_bytes()
        if SHA.fullmatch(resource):
            raw = get("https://ghcr.io/v2/" + repo + "/blobs/" + resource, limit=limit,
                      Authorization="Bearer " + auth["token"])
        else:
            require(resource.startswith(scanner_rebuild.SOURCE), "unexpected scanner source origin")
            with build_opener(NoRedirect()).open(Request(resource), timeout=40) as response:
                require(response.status == 200, "unexpected scanner source response")
                raw = response.read(limit)
                require(len(raw) < limit, "oversized scanner source")
        with folder.joinpath(name).open("xb") as output:
            output.write(raw)
        return raw

    return scanner_rebuild.verify(app, commit, platforms, read)


class Platform(NamedTuple):
    manifest: str
    image_id: str
    layers: list
    user: str
    diff_ids: list


def resolve_index(pin, load, output=None):
    """Follow the same index-to-config chain for registry and saved evidence."""
    def read(sha, name, size=None, resource="manifests"):
        require(isinstance(sha, str) and SHA.fullmatch(sha), "malformed registry digest")
        if name != "index":
            require(type(size) is int and 0 < size < METADATA_LIMIT, "invalid registry descriptor size")
        filename = name + ".json"
        raw = load(sha, filename, resource)
        require("sha256:" + digest(raw) == sha, "registry digest mismatch")
        require(len(raw) < METADATA_LIMIT and (size is None or len(raw) == size), "registry size mismatch")
        if output is not None:
            output.joinpath(filename).write_bytes(raw)
        return evidence_json(raw)

    index = pin.split("@")[1]
    entries = read(index, "index")["manifests"]
    platforms = {}
    for arch in ARCHES:
        found = [m for m in entries if m["platform"]["os"] == "linux"
                 and m["platform"]["architecture"] == arch]
        require(len(found) == 1, f"missing or ambiguous linux/{arch}")
        entry = found[0]
        child = entry["digest"]
        require(child not in image_scan.DENIED, "flagged child")
        manifest = read(child, arch, entry.get("size"))
        descriptor = manifest["config"]
        image_id = descriptor["digest"]
        config = read(image_id, arch + "-config", descriptor.get("size"), "blobs")
        require(config["os"] == "linux" and config["architecture"] == arch, "wrong registry image platform")
        user = config["config"]["User"]
        require(user in ("1001", "1001:1001"), "unexpected registry runtime user")
        layers = [item["digest"] for item in manifest["layers"]]
        require(layers and all(SHA.fullmatch(d) for d in layers), "missing or malformed image layers")
        rootfs = config["rootfs"]
        diff_ids = rootfs["diff_ids"]
        require(rootfs["type"] == "layers" and isinstance(diff_ids, list) and len(diff_ids) == len(layers)
                and all(isinstance(d, str) and SHA.fullmatch(d) for d in diff_ids), "invalid registry rootfs")
        platforms[arch] = Platform(child, image_id, layers, user, diff_ids)
    require(len({p.manifest for p in platforms.values()}) == len({p.image_id for p in platforms.values()}) == 2,
            "duplicate platform content")
    return platforms


def identity(app):
    return f"{REPO}/.github/workflows/build-{app}.yml@refs/heads/main"


def check_spdx(doc, app, repo, index, version):
    """Require the publisher's document -> pinned image -> application chain."""
    packages = doc["packages"]
    images = [p for p in packages if p["name"] == repo]
    matches = [p for p in packages if p["name"] == package_name(app, version)]
    require(len(matches) == 1 and package_version(matches[0].get("versionInfo"), version),
            f"{app}: wrong or ambiguous SPDX package/version")
    # The publisher's Syft root uses versionInfo for the signed index.
    # Its separate source checksum is not the platform manifest/config ID.
    require(doc["spdxVersion"] == "SPDX-2.3" and doc.get("name") == repo and len(images) == 1
            and images[0].get("versionInfo") == index, f"{app}: wrong SPDX image")
    ids = [doc.get("SPDXID")] + [p.get("SPDXID") for p in packages]
    require(all(isinstance(i, str) and re.fullmatch(r"SPDXRef-[A-Za-z0-9.-]+", i) for i in ids)
            and len(set(ids)) == len(ids), f"{app}: missing or ambiguous SPDX identity")
    root, package = images[0]["SPDXID"], matches[0]["SPDXID"]
    require(not any(f.get("SPDXID") in (doc["SPDXID"], root, package) for f in doc.get("files", [])),
            f"{app}: ambiguous SPDX file identity")
    edges = doc.get("relationships", [])
    describes = [(r["spdxElementId"], r["relatedSpdxElement"]) for r in edges
                 if r["relationshipType"] == "DESCRIBES"]
    require(describes == [(doc["SPDXID"], root)] and doc.get("documentDescribes", [root]) == [root],
            f"{app}: SPDX document must describe the pinned image")
    require(any(r["relationshipType"] == "CONTAINS" and r["spdxElementId"] == root
                and r["relatedSpdxElement"] == package for r in edges),
            f"{app}: SPDX application detached from image")


def check_claims(app, pin, signature, provenance, sbom):
    """Cross-check the actual claims after Cosign verifies the signatures."""
    tag, index = pin.split("@")
    repo, version = tag.rsplit(":", 1)
    require(isinstance(signature, list) and signature, "missing verified signature")
    commits = set()
    for sig in signature:
        critical = sig["critical"]
        require(critical["identity"]["docker-reference"] == repo and
                critical["image"]["docker-manifest-digest"] == index, "wrong signature target")
        opts = sig["optional"]
        require(opts["Issuer"] == ISSUER and opts["Subject"] == identity(app), "wrong signing workflow")
        commits.add(opts["1.3.6.1.4.1.57264.1.3"])
    require(len(commits) == 1, "ambiguous signature workflow SHAs")
    commit, = commits
    require(re.fullmatch("[0-9a-f]{40}", commit), "invalid workflow SHA")

    def predicate(envelope, kind):
        statement = evidence_json(base64.b64decode(envelope["payload"], validate=True))
        require(envelope["payloadType"] == "application/vnd.in-toto+json" and
                statement["_type"] == "https://in-toto.io/Statement/v1" and
                statement["predicateType"] == kind and statement["subject"] ==
                [{"name": repo, "digest": {"sha256": index.split(":")[1]}}], "wrong attestation subject")
        return statement["predicate"]

    require(provenance and sbom, "missing verified attestations")
    for envelope in provenance if isinstance(provenance, list) else [provenance]:
        build = predicate(envelope, SLSA)
        definition = build["buildDefinition"]
        workflow = definition["externalParameters"]["workflow"]
        sources = [d["digest"]["gitCommit"] for d in definition["resolvedDependencies"]
                   if d["uri"] == "git+" + REPO + "@refs/heads/main"]
        require(build["runDetails"]["builder"]["id"] == identity(app) and
                definition["buildType"] == "https://actions.github.io/buildtypes/workflow/v1" and
                workflow["repository"] == REPO and workflow["ref"] == "refs/heads/main" and
                workflow["path"] == f".github/workflows/build-{app}.yml" and sources == [commit],
                "wrong workflow or source commit")
    for envelope in sbom if isinstance(sbom, list) else [sbom]:
        check_spdx(predicate(envelope, SPDX), app, repo, index, version)
    return commit


def attestation_stream(raw):
    """Cosign 3.1.6 prints each matching envelope separately, including any internal newlines."""
    text = raw.decode("utf-8")
    decoder = json.JSONDecoder(object_pairs_hook=unique_fields)
    envelopes = []
    offset = 0
    next_value = re.compile(r"\S")
    while match := next_value.search(text, offset):
        envelope, offset = decoder.raw_decode(text, match.start())
        require(isinstance(envelope, dict), "expected a verified attestation envelope")
        envelopes.append(envelope)
    require(envelopes, "missing verified attestations")
    return envelopes


def collect_claims(app, pin, folder, run):
    image = PREFIX + app + "@" + pin.split("@")[1]
    flags = ["--certificate-identity", identity(app), "--certificate-oidc-issuer",
             ISSUER, image]
    claims = []
    for name, args in (("signature", ["verify", "--new-bundle-format=false"]),
                       ("provenance", ["verify-attestation", "--type", SLSA]),
                       ("spdx", ["verify-attestation", "--type", SPDX])):
        raw = run("cosign", *args, *flags)
        path = folder / (name + ".json")
        path.write_bytes(raw)
        if name == "signature":
            claims.append(evidence_json(raw))
        else:
            envelopes = attestation_stream(raw)
            if len(envelopes) > 1:
                path.rename(path.with_suffix(".jsonstream"))
            claims.append(envelopes)
    return check_claims(app, pin, *claims)


TRIVY_FLAGS = ("--scanners", "vuln", "--format", "json", "--list-all-pkgs", "--show-suppressed",
               "--skip-version-check", "--disable-telemetry", "--detection-priority", "comprehensive",
               "--ignore-unfixed=false", "--ignorefile", os.devnull)


def trivy_blockers(report):
    require(report["SchemaVersion"] == 2 and report["Trivy"]["Version"] == TRIVY_VERSION
            and not report["Trivy"].get("Server"), "unexpected scanner or report schema")
    fresh(report["CreatedAt"], 1)
    blocking = []
    for result in report["Results"]:
        require(not result.get("ExperimentalModifiedFindings"), "modified or suppressed findings")
        for match in result.get("Vulnerabilities", []):
            level = match["Severity"]
            require(level in ("UNKNOWN", "LOW", "MEDIUM", "HIGH", "CRITICAL"), "invalid severity")
            if level in ("HIGH", "CRITICAL"):
                blocking.append(match["VulnerabilityID"])
    return blocking


def check_layers(meta, platform):
    # Trivy 0.77.0 reports the registry blob's Digest separately from the
    # uncompressed DiffID. Compare each in manifest order, never as a set.
    layers = meta.get("Layers")
    require(isinstance(layers, list) and layers and [item.get("Digest") for item in layers] == platform.layers,
            "scan layers do not match platform manifest")
    diff_ids = [item.get("DiffID") for item in layers]
    rootfs = meta["ImageConfig"].get("rootfs", {})
    require(rootfs.get("type") == "layers"
            and diff_ids == rootfs.get("diff_ids") == meta.get("DiffIDs") == platform.diff_ids,
            "scan layers do not match registry image configuration")


def go_blockers(report, target, required=(), *, compiler=None):
    """A single installed executable must account for every required dependency."""
    matches = [r for r in report["Results"]
               if r.get("Class") == "lang-pkgs" and r.get("Type") == "gobinary"
               and r.get("Target", "").removeprefix("/") == target]
    if len(matches) != 1:
        return ["missing or ambiguous Go binary coverage for " + target]
    packages = matches[0].get("Packages", [])
    failures = []
    for name in sorted({"stdlib", *required}):
        found = [p for p in packages if p["Name"] == name]
        if len(found) != 1:
            failures.append(f"missing or ambiguous {name} in {target}")
        elif name == "stdlib":
            value = found[0].get("Version")
            parsed = isinstance(value, str) and re.fullmatch(
                r"(?:go|v)?(1)\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,3})", value)
            if not parsed:
                failures.append("invalid Go standard library version in " + target)
                continue
            # December 2026 patch releases on the two maintained branches.
            version = tuple(map(int, parsed.groups()))
            if version < (1, 26, 12) or (1, 27, 0) <= version < (1, 27, 5):
                failures.append(f"Go standard library below review baseline in {target}: {value}")
            if compiler is not None and ".".join(parsed.groups()) != compiler:
                failures.append("Go compiler disagrees with installed binary in " + target)
    return failures


def check_trivy(report, ref, arch, version, platform, *, compiler=None):
    app = ref.split("@")[0].split("/")[-1]
    meta = report["Metadata"]
    cfg = meta["ImageConfig"]
    blocking = trivy_blockers(report)
    require(report["ArtifactName"] == ref and report["ArtifactType"] == "container_image"
            and meta["ImageID"] == platform.image_id
            and meta["RepoDigests"] == [ref] and cfg["os"] == "linux" and cfg["architecture"] == arch,
            "wrong scanned image or architecture")
    require(cfg["config"]["User"] == platform.user, "scan user does not match registry image configuration")
    check_layers(meta, platform)
    packages, os_packages = [], []
    for result in report["Results"]:
        inventory = result.get("Packages", [])
        packages.extend(inventory)
        if result["Class"] == "os-pkgs" and result["Type"] == "wolfi":
            os_packages.extend(inventory)
    require(packages, "empty package inventory")
    versions = {p.get("Version") for p in os_packages if p["Name"] == package_name(app, version)}
    if len(versions) != 1 or not package_version(next(iter(versions)), version):
        blocking.append("missing or conflicting Wolfi application package/version")
    if app == "grafana":
        # The publisher's apps/grafana/build.conf and melange.yaml preserve
        # the Prometheus executable's hyphens before the platform suffix.
        plugin = ("usr/share/grafana/data/plugins-bundled/prometheus/"
                  "gpx_grafana-prometheus-datasource_linux_" + arch)
        for failure in go_blockers(report, plugin):
            blocking.append("missing Prometheus plugin assurance: " + failure)
    # An advisory missing from a second scanner must not erase known Go findings.
    floors = {"github.com/andybalholm/brotli": (1, 2, 7), "github.com/klauspost/compress": (1, 20, 2),
              "golang.org/x/text": (0, 39, 0), "github.com/openfga/openfga": (1, 23, 0)}
    # Trivy reports the effective Go replacement path. This is a coverage
    # check only, not proof that the source at that path contains the fix.
    expected = {"gitleaks": set(floors) - {"github.com/openfga/openfga"},
                "grafana": {"github.com/openfga/openfga"},
                "grype": {scanner_rebuild.REPLACEMENT}, "syft": {scanner_rebuild.REPLACEMENT}}
    if app in scanner_rebuild.RECIPES and compiler is None:
        blocking.append("missing compiler evidence from the scanner binary")
    if app in GO_TARGETS:
        blocking.extend(go_blockers(report, GO_TARGETS[app], expected.get(app, ()), compiler=compiler))
    for p in packages:
        name = p["Name"]
        if name == "github.com/blakesmith/ar":
            blocking.append("review ar patch and Go build metadata")
        if name in floors:
            version_text = p.get("Version")
            v = isinstance(version_text, str) and re.fullmatch(r"v?([0-9]+)\.([0-9]+)\.([0-9]+)", version_text)
            if not v or tuple(map(int, v.groups())) < floors[name]:
                blocking.append(f"{name} {version_text}")
    return blocking


def database_date(raw, report):
    """Use the metadata captured directly after this platform scan."""
    require(len(raw) < METADATA_LIMIT, "oversized database metadata")
    updated = evidence_json(raw)["UpdatedAt"]
    image_scan.check_database_time(updated, report["CreatedAt"])
    return updated


def read_database_metadata(db):
    require(db.is_file() and not db.is_symlink(), "missing or unsafe database metadata")
    with db.open("rb") as source:
        return source.read(METADATA_LIMIT)


def checked_file(path, expected, limit=-1):
    """Parse only the bytes whose digest was compared against the receipt chain."""
    require(not path.is_symlink() and path.is_file(), f"missing or unsafe evidence file: {path}")
    with path.open("rb") as source:
        raw = source.read(limit)
    require(limit < 0 or len(raw) < limit, f"oversized evidence file: {path}")
    require(digest(raw) == expected, f"evidence digest mismatch: {path}")
    return raw


def directory_names(folder):
    require(not folder.is_symlink() and folder.is_dir(), f"missing or unsafe review directory: {folder}")
    return {p.name for p in folder.iterdir()}


def check_saved_app(folder, app, pin, item):
    require(set(item) == {"pin", "source_commit", "reports", "evidence"} and item["pin"] == pin,
            f"{app}: wrong pin or summary fields")
    entries = directory_names(folder)
    hashes = item["evidence"]
    require(isinstance(hashes, dict) and set(hashes) == entries, f"{app}: evidence inventory mismatch")
    seen = set()

    def read(name, limit=-1):
        # All names come from this verifier, never from paths in the supplied JSON.
        require(name in entries, f"{app}: missing {name}")
        seen.add(name)
        return checked_file(folder.joinpath(name), hashes[name], limit)

    def attestations(kind):
        stream = kind + ".jsonstream"
        name = stream if stream in entries else kind + ".json"
        envelopes = attestation_stream(read(name))
        require((name == stream) == (len(envelopes) > 1), f"{app}: wrong {kind} envelope count")
        return envelopes

    platforms = resolve_index(pin, lambda sha, name, resource: read(name, METADATA_LIMIT))
    commit = check_claims(app, pin, evidence_json(read("signature.json")),
                          attestations("provenance"), attestations("spdx"))
    require(commit == item["source_commit"], f"{app}: source commit mismatch")
    compilers = None
    if app in scanner_rebuild.RECIPES:
        compilers = scanner_rebuild.verify(app, commit, platforms, lambda name, limit, resource: read(name, limit))
    version = pin.split("@")[0].rsplit(":", 1)[1]
    reports = item["reports"]
    require(set(reports) == set(ARCHES), f"{app}: wrong report platforms")
    for arch, platform in platforms.items():
        child = platform.manifest
        raw = read(arch + "-trivy.json")
        report = evidence_json(raw)
        blockers = check_trivy(report, PREFIX + app + "@" + child, arch, version, platform,
                               compiler=compilers[arch] if compilers is not None else None)
        updated = database_date(read(arch + "-db.json", METADATA_LIMIT), report)
        require(reports[arch] == dict(manifest=child, sha256=digest(raw), db_updated=updated, blockers=blockers),
                f"{app}: inconsistent {arch} scan summary")
        require(not blockers, f"{app}: blocking findings on {arch}")
    require(entries == seen, f"{app}: unexpected evidence files")


def check_receipt(folder: Path, expected: str):
    """Recheck claims and findings offline using a hash obtained from the trusted collector."""
    try:
        require(re.fullmatch(r"[0-9a-f]{64}", expected), "expected a trusted lowercase SHA-256 digest")
        names = directory_names(folder)
        receipt = evidence_json(checked_file(folder / "receipt.json", expected))
        require(set(receipt) == {"schema", "files"} and receipt["schema"] == RECEIPT_SCHEMA
                and set(receipt["files"]) == set(RECEIPT_FILES), "invalid review receipt")
        pins = proposals()
        require(pins and names == set(RECEIPT_FILES) | {"receipt.json"} | set(pins),
                "missing or unexpected review files")
        summary, hashes, versions = [evidence_json(checked_file(folder.joinpath(name), receipt["files"][name]))
                                     for name in RECEIPT_FILES]
        require(versions == {"cosign": COSIGN_VERSION, "trivy": TRIVY_VERSION}, "unexpected review tool versions")
        require(isinstance(hashes, dict) and set(hashes) == set(versions)
                and all(re.fullmatch(r"[0-9a-f]{64}", h) for h in hashes.values()), "invalid tool hashes")
        require(set(summary) == set(pins), "review does not cover the proposed images")
        for app, pin in pins.items():
            check_saved_app(folder.joinpath(app), app, pin, summary[app])
        return expected
    except (OSError, TypeError, KeyError, AttributeError, IndexError, RecursionError) as err:
        raise ValueError(f"incomplete or malformed review evidence: {err}") from err


def main():
    env_file = ROOT / ".env.local"
    errors, _ = check_env.check(os.getenv("ONEMARKET_ENV"), env_file if env_file.exists() else ROOT / ".env.example")
    require(not errors, "DEV or SIM required")
    pins = proposals()
    disk()
    parent = ROOT / "build/remediation"
    parent.mkdir(parents=True, exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="independent.", dir=parent))
    print("Independent review only:", out, flush=True)
    # Keep user configs, registry credentials and ignore files out of the scan.
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        executables = {}
        for name in ("cosign", "trivy"):
            path = shutil.which(name)
            require(path, f"trusted {name} installation required")
            # Reviewers verify installation against upstream release evidence.
            # Hash and invoke the same private bytes, even during host upgrades.
            binary = Path(tmp).joinpath(name)
            shutil.copyfile(path, binary)
            binary.chmod(0o500)
            executables[name] = binary
        hashes = {name: artifact_hashes.sha256(path) for name, path in executables.items()}
        (out / "tool-hashes.json").write_text(json.dumps(hashes, indent=2) + "\n")

        def run(tool, *args):
            return subprocess.run([executables[tool], *args], cwd=tmp,
                                  env=dict(PATH=os.environ["PATH"], HOME=tmp, TMPDIR=tmp),
                                  check=True, timeout=900, stdout=subprocess.PIPE).stdout

        versions = {"cosign": evidence_json(run("cosign", "version", "--json"))["gitVersion"].removeprefix("v"),
                    "trivy": evidence_json(run("trivy", "version", "--format", "json"))["Version"]}
        (out / "tool-versions.json").write_text(json.dumps(versions, indent=2) + "\n")
        require(versions == {"cosign": COSIGN_VERSION, "trivy": TRIVY_VERSION},
                f"review requires Cosign {COSIGN_VERSION} and Trivy {TRIVY_VERSION}")

        summary = {}
        for app, pin in pins.items():
            print(app, flush=True)
            version = pin.split("@")[0].rsplit(":", 1)[1]
            folder = out.joinpath(app)
            folder.mkdir()
            platforms = manifests(app, pin, folder)
            commit = collect_claims(app, pin, folder, run)
            results, scans = {}, {}
            for arch, platform in platforms.items():
                disk()
                child = platform.manifest
                ref = PREFIX + app + "@" + child
                raw = run("trivy", "--cache-dir", tmp, "image", "--image-src", "remote", "--platform", "linux/" + arch,
                          *TRIVY_FLAGS, ref)
                (folder / (arch + "-trivy.json")).write_bytes(raw)
                scans[arch] = evidence_json(raw)
                metadata = read_database_metadata(Path(tmp) / "db/metadata.json")
                db_date = database_date(metadata, scans[arch])
                (folder / (arch + "-db.json")).write_bytes(metadata)
                results[arch] = dict(manifest=child, sha256=digest(raw), db_updated=db_date)
            # Retain both raw reports before inspecting the quarantined layers.
            compilers = None
            if app in scanner_rebuild.RECIPES:
                compilers = collect_rebuild(app, commit, platforms, folder)
            for arch, platform in platforms.items():
                ref = PREFIX + app + "@" + platform.manifest
                blocking = check_trivy(scans.pop(arch), ref, arch, version, platform,
                                       compiler=compilers[arch] if compilers is not None else None)
                results[arch]["blockers"] = blocking
                print(arch, len(blocking), "blockers", flush=True)
            evidence = {p.name: artifact_hashes.sha256(p) for p in sorted(folder.iterdir())}
            summary[app] = dict(pin=pin, source_commit=commit, reports=results, evidence=evidence)
    (out / "review.json").write_text(json.dumps(summary, indent=2) + "\n")
    files = {name: artifact_hashes.sha256(out.joinpath(name)) for name in RECEIPT_FILES}
    receipt = (json.dumps(dict(schema=RECEIPT_SCHEMA, files=files), indent=2) + "\n").encode()
    (out / "receipt.json").write_bytes(receipt)
    print("Receipt SHA-256", digest(receipt), flush=True)
    require(not any(r["blockers"] for item in summary.values() for r in item["reports"].values()),
            "blocking findings in review.json")
    print("Inputs only. Grafana and actionlint rebuilds, full scan and clearance remain outstanding.")


def cli(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--check", type=Path, metavar="DIRECTORY", help="recheck saved review evidence offline")
    parser.add_argument("--sha256", metavar="TRUSTED", help="trusted SHA-256 of receipt.json")
    args = parser.parse_args(argv)
    if (args.check is None) != (args.sha256 is None):
        parser.error("--check and --sha256 are required together")
    if args.check is None:
        main()
    else:
        print("Verified review receipt SHA-256", check_receipt(args.check, args.sha256))
        print("Offline evidence check only. No new signature verification, scan or launch clearance.")


if __name__ == "__main__":
    try:
        cli()
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as err:
        sys.exit(f"independent review refused: {err}")
