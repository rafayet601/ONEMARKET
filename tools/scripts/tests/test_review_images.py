"""Offline controls for both holds. No registry, Docker or executable scanners."""
import base64
from datetime import datetime, timedelta, timezone
from email.message import Message
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review_images as review
import image_scan
import lint_pins


def sha(raw):
    return "sha256:" + review.digest(raw)


def publisher_spdx(app, pin):
    tag, index = pin.split("@")
    repo, version = tag.rsplit(":", 1)
    image = dict(name=repo, versionInfo=index, SPDXID="SPDXRef-Image")
    package = dict(name=review.package_name(app, version), versionInfo=version + "-r0", SPDXID="SPDXRef-App")
    edges = [dict(spdxElementId="SPDXRef-DOCUMENT", relationshipType="DESCRIBES", relatedSpdxElement="SPDXRef-Image"),
             dict(spdxElementId="SPDXRef-Image", relationshipType="CONTAINS", relatedSpdxElement="SPDXRef-App")]
    return dict(spdxVersion="SPDX-2.3", name=repo, SPDXID="SPDXRef-DOCUMENT",
                packages=[package, image], relationships=edges)


def layer_digests(arch):
    return [sha((arch + "-compressed-" + part).encode()) for part in ("base", "app")]


def image_config(arch):
    ids = [sha((arch + "-plain-" + part).encode()) for part in ("base", "app")]
    return dict(os="linux", architecture=arch, config=dict(User="1001"), rootfs=dict(type="layers", diff_ids=ids))


def child_manifest(arch, raw):
    return dict(config=dict(digest=sha(raw), size=len(raw)), layers=[dict(digest=d) for d in layer_digests(arch)])


def platform(arch, image, child=None):
    return review.Platform(child or sha(b"child"), image, layer_digests(arch),
                           "1001", image_config(arch)["rootfs"]["diff_ids"])


def response(data=b"", status=200, locations=()):
    # Exercise the real urllib redirect machinery with a synthetic transport.
    stream = BytesIO(data)
    stream.status = stream.code = status
    stream.msg = "synthetic"
    headers = Message()
    for location in locations:
        headers["Location"] = location
    stream.headers = headers
    stream.info = lambda: headers
    return stream


def trivy_report(ref, image, arch, package, version):
    config = image_config(arch)
    ids = config["rootfs"]["diff_ids"]
    layers = [dict(Digest=digest, DiffID=diff) for digest, diff in zip(layer_digests(arch), ids)]
    result = dict(Class="os-pkgs", Type="wolfi",
                  Packages=[dict(Name="wolfi-baselayout"), dict(Name=package, Version=version + "-r0")])
    meta = dict(ImageID=image, ImageConfig=config, RepoDigests=[ref], DiffIDs=ids.copy(), Layers=layers)
    return dict(ArtifactType="container_image", ArtifactName=ref, SchemaVersion=2,
                Trivy=dict(Version=review.TRIVY_VERSION), Metadata=meta, Results=[result],
                CreatedAt=datetime.now(timezone.utc).isoformat())


class Review(unittest.TestCase):
    def test_grafana_rebuild_reviews_only_the_pinned_publisher_stage(self):
        ref = review.PREFIX + "grafana:13.4.0@" + image_scan.GRAFANA_BASE
        recipe = f"FROM {ref} AS publisher\nFROM scratch\n"
        self.assertEqual(review.grafana_input(recipe), ref)
        for bad in (recipe.replace(image_scan.GRAFANA_BASE, sha(b"other")), recipe.replace(" AS publisher", ""),
                    recipe.replace("scratch", "publisher"), recipe + "  from other\n"):
            with self.assertRaisesRegex(ValueError, "unrecognized Grafana"):
                review.grafana_input(bad)

    def test_proposals_are_separate_from_executable_tools(self):
        pins = review.proposals()
        self.assertEqual(len(pins), 10)
        self.assertEqual(len(set(pins.values())), 10)
        runtime = dict(lint_pins.all_images(review.ROOT))

        for app in review.TOOLS | {"actionlint"}:
            if runtime[app].split("@")[1] in lint_pins.BLOCKED_TOOLS:
                with self.assertRaisesRegex(SystemExit, "STOP-LINE 2"):
                    lint_pins.tool_image(review.ROOT, app)

    def test_flagged_children_cannot_be_reused(self):
        items = json.loads((review.ROOT / "docs/certification/image-review.json").read_text())["images"]
        for name in set(review.SERVICES) | review.TOOLS | {"actionlint"}:
            denied = image_scan.DENIED if name in review.SERVICES else lint_pins.BLOCKED_TOOLS
            self.assertIn(items[name]["pin"].split("@")[1], denied)
            for record in items[name]["platforms"].values():
                self.assertIn(record["manifest"], denied)

    def test_compose_contracts_and_isolated_storage(self):
        compose = lint_pins.load(review.ROOT, "deploy/docker-compose.yml")
        services = compose["services"]
        for name in review.SERVICES:
            service = services[name]
            self.assertEqual(service["user"], "1001:1001")
            self.assertEqual(service["cap_drop"], ["ALL"])
            self.assertEqual(service["security_opt"], ["no-new-privileges:true"])
            self.assertTrue(all(p.startswith("127.0.0.1:") for p in service["ports"]))
            self.assertIn("wget", str(service["healthcheck"]["test"]))
            if name != "grafana":
                volume = name + "-qw-data"
                self.assertIn(volume, compose["volumes"])
                self.assertNotIn(name + "-data", compose["volumes"])
                self.assertTrue(any(p.startswith(volume + ":/") for p in service["volumes"]))
        self.assertEqual(services["prometheus"]["entrypoint"], ["/usr/bin/prometheus"])
        store = services["object-store"]
        self.assertEqual(store["environment"]["SEAWEED_S3_PORT"], "9000")
        for key in ("ACCESS", "SECRET"):
            self.assertEqual(store["environment"]["SEAWEED_S3_" + key + "_KEY"],
                             "${S3_" + key + "_KEY:-onemarket}")
        self.assertFalse(any(c == "server" or c.startswith("-s3") for c in store["command"]))
        users = ET.parse(review.ROOT / "deploy/clickhouse/remove-default.xml")
        self.assertEqual(users.find("users/default").get("remove"), "remove")
        self.assertIn("./clickhouse/remove-default.xml:/etc/clickhouse-server/users.d/zz-remove-default.xml:ro",
                      services["clickhouse"]["volumes"])

    def test_digest_chain_and_platform_ambiguity(self):
        blobs, entries = {}, []
        for arch in review.ARCHES:
            raw = json.dumps(image_config(arch)).encode()
            blobs[sha(raw)] = raw
            child = json.dumps(child_manifest(arch, raw)).encode()
            blobs[sha(child)] = child
            entries.append(dict(digest=sha(child), size=len(child), platform=dict(os="linux", architecture=arch)))

        def check(children):
            raw = json.dumps(dict(manifests=children)).encode()
            blobs[sha(raw)] = raw
            with tempfile.TemporaryDirectory() as folder:
                return review.resolve_index("test:1@" + sha(raw), lambda digest, name, resource: blobs[digest],
                                            output=Path(folder))

        self.assertEqual(set(check(entries)), set(review.ARCHES))
        for invalid in (entries[:1], entries + entries[:1], [entries[0], dict(entries[1], digest=entries[0]["digest"])]):
            with self.assertRaises(ValueError):
                check(invalid)
        # A correct digest alone cannot resolve two competing config descriptors.
        shadowed = b'{"config":{},' + blobs[entries[0]["digest"]][1:]
        blobs[sha(shadowed)] = shadowed
        with self.assertRaisesRegex(ValueError, "duplicate field"):
            check([dict(entries[0], digest=sha(shadowed), size=len(shadowed)), entries[1]])
        for wrong in (None, True, 0, entries[0]["size"] + 1, review.METADATA_LIMIT):
            with self.subTest(size=wrong), self.assertRaisesRegex(ValueError, "size"):
                check([dict(entries[0], size=wrong), entries[1]])
        blobs[entries[0]["digest"]] = b"other"
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            check(entries)

    def test_registry_fetches_authenticated_config_and_strips_authorization_on_redirect(self):
        configs, manifests, entries = {}, {}, []
        for arch in review.ARCHES:
            config = json.dumps(image_config(arch), indent=2).encode() + b"\n"
            configs[sha(config)] = config
            child = json.dumps(child_manifest(arch, config)).encode()
            manifests[sha(child)] = child
            entries.append(dict(digest=sha(child), size=len(child), platform=dict(os="linux", architecture=arch)))
        index = json.dumps(dict(manifests=entries)).encode()
        manifests[sha(index)] = index
        cdn = "https://pkg-containers.githubusercontent.com/fixture/"
        visited = []

        def send(req):
            visited.append(req.full_url)
            if req.full_url.startswith(cdn):
                self.assertFalse(req.has_header("Authorization"))
                self.assertTrue(req.full_url.endswith("?fixture=1"))
                return response(configs[req.full_url[len(cdn):].split("?")[0]])
            self.assertEqual(req.host, "ghcr.io")
            if req.selector.startswith("/token?"):
                self.assertFalse(req.has_header("Authorization"))
                return response(b'{"token":"synthetic"}')
            self.assertEqual(req.get_header("Authorization"), "Bearer synthetic")
            self.assertTrue(req.selector.startswith("/v2/quenchworks/images/clickhouse/"))
            resource, key = req.selector.split("/")[-2:]
            if resource == "manifests":
                return response(manifests[key])
            self.assertEqual(resource, "blobs")
            return response(status=307, locations=[cdn + key + "?fixture=1"])

        with tempfile.TemporaryDirectory() as folder, patch("urllib.request.getproxies", return_value={}), \
                patch("urllib.request.HTTPSHandler.https_open", side_effect=send):
            result = review.manifests("clickhouse", "test:1@" + sha(index), Path(folder))
            self.assertEqual(len(visited), 8)
            for arch, item in result.items():
                raw = Path(folder).joinpath(arch + "-config.json").read_bytes()
                self.assertEqual(raw, configs[item.image_id])
                self.assertEqual(item.diff_ids, image_config(arch)["rootfs"]["diff_ids"])

    def test_registry_rejects_unsafe_redirects_and_oversized_metadata(self):
        blob = "https://ghcr.io/v2/test/blobs/" + sha(b"config")
        cdn = "https://pkg-containers.githubusercontent.com/fixture"
        with patch("urllib.request.getproxies", return_value={}), \
                patch("urllib.request.HTTPSHandler.https_open") as send, \
                patch("urllib.request.HTTPHandler.http_open", side_effect=AssertionError("unsafe HTTP request")):
            for url, locations in ((blob, [cdn.replace("https:", "http:")]), (blob, ["https://other.invalid/"]),
                                   (blob, [cdn.replace("https://", "https://user@")]), (blob, [cdn, cdn]),
                                   (blob.replace("/blobs/", "/manifests/"), [cdn])):
                send.reset_mock()
                send.return_value = response(status=302, locations=locations)
                with self.subTest(locations=locations), self.assertRaisesRegex(ValueError, "redirect"):
                    review.get(url)
                self.assertEqual(send.call_count, 1)
            send.side_effect = [response(status=307, locations=[cdn]), response(status=307, locations=[cdn])]
            with self.assertRaisesRegex(ValueError, "redirect"):
                review.get(blob)
            send.side_effect = [response(b"x" * review.METADATA_LIMIT)]
            with self.assertRaisesRegex(ValueError, "oversized"):
                review.get(blob)

    def test_even_pinned_config_must_match_descriptor_and_expected_platform(self):
        def check(config, **changes):
            child = child_manifest("amd64", config)
            child["config"].update(changes)
            raw = json.dumps(child).encode()
            index = json.dumps(dict(manifests=[dict(digest=sha(raw), size=len(raw),
                                                    platform=dict(os="linux", architecture="amd64"))])).encode()
            blobs = {"index.json": index, "amd64.json": raw, "amd64-config.json": config}
            review.resolve_index("test:1@" + sha(index), lambda digest, name, resource: blobs[name])

        config = image_config("amd64")
        raw = json.dumps(config).encode()
        for invalid in (None, True, 0, len(raw)+1, review.METADATA_LIMIT):
            with self.subTest(size=invalid), self.assertRaisesRegex(ValueError, "size"):
                check(raw, size=invalid)
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            check(raw, digest=sha(b"other"))
        with self.assertRaisesRegex(ValueError, "duplicate field"):
            check(b'{"architecture":"arm64",' + raw[1:])
        for obj, key, value, reason in (
                (config, "os", "other", "platform"), (config, "architecture", "arm64", "platform"),
                (config["config"], "User", "0", "runtime user"),
                (config["rootfs"], "type", "other", "rootfs"),
                (config["rootfs"], "diff_ids", [sha(b"layer")], "rootfs"),
                (config["rootfs"], "diff_ids", ["malformed", sha(b"layer")], "rootfs")):
            with self.subTest(key=key), patch.dict(obj, {key: value}), self.assertRaisesRegex(ValueError, reason):
                check(json.dumps(config).encode())

    def test_wrong_signature_source_or_spdx(self):
        app = "grype"
        pin = review.proposals()[app]
        repo = review.PREFIX + app
        index = pin.split("@")[1]
        commit = "a" * 40
        signature = [dict(critical={"identity": {"docker-reference": repo},
                                    "image": {"docker-manifest-digest": index}},
                          optional={"1.3.6.1.4.1.57264.1.3": commit,
                                    "Subject": review.identity(app), "Issuer": review.ISSUER})]
        source = dict(uri="git+" + review.REPO + "@refs/heads/main", digest=dict(gitCommit=commit))
        workflow = dict(repository=review.REPO, ref="refs/heads/main", path=".github/workflows/build-grype.yml")
        build = dict(runDetails=dict(builder=dict(id=review.identity(app))),
                     buildDefinition=dict(resolvedDependencies=[source], externalParameters=dict(workflow=workflow),
                                          buildType="https://actions.github.io/buildtypes/workflow/v1"))
        doc = publisher_spdx(app, pin)
        package, image = doc["packages"]
        subject = dict(name=repo, digest=dict(sha256=index.split(":")[1]))

        def envelope(kind, predicate):
            data = dict(_type="https://in-toto.io/Statement/v1", subject=[subject],
                        predicateType=kind, predicate=predicate)
            return dict(payloadType="application/vnd.in-toto+json",
                        payload=base64.b64encode(json.dumps(data).encode()).decode())

        def check():
            return review.check_claims(app, pin, signature, envelope(review.SLSA, build), envelope(review.SPDX, doc))

        self.assertEqual(check(), commit)
        # Cosign verify prints one array, but verify-attestation prints each
        # matching DSSE payload with a trailing newline, without an outer array.
        def output(kind, claim):
            return (json.dumps(envelope(kind, claim), indent=2) + "\n").encode()

        provenance, spdx = output(review.SLSA, build), output(review.SPDX, doc)
        verified = {review.SLSA: provenance * 2, review.SPDX: spdx * 2}

        def run(tool, command, *args):
            self.assertEqual(tool, "cosign")
            self.assertEqual(args[-1], repo + "@" + index)
            if command == "verify":
                self.assertIn("--new-bundle-format=false", args)
                return json.dumps(signature).encode()
            self.assertEqual(command, "verify-attestation")
            return verified[args[args.index("--type") + 1]]

        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.assertEqual(review.collect_claims(app, pin, folder, run), commit)
            self.assertEqual((folder / "spdx.jsonstream").read_bytes(), spdx * 2)
            with patch.dict(source, digest=dict(gitCommit="b" * 40)):
                conflict = provenance + output(review.SLSA, build)
            detached = output(review.SPDX, dict(doc, relationships=doc["relationships"][:1]))
            duplicate = envelope(review.SPDX, doc)
            body = base64.b64decode(duplicate["payload"])
            duplicate["payload"] = base64.b64encode(b'{"predicate":{},' + body[1:]).decode()
            for kind, raw in ((review.SLSA, conflict), (review.SPDX, spdx + output(review.SPDX, dict(doc, packages=[]))),
                              (review.SPDX, spdx + detached), (review.SPDX, json.dumps(duplicate).encode()),
                              (review.SPDX, b'{"payload":"other",' + spdx[1:]),
                              (review.SPDX, b"\n"), (review.SPDX, spdx + b"truncated"),
                              (review.SPDX, spdx + b"[]")):
                with patch.dict(verified, {kind: raw}), self.assertRaises(ValueError):
                    review.collect_claims(app, pin, folder, run)
        with patch.dict(doc, packages=[image, package, dict(package, versionInfo="1.0.1-r0")]):
            with self.assertRaisesRegex(ValueError, "ambiguous SPDX"):
                check()
        for obj, key in ((source, "uri"), (package, "versionInfo"), (subject, "name"),
                         (signature[0]["optional"], "Issuer"), (signature[0]["optional"], "Subject"),
                         (workflow, "ref"), (workflow, "path"), (workflow, "repository"),
                         (signature[0]["critical"]["image"], "docker-manifest-digest")):
            with patch.dict(obj, {key: "wrong"}), self.assertRaises(ValueError):
                check()

    def test_attested_package_must_belong_to_the_pinned_image(self):
        app = "grype"
        pin = review.proposals()[app]
        tag, index = pin.split("@")
        repo, version = tag.rsplit(":", 1)
        doc = publisher_spdx(app, pin)
        package, image = doc["packages"]
        describes, contains = doc["relationships"]
        other = dict(name="other", SPDXID="SPDXRef-Other", versionInfo="1.0")
        doc["packages"].append(other)

        def check():
            review.check_spdx(doc, app, repo, index, version)

        check()
        for obj, key, value in (
                (doc, "name", "another/repository"),
                (image, "name", "another/repository"),
                (image, "versionInfo", sha(b"another index")),
                (package, "versionInfo", version + "-rc1"),
                (doc, "relationships", []),
                (doc, "documentDescribes", [other["SPDXID"]]),
                (doc, "relationships", [describes, contains, dict(describes, relatedSpdxElement=other["SPDXID"])]),
                (describes, "spdxElementId", other["SPDXID"]),
                (describes, "relatedSpdxElement", other["SPDXID"]),
                (contains, "spdxElementId", other["SPDXID"]),
                (contains, "relatedSpdxElement", other["SPDXID"]),
                (contains, "relationshipType", "DEPENDS_ON"),
                (other, "SPDXID", package["SPDXID"]),
                (doc, "files", [{"SPDXID": image["SPDXID"]}])):
            with self.subTest(key=key, value=value), patch.dict(obj, {key: value}), self.assertRaises(ValueError):
                check()

    def test_independent_scanner_rejects_gaps_and_known_bad_modules(self):
        ref = review.PREFIX + "clickhouse@" + sha(b"child")
        image = sha(b"id")
        report = trivy_report(ref, image, "arm64", "quench-clickhouse", "3.2.1")
        meta, result = report["Metadata"], report["Results"][0]
        config = meta["ImageConfig"]

        def check():
            return review.check_trivy(report, ref, "arm64", "3.2.1", platform("arm64", image))

        self.assertFalse(check())
        for obj, key, value in ((meta, "RepoDigests", []), (meta, "ImageID", sha(b"other")),
                                (report, "ArtifactName", "other"), (report, "SchemaVersion", 1),
                                (report["Trivy"], "Version", "0.1.0"), (report["Trivy"], "Server", {"Version": "1"}),
                                (config["config"], "User", "0:0"),
                                (report, "CreatedAt", (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()),
                                (config, "architecture", "amd64"), (result, "Packages", []),
                                (result, "ExperimentalModifiedFindings", [{}])):
            with patch.dict(obj, {key: value}), self.assertRaises(ValueError):
                check()
        for level in ("HIGH", "CRITICAL"):
            with patch.dict(result, Vulnerabilities=[dict(VulnerabilityID="example", Severity=level)]):
                self.assertEqual(check(), ["example"])
        for name, version in (("github.com/andybalholm/brotli", "v1.2.6"),
                              ("github.com/openfga/openfga", "v1.18.3"),
                              ("github.com/blakesmith/ar", "v0.0.0")):
            with patch.dict(result, Packages=[dict(Name=name, Version=version)]):
                self.assertTrue(check())

    def gitleaks_scan(self):
        ref, image = review.PREFIX + "gitleaks@" + sha(b"child"), sha(b"image")
        report = trivy_report(ref, image, "amd64", "quench-gitleaks", "8.30.1")
        modules = [dict(Name=name, Version=version) for name, version in
                   [("github.com/andybalholm/brotli", "v1.2.7"), ("github.com/klauspost/compress", "v1.20.2"),
                    ("golang.org/x/text", "v0.39.0"), ("stdlib", "1.27.5")]]
        binary = dict(Class="lang-pkgs", Type="gobinary", Target="/usr/bin/gitleaks", Packages=modules)
        report["Results"].append(binary)

        def check():
            return review.check_trivy(report, ref, "amd64", "8.30.1", platform("amd64", image))

        return report, binary, check

    def assert_blocked(self, findings):
        self.assertIsInstance(findings, list)
        self.assertTrue(findings)

    def test_coverage_must_match_the_actual_installed_binary(self):
        report, binary, check = self.gitleaks_scan()
        modules = binary["Packages"]
        with patch.dict(report, Results=report["Results"][:1]):
            self.assertTrue(check())
        self.assertFalse(check())
        for obj, key, value in ((binary, "Target", "usr/bin/unrelated"), (binary, "Packages", modules[1:]),
                                (binary, "Type", "gomod"), (report["Results"][0], "Type", "other"),
                                (report["Results"][0]["Packages"][1], "Version", "8.30.0-r1")):
            with patch.dict(obj, {key: value}):
                self.assertTrue(check())

    def test_go_standard_library_requires_a_complete_patched_version(self):
        _, binary, check = self.gitleaks_scan()
        dependencies = binary["Packages"][:-1]
        for version in ("1.26.12", "go1.26.13", "v1.27.5", "go1.27.5", "1.27.10", "go1.28.0"):
            with self.subTest(version=version):
                binary["Packages"] = dependencies + [dict(Name="stdlib", Version=version)]
                self.assertEqual(check(), [])
        binary["Packages"] = dependencies
        self.assert_blocked(check())
        binary["Packages"] = dependencies + [dict(Name="stdlib")]
        self.assert_blocked(check())
        for version in ("go1.24.13", "1.25.99", "go1.26.11", "v1.27.4", "", None, 1275, "go1.27",
                        "go1.27.5rc1", "1.27.5-r0", "vgo1.27.5", "1.27.5\n", "go1.27.5 extra",
                        "1.027.5", "go1.27.05"):
            with self.subTest(version=version):
                binary["Packages"] = dependencies + [dict(Name="stdlib", Version=version)]
                self.assert_blocked(check())

    def test_binary_coverage_cannot_pool_targets_or_repeat_required_modules(self):
        report, binary, check = self.gitleaks_scan()
        os_result = report["Results"][0]
        modules = binary["Packages"]
        # Each half looks incomplete on its own. Unioning the halves would
        # incorrectly claim that all dependency and compiler checks passed.
        for first, second in ((modules, modules), (modules[:-1], modules[-1:]), (modules, [])):
            with self.subTest(first=len(first), second=len(second)), patch.dict(report, Results=[
                    os_result, dict(binary, Packages=first),
                    dict(binary, Target="usr/bin/gitleaks", Packages=second)]):
                self.assert_blocked(check())
        # Even a second acceptable version leaves the linked module ambiguous.
        for extra in (modules[0].copy(), dict(modules[0], Version="v1.2.8"),
                      modules[-1].copy(), dict(modules[-1], Version="1.27.6")):
            with self.subTest(extra=extra), patch.dict(binary, Packages=modules + [extra]):
                self.assert_blocked(check())
        self.assertEqual(check(), [])

    def test_grafana_server_scan_does_not_cover_the_prometheus_backend(self):
        ref, image = review.PREFIX + "grafana@" + sha(b"child"), sha(b"image")
        report = trivy_report(ref, image, "amd64", "quench-grafana", "13.4.0")
        go = dict(Name="stdlib", Version="1.27.5")
        report["Results"].append(dict(Class="lang-pkgs", Type="gobinary",
                                      Target="usr/share/grafana/bin/grafana",
                                      Packages=[go, dict(Name="github.com/openfga/openfga", Version="v1.23.0")]))
        def check():
            return review.check_trivy(report, ref, "amd64", "13.4.0", platform("amd64", image))

        self.assertIn("missing Prometheus plugin", check()[0])
        path = "usr/share/grafana/data/plugins-bundled/prometheus/gpx_grafana-prometheus-datasource_linux_"
        plugin = dict(Class="lang-pkgs", Type="gobinary", Target=path + "arm64", Packages=[go])
        report["Results"].append(plugin)
        self.assertTrue(check())
        plugin["Target"] = path + "amd64"
        self.assertFalse(check())
        # A current server compiler cannot make a missing, stale or
        # ambiguous Prometheus backend inventory acceptable, or vice versa.
        old = dict(go, Version="go1.24.13")
        server = report["Results"][1]
        with patch.dict(server, Packages=[old, server["Packages"][1]]):
            self.assert_blocked(check())
        for packages in ([], [old], [dict(go, Version="1.27")], [go, dict(go, Version="1.27.6")]):
            with self.subTest(packages=packages), patch.dict(plugin, Packages=packages):
                self.assert_blocked(check())
        with patch.dict(report, Results=report["Results"] + [dict(plugin)]):
            self.assert_blocked(check())
        self.assertEqual(check(), [])
        plugin["Target"] = path.replace("-", "_") + "amd64"
        self.assertIn("missing Prometheus plugin", check()[0])

    def test_missing_local_replacement_is_not_a_clean_archive_library(self):
        for app in ("grype", "syft"):
            ref, image = review.PREFIX + app + "@" + sha(b"child"), sha(b"image")
            report = trivy_report(ref, image, "arm64", "quench-" + app, "1.2.3")
            modules = [dict(Name="stdlib", Version="1.27.5")]
            report["Results"].append(dict(Class="lang-pkgs", Type="gobinary",
                                          Target="usr/bin/" + app, Packages=modules))

            def check(compiler="1.27.5"):
                return review.check_trivy(report, ref, "arm64", "1.2.3", platform("arm64", image),
                                          compiler=compiler)

            self.assert_blocked(check())
            modules.append(dict(Name="/home/build/ar-patched"))
            self.assertEqual(check(), [])
            self.assert_blocked(check(compiler=None))
            with patch.dict(report["Results"][1], Packages=modules + [modules[1].copy()]):
                self.assert_blocked(check())
            for version in ("1.27.5", "go1.27.5", "v1.27.5"):
                with self.subTest(app=app, version=version), patch.dict(modules[0], Version=version):
                    self.assertEqual(check(), [])
                    self.assert_blocked(check(compiler="1.27.6"))
            with patch.dict(modules[0], Version="1.27.6"):
                self.assert_blocked(check(compiler="1.27.5"))
                self.assertEqual(check(compiler="1.27.6"), [])
            modules.append(dict(Name="github.com/blakesmith/ar", Version="v0.0.0"))
            self.assert_blocked(check())

    def test_low_disk_precedes_registry_or_scanner(self):
        with patch.object(review, "disk", side_effect=ValueError("low disk")), \
                patch.object(review, "get") as get, patch.object(review.subprocess, "run") as run:
            with self.assertRaisesRegex(ValueError, "low disk"):
                review.main()
            get.assert_not_called()
            run.assert_not_called()

    def test_independent_review_retains_both_platforms_on_a_blocker(self):
        commands = []
        metadata = {}
        children = {arch: platform(arch, sha(("id-" + arch).encode()), sha(arch.encode()))
                    for arch in review.ARCHES}

        def fake_run(cmd, **options):
            self.assertEqual(cmd[0].parent, Path(options["cwd"]))
            if cmd[1] == "version":
                self.assertEqual(cmd[2:], ["--json"] if cmd[0].name == "cosign" else ["--format", "json"])
                version = {"cosign": dict(gitVersion="v" + review.COSIGN_VERSION),
                           "trivy": dict(Version=review.TRIVY_VERSION)}[cmd[0].name]
                return review.subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(version).encode())
            commands.append(cmd)
            self.assertTrue(options["check"])
            self.assertNotIn("TRIVY_IGNORE_UNFIXED", options["env"])
            self.assertEqual(cmd[1], "--cache-dir")
            self.assertIn("--show-suppressed", cmd)
            self.assertIn("--disable-telemetry", cmd)
            self.assertEqual(cmd[cmd.index("--detection-priority") + 1], "comprehensive")
            self.assertIn("--ignore-unfixed=false", cmd)
            self.assertEqual(cmd[cmd.index("--image-src") + 1], "remote")
            arch = cmd[cmd.index("--platform") + 1].split("/")[1]
            self.assertEqual(cmd[-1], review.PREFIX + "clickhouse@" + children[arch].manifest)
            db = Path(cmd[2]) / "db"
            db.mkdir(exist_ok=True)
            now = datetime.now(timezone.utc).isoformat()
            metadata[arch] = json.dumps({"UpdatedAt": now, "Version": 2}, indent=2).encode() + b"\n"
            (db / "metadata.json").write_bytes(metadata[arch])
            report = trivy_report(cmd[-1], children[arch].image_id, arch, "quench-clickhouse", pin.split(":")[1].split("@")[0])
            if arch == "amd64":
                report["Results"][0]["Vulnerabilities"] = [dict(Severity="HIGH", VulnerabilityID="example")]
            return review.subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(report).encode())

        pin = review.proposals()["clickhouse"]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env.example").write_text("ONEMARKET_ENV=SIM\n")
            with patch.object(review, "ROOT", root), patch.object(review, "disk"), \
                    patch.object(review, "proposals", return_value={"clickhouse": pin}), \
                    patch.object(review.shutil, "which", return_value=sys.executable), \
                    patch.object(review, "manifests", return_value=children), \
                    patch.object(review, "collect_claims", return_value="a" * 40), \
                    patch.object(review.subprocess, "run", side_effect=fake_run):
                with self.assertRaisesRegex(ValueError, "blocking findings"):
                    review.main()
            self.assertEqual(len(commands), 2)
            out, = (root / "build/remediation").iterdir()
            reports = json.loads((out / "review.json").read_text())["clickhouse"]["reports"]
            self.assertEqual(reports["amd64"]["blockers"], ["example"])
            self.assertEqual(reports["arm64"]["blockers"], [])
            self.assertFalse((out / "manifest.json").exists())
            for arch in children:
                raw = (out / "clickhouse" / (arch + "-trivy.json")).read_bytes()
                self.assertEqual(reports[arch]["sha256"], review.digest(raw))
                saved = (out / "clickhouse" / (arch + "-db.json")).read_bytes()
                self.assertEqual(saved, metadata[arch])
                self.assertEqual(json.loads(saved)["UpdatedAt"], reports[arch]["db_updated"])


class SavedReceipt(unittest.TestCase):
    """Generate a synthetic evidence directory independently of the collector."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / "review"
        self.app = self.folder / "clickhouse"
        self.app.mkdir(parents=True)
        self.receipt = self.folder / "receipt.json"
        for target, name in ((review, "build_opener"), (review.subprocess, "run")):
            guard = patch.object(target, name, side_effect=AssertionError("offline verification only"))
            guard.start()
            self.addCleanup(guard.stop)

        repo = review.PREFIX + "clickhouse"
        version, commit = "3.2.1", "a" * 40
        entries, reports = [], {}
        for arch in ("amd64", "arm64"):
            blob = self.app / (arch + "-config.json")
            image = "sha256:" + self.write(blob, image_config(arch))
            path = self.app / (arch + ".json")
            child = "sha256:" + self.write(path, child_manifest(arch, blob.read_bytes()))
            entries.append(dict(digest=child, size=path.stat().st_size, platform=dict(os="linux", architecture=arch)))
            report = trivy_report(repo + "@" + child, image, arch, "quench-clickhouse", version)
            self.write(self.app / (arch + "-trivy.json"), report)
            self.write(self.app / (arch + "-db.json"), dict(UpdatedAt=report["CreatedAt"]))
            reports[arch] = dict(manifest=child, db_updated=report["CreatedAt"], blockers=[])
        index = self.write(self.app / "index.json", dict(manifests=entries))
        pin = repo + ":" + version + "@sha256:" + index
        self.pins = {"clickhouse": pin}
        self.summary = dict(pin=pin, source_commit=commit, reports=reports)
        self.scan = self.app / "amd64-trivy.json"
        workflow = dict(repository=review.REPO, ref="refs/heads/main", path=".github/workflows/build-clickhouse.yml")
        builder = review.identity("clickhouse")
        sig = dict(critical={"identity": {"docker-reference": repo},
                             "image": {"docker-manifest-digest": "sha256:" + index}},
                   optional={"Issuer": review.ISSUER, "Subject": builder, "1.3.6.1.4.1.57264.1.3": commit})
        self.write(self.app / "signature.json", [sig])
        source = dict(uri="git+" + review.REPO + "@refs/heads/main", digest=dict(gitCommit=commit))
        build = dict(runDetails=dict(builder=dict(id=builder)),
                     buildDefinition=dict(buildType="https://actions.github.io/buildtypes/workflow/v1",
                                          externalParameters=dict(workflow=workflow), resolvedDependencies=[source]))

        def envelope(kind, predicate):
            statement = dict(_type="https://in-toto.io/Statement/v1", subject=[dict(name=repo, digest=dict(sha256=index))],
                             predicateType=kind, predicate=predicate)
            return dict(payloadType="application/vnd.in-toto+json",
                        payload=base64.b64encode(json.dumps(statement).encode()).decode())

        self.write(self.app / "provenance.json", envelope(review.SLSA, build))
        self.stream = self.app / "spdx.jsonstream"
        spdx = envelope(review.SPDX, publisher_spdx("clickhouse", pin))
        self.stream.write_text((json.dumps(spdx, indent=2) + "\n") * 2)
        self.write(self.folder / "tool-hashes.json", {k: sha256(k.encode()).hexdigest() for k in ("cosign", "trivy")})
        self.write(self.folder / "tool-versions.json", dict(cosign=review.COSIGN_VERSION, trivy=review.TRIVY_VERSION))
        self.trusted = self.seal()

    @staticmethod
    def write(path, document):
        raw = (json.dumps(document, indent=2) + "\n").encode()
        path.write_bytes(raw)
        return sha256(raw).hexdigest()

    def seal(self):
        # Rehash every layer after a semantic mutation. A rejection based on
        # stale checksums alone would leave contradictory evidence unchecked.
        evidence = {p.name: sha256(p.read_bytes()).hexdigest() for p in self.app.iterdir()}
        for arch, report in self.summary["reports"].items():
            report["sha256"] = evidence[arch + "-trivy.json"]
        self.write(self.folder / "review.json", {"clickhouse": dict(self.summary, evidence=evidence)})
        files = {name: sha256(self.folder.joinpath(name).read_bytes()).hexdigest()
                 for name in ("review.json", "tool-hashes.json", "tool-versions.json")}
        return self.write(self.receipt, dict(schema="onemarket.review.v1", files=files))

    def check(self, expected):
        with patch.object(review, "proposals", return_value=self.pins):
            return review.check_receipt(self.folder, expected)

    def test_clean_saved_screen_reads_both_architectures_without_writing(self):
        def tree():
            return {p: p.read_bytes() for p in self.folder.rglob("*") if p.is_file()}

        before = tree()
        self.assertEqual(self.check(self.trusted), self.trusted)
        self.assertEqual(tree(), before)
        self.assertFalse((self.folder / "manifest.json").exists())

    def test_offline_cli_requires_both_arguments_and_never_collects(self):
        with patch.object(review, "main", side_effect=AssertionError("unexpected collection")), \
                patch.object(review, "proposals", return_value=self.pins):
            for args in (["--check", str(self.folder)], ["--sha256", self.trusted]):
                with patch.object(sys, "stderr", StringIO()), self.assertRaises(SystemExit) as err:
                    review.cli(args)
                self.assertEqual(err.exception.code, 2)
            with patch.object(sys, "stdout", StringIO()) as output:
                review.cli(["--check", str(self.folder), "--sha256", self.trusted])
            self.assertIn(self.trusted, output.getvalue())

    def test_external_digest_and_current_pin_are_required(self):
        for expected in ("", "sha256:" + self.trusted, "0"*64, self.trusted.upper()):
            with self.subTest(digest=expected), self.assertRaises(ValueError):
                self.check(expected)
        with patch.dict(self.pins, clickhouse=self.summary["pin"].split("@")[0] + "@" + sha(b"drift")):
            with self.assertRaises(ValueError):
                self.check(self.trusted)
        self.receipt.write_bytes(self.receipt.read_bytes() + b" ")
        with self.assertRaises(ValueError):
            self.check(self.trusted)

    def test_unsealed_edits_at_each_level(self):
        for path in (self.folder / "review.json", self.folder / "tool-hashes.json", self.folder / "tool-versions.json",
                     self.scan, self.app / "index.json", self.app / "signature.json", self.stream):
            original = path.read_bytes()
            path.write_bytes(original + b" ")
            with self.subTest(path=path.name), self.assertRaises(ValueError):
                self.check(self.trusted)
            path.write_bytes(original)

    def test_fresh_hashes_cannot_override_platform_and_source_claims(self):
        scan = json.loads(self.scan.read_bytes())
        meta = scan["Metadata"]
        reports = self.summary["reports"]
        for obj, key, value in ((meta["ImageConfig"], "architecture", "arm64"),
                                (meta, "ImageID", sha(b"other")),
                                (reports["amd64"], "manifest", reports["arm64"]["manifest"]),
                                (self.summary, "source_commit", "b"*40)):
            with self.subTest(field=key), patch.dict(obj, {key: value}):
                self.write(self.scan, scan)
                with self.assertRaises(ValueError):
                    self.check(self.seal())
        self.stream.write_bytes(self.stream.read_bytes() + b'{"payload": "broken"}\n')
        with self.assertRaises(ValueError):
            self.check(self.seal())

    def test_rehashed_database_must_agree_with_report_and_summary(self):
        now = datetime.now(timezone.utc)
        for arch in ("amd64", "arm64"):
            path = self.app / (arch + "-db.json")
            original = path.read_bytes()
            other = (now - timedelta(minutes=20)).isoformat()
            for raw in (None, b"{}", b'{"UpdatedAt":"a","UpdatedAt":"b"}',
                        json.dumps(dict(UpdatedAt=other)).encode()):
                with self.subTest(arch=arch, raw=raw):
                    if raw is None:
                        path.unlink()
                    else:
                        path.write_bytes(raw)
                    with self.assertRaises(ValueError):
                        self.check(self.seal())
            path.write_bytes(original)
            self.check(self.seal())

    def test_database_update_time_is_bounded_by_the_actual_scan(self):
        report = json.loads(self.scan.read_bytes())
        now = datetime.now(timezone.utc)
        report["CreatedAt"] = (now - timedelta(hours=2)).isoformat()
        self.write(self.scan, report)
        for date, reason in ((now, "postdates"), (now - timedelta(days=6), "stale")):
            with self.subTest(reason=reason):
                self.write(self.app / "amd64-db.json", dict(UpdatedAt=date.isoformat()))
                self.summary["reports"]["amd64"]["db_updated"] = date.isoformat()
                with self.assertRaisesRegex(ValueError, reason):
                    self.check(self.seal())
        valid = (now - timedelta(hours=3)).isoformat()
        self.write(self.app / "amd64-db.json", dict(UpdatedAt=valid))
        self.summary["reports"]["amd64"]["db_updated"] = valid
        self.check(self.seal())

    def test_stale_scans_and_database_dates(self):
        now = datetime.now(timezone.utc)
        scan = json.loads(self.scan.read_bytes())
        for obj, key, age in ((scan, "CreatedAt", 2), (self.summary["reports"]["arm64"], "db_updated", 6)):
            with self.subTest(field=key), patch.dict(obj, {key: (now - timedelta(days=age)).isoformat()}):
                self.write(self.scan, scan)
                with self.assertRaises(ValueError):
                    self.check(self.seal())

    def test_rehashed_scan_layers_must_match_each_platform_in_order(self):
        for arch in ("amd64", "arm64"):
            path = self.app / (arch + "-trivy.json")
            scan = json.loads(path.read_bytes())
            meta = scan["Metadata"]
            layers = meta["Layers"]
            rootfs = meta["ImageConfig"]["rootfs"]
            for obj, key, value in ((meta, "Layers", []), (meta, "Layers", layers[:1]),
                                    (meta, "Layers", layers[::-1]), (layers[0], "Digest", sha(b"other")),
                                    (layers[1], "DiffID", sha(b"other")), (meta, "DiffIDs", []),
                                    (rootfs, "diff_ids", meta["DiffIDs"][::-1])):
                with self.subTest(arch=arch, field=key), patch.dict(obj, {key: value}):
                    self.write(path, scan)
                    trusted = self.seal()
                    with self.assertRaisesRegex(ValueError, "scan layers"):
                        self.check(trusted)
            self.write(path, scan)

    def test_resealed_bundle_still_requires_exact_registry_configuration(self):
        for arch in review.ARCHES:
            path = self.app / (arch + "-config.json")
            original = path.read_bytes()
            path.unlink()
            with self.subTest(arch=arch, change="missing"), self.assertRaisesRegex(ValueError, "missing .*config"):
                self.check(self.seal())
            path.write_bytes(original + b" ")
            with self.subTest(arch=arch, change="modified"), self.assertRaisesRegex(ValueError, "registry digest"):
                self.check(self.seal())
            path.write_bytes(original)

    def test_consistent_trivy_claims_cannot_replace_registry_config(self):
        for arch in review.ARCHES:
            path = self.app / (arch + "-trivy.json")
            scan = json.loads(path.read_bytes())
            original = path.read_bytes()
            meta = scan["Metadata"]
            # Both spellings are permitted, but the scanner must agree with the blob.
            with patch.dict(meta["ImageConfig"]["config"], User="1001:1001"):
                self.write(path, scan)
                with self.subTest(arch=arch, field="User"), self.assertRaisesRegex(ValueError, "scan user"):
                    self.check(self.seal())
            changed = sha(b"another layer")
            meta["DiffIDs"][0] = meta["Layers"][0]["DiffID"] = changed
            meta["ImageConfig"]["rootfs"]["diff_ids"][0] = changed
            self.write(path, scan)
            with self.subTest(arch=arch, field="DiffID"), self.assertRaisesRegex(ValueError, "scan layers"):
                self.check(self.seal())
            path.write_bytes(original)

    def test_wolfi_revision_cannot_hide_a_prerelease(self):
        path = self.app / "arm64-trivy.json"
        scan = json.loads(path.read_bytes())
        package = scan["Results"][0]["Packages"][1]
        for release in ("3.2.1", "3.2.1-r12"):
            package["Version"] = release
            self.write(path, scan)
            trusted = self.seal()
            self.assertEqual(self.check(trusted), trusted)
        for wrong in ("3.2.1-rc1", "3.2.1-r0-rc2", "3.2.1-r", "3.2.1-r2-r1"):
            package["Version"] = wrong
            self.write(path, scan)
            trusted = self.seal()
            with self.subTest(version=wrong), self.assertRaises(ValueError):
                self.check(trusted)

    def test_blockers_must_match_and_must_be_empty(self):
        scan = json.loads(self.scan.read_bytes())
        summary = self.summary["reports"]["amd64"]
        with patch.dict(summary, blockers=["example"]), self.assertRaises(ValueError):
            self.check(self.seal())
        scan["Results"][0]["Vulnerabilities"] = [dict(Severity="CRITICAL", VulnerabilityID="example")]
        self.write(self.scan, scan)
        for blockers in ([], ["other"], ["example"]):
            with self.subTest(blockers=blockers), patch.dict(summary, blockers=blockers), self.assertRaises(ValueError):
                self.check(self.seal())

    def test_rehashed_missing_or_extra_evidence_and_aliases(self):
        other = self.folder.parent / "copy"
        other.write_bytes(self.scan.read_bytes())
        self.scan.unlink()
        self.scan.symlink_to(other)
        with self.assertRaises(ValueError):
            self.check(self.trusted)
        self.scan.unlink()
        self.scan.write_bytes(other.read_bytes())
        extra = self.app / "spdx.json"
        extra.write_text(json.dumps(review.attestation_stream(self.stream.read_bytes())[0]))
        with self.assertRaises(ValueError):
            self.check(self.seal())
        extra.unlink()
        (self.app / "arm64.json").unlink()
        with self.assertRaises(ValueError):
            self.check(self.seal())

    def test_receipt_cannot_double_as_launch_evidence(self):
        self.write(self.folder / "manifest.json", {})
        with self.assertRaises(ValueError):
            self.check(self.trusted)

    def test_rehashed_duplicate_fields_and_wrong_tool_metadata(self):
        raw = self.receipt.read_bytes()
        duplicate = b'{"schema":"wrong",' + raw[1:]
        self.receipt.write_bytes(duplicate)
        with self.assertRaises(ValueError):
            self.check(sha256(duplicate).hexdigest())
        for name, value in (("versions", "0.0.1"), ("hashes", "short")):
            path = self.folder / ("tool-" + name + ".json")
            original = path.read_bytes()
            self.write(path, dict(json.loads(original), trivy=value))
            with self.subTest(metadata=name), self.assertRaises(ValueError):
                self.check(self.seal())
            path.write_bytes(original)
