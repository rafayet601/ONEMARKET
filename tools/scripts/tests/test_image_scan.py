"""Validate the scanner contract without Docker, network, or an image pull."""
import base64
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import image_scan as gate


def image_source(ref, arch):
    """Construct the manifest/config bytes and uncompressed layer IDs Grype reports."""
    tagged, index = ref.split("@")
    repo = tagged.rsplit(":", 1)[0]
    if repo.startswith("docker.io/"):
        repo = "index." + repo
    layers = ["sha256:" + gate.digest(layer) for layer in (b"base", b"app")]
    config = json.dumps(dict(architecture=arch, os="linux", rootfs=dict(diff_ids=layers))).encode()
    image_id = "sha256:" + gate.digest(config)
    manifest = json.dumps(dict(config=dict(digest=image_id, size=len(config)),
                               layers=[dict(digest="sha256:" + char*64) for char in "ab"])).encode()
    return dict(type="image", target=dict(
        userInput=ref, architecture=arch, os="linux", repoDigests=[repo + "@" + index],
        imageID=image_id, config=base64.b64encode(config).decode(),
        manifestDigest="sha256:" + gate.digest(manifest), manifest=base64.b64encode(manifest).decode(),
        layers=[dict(digest=layer) for layer in layers]))


def image_index():
    entries = []
    for arch in ("amd64", "arm64"):
        meta = image_source("registry.example/test:1@placeholder", arch)["target"]
        entries.append(dict(platform=dict(os="linux", architecture=arch),
                            mediaType="application/vnd.oci.image.manifest.v1+json",
                            digest=meta["manifestDigest"], size=len(base64.b64decode(meta["manifest"]))))
    return dict(schemaVersion=2, mediaType="application/vnd.oci.image.index.v1+json", manifests=entries)


def index_fixture(index):
    raw = json.dumps(index, indent=2).encode()
    ref = "registry.example/test:1@sha256:" + gate.digest(raw)
    return ref, {ref: base64.b64encode(raw).decode()}


class ImageGate(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.tool_record = self.folder / "tool-incident.md"
        self.tool_record.write_text("# STOP-LINE 2 · CLOSED\n")
        tool_record = patch.object(gate, "TOOL_INCIDENT", self.tool_record)
        tool_record.start()
        self.addCleanup(tool_record.stop)
        self.now = datetime.now(timezone.utc)
        ref = "registry.example/test:1@sha256:" + "1"*64
        source = image_source(ref, "amd64")
        self.platform = (ref, "amd64", source["target"]["manifestDigest"])
        self.expected = {"test-amd64": self.platform}
        self.report = dict(matches=[], source=source,
            descriptor=dict(name="grype", version="0.122.1", timestamp=self.now.isoformat(),
                            db=dict(status=dict(valid=True, built=self.now.isoformat()))))

    def test_disk_failure_precedes_any_docker_or_native_action(self):
        with patch.object(gate.shutil, "disk_usage") as usage, patch.object(gate.subprocess, "run") as run:
            usage.return_value.free = gate.FLOOR - 1
            for candidates in (False, True):
                with self.assertRaisesRegex(ValueError, "scan paused"):
                    gate.scan(candidates, False)
            run.assert_not_called()

    def test_candidate_scope_and_platform(self):
        targets = gate.targets(True)
        self.assertEqual(set(targets), {"kafka-amd64", "kafka-arm64", "postgres-amd64", "postgres-arm64"})
        self.assertNotIn("sbom", targets)
        self.assertIn("sbom", gate.targets(False))
        self.assertEqual(gate.validate(self.report, self.platform), 0)
        for key in ("userInput", "manifestDigest", "architecture", "os"):
            with patch.dict(self.report["source"]["target"], {key: "wrong"}):
                with self.assertRaisesRegex(ValueError, "wrong image"):
                    gate.validate(self.report, self.platform)

    def test_full_scan_rejects_repackaged_flagged_or_missing_child(self):
        ref, arch, _ = self.platform
        for child in ("", "wrong", ref.split("@")[1], *gate.DENIED):
            with patch.dict(self.report["source"]["target"], manifestDigest=child):
                with self.assertRaisesRegex(ValueError, "child manifest"):
                    gate.validate(self.report, (ref, arch, None))

    def test_candidate_scan_invokes_only_scanner_and_keeps_prior_evidence(self):
        scanned = []

        def mock_run(command, **kwargs):
            if command[:2] != ["docker", "run"]:
                return
            self.assertIn(gate.lint_pins.tool_image(gate.ROOT, "grype"), command)
            self.assertIn("--cap-drop=ALL", command)
            self.assertIn("--security-opt=no-new-privileges", command)
            self.assertNotEqual(command[command.index("--user") + 1].split(":")[0], "0")
            index = command.index("--platform")
            ref = command[index - 1].removeprefix("registry:")
            arch = command[index + 1].removeprefix("linux/")
            self.assertEqual((ref, arch), self.platform[:2])
            scanned.append((ref, arch))
            kwargs["stdout"].write(json.dumps(self.report).encode())

        # Isolate all output under the temporary root.
        expected = "registry.example/scanner:1@sha256:" + "5"*64
        prior = self.folder / "build/vuln/kafka.json"
        prior.parent.mkdir(parents=True)
        prior.write_bytes(b"retain")
        with patch.object(gate, "ROOT", self.folder), patch.object(gate, "disk"), \
                patch.object(gate.lint_pins, "tool_image", return_value=expected), \
                patch.object(gate, "targets", return_value=self.expected), \
                patch.dict(gate.os.environ, {"ONEMARKET_GRYPE_ARCHIVE": ""}), \
                patch.object(gate.subprocess, "run", side_effect=mock_run):
            gate.scan(True, False)
        self.assertEqual(scanned, [self.platform[:2]])
        self.assertEqual(prior.read_bytes(), b"retain")
        gate.verify(next(prior.parent.glob("candidates.*")), self.expected)

    def test_incomplete_candidate_sets_and_ambiguous_manifests_are_refused(self):
        good = gate.lint_pins.load(gate.ROOT, "deploy/scan-candidates.yaml")["candidates"]
        kafka = good["kafka"]
        for changes in ({"amd64": None}, {"arm64": "invalid"}, {"arm64": kafka["amd64"]},
                        {"amd64": kafka["image"].split("@")[1]}):
            bad = dict(good, kafka=dict(kafka, **changes))
            with self.subTest(changes=changes), patch.object(gate.lint_pins, "load", return_value={"candidates": bad}):
                with self.assertRaisesRegex(ValueError, "manifest digests"):
                    gate.targets(True)
        with patch.object(gate.lint_pins, "load", return_value={"candidates": {"kafka": kafka}}):
            with self.assertRaisesRegex(ValueError, "Kafka and PostgreSQL"):
                gate.targets(True)

    def test_stale_or_invalid_evidence(self):
        descriptor = self.report["descriptor"]
        with patch.dict(descriptor["db"]["status"], valid=False):
            with self.assertRaises(ValueError):
                gate.validate(self.report, self.platform)
        for key, container in (("timestamp", descriptor), ("built", descriptor["db"]["status"])):
            for delta in (-7, 1):
                with patch.dict(container, {key: (self.now + timedelta(days=delta)).isoformat()}):
                    with self.assertRaisesRegex(ValueError, "stale or future"):
                        gate.validate(self.report, self.platform)

    def test_database_clock_skew_uses_instants_at_full_precision(self):
        # Both timestamps are fresh even for the inconsistent pair.
        scan = (self.now - timedelta(hours=1)).replace(microsecond=0)
        db = (scan + timedelta(minutes=5)).astimezone(timezone(timedelta(hours=6)))
        descriptor = self.report["descriptor"]
        descriptor["timestamp"] = scan.strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
        for fraction in ("123456788", "123456789", "123456790"):
            with self.subTest(fraction=fraction):
                descriptor["db"]["status"]["built"] = db.strftime("%Y-%m-%dT%H:%M:%S.") + fraction + "+06:00"
                if fraction == "123456790":
                    with self.assertRaisesRegex(ValueError, "postdates"):
                        gate.validate(self.report, self.platform)
                else:
                    self.assertEqual(gate.validate(self.report, self.platform), 0)

    def test_rejects_ambiguous_scan_timestamps(self):
        clock = self.now.strftime("%Y-%m-%dT%H:%M:%S")
        for value in (None, clock, clock + "+00:60", clock + ".1234567890Z", clock + "ZZ"):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "scan timestamp"):
                gate.fresh(value, 1)

    def test_partial_modified_and_blocking_reports(self):
        reports = self.folder / "reports"
        reports.mkdir()
        path = reports / "test-amd64.json"
        for severity in ("Critical", "High", "Medium"):
            self.report["matches"] = [dict(vulnerability=dict(severity=severity))]
            raw = json.dumps(self.report).encode()
            path.write_bytes(raw)
            (self.folder / "manifest.json").write_text(json.dumps(
                dict(reports={"test-amd64": gate.digest(raw)}, pins=gate.pins(self.expected))))
            if severity != "Medium":
                with self.assertRaisesRegex(ValueError, "High or Critical"):
                    gate.verify(self.folder, self.expected)
        gate.verify(self.folder, self.expected)
        path.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "changed"):
            gate.verify(self.folder, self.expected)
        path.unlink()
        with self.assertRaisesRegex(ValueError, "missing"):
            gate.verify(self.folder, self.expected)

    def save(self, expected, **manifest):
        """Write self.report as consistent evidence for every expected target."""
        reports = self.folder / "reports"
        reports.mkdir(exist_ok=True)
        raw = json.dumps(self.report).encode()
        for name in expected:
            (reports / (name + ".json")).write_bytes(raw)
        content = dict(reports={name: gate.digest(raw) for name in expected}, pins=gate.pins(expected))
        content.update(manifest)
        (self.folder / "manifest.json").write_text(json.dumps(content))

    def test_forged_report_with_suppressed_matches(self):
        hidden = dict(vulnerability=dict(severity="Critical"), appliedIgnoreRules=[dict(vulnerability="x")])
        for value in ([hidden], [{}], {"a": 1}, "x", 1, False, {}, ""):
            with self.subTest(value=value):
                self.report["ignoredMatches"] = value
                self.save(self.expected)
                with self.assertRaisesRegex(ValueError, "suppressed"):
                    gate.verify(self.folder, self.expected)
        for value in (None, []):
            self.report["ignoredMatches"] = value
            self.save(self.expected)
            gate.verify(self.folder, self.expected)

    def test_forged_report_for_another_digest(self):
        meta = self.report["source"]["target"]
        other = "registry.example/test@sha256:" + "3"*64
        index = self.platform[0].split("@")[1]
        # The request names the current pin, but the content came from another image.
        for value in ([other], [other] + meta["repoDigests"], [], None, index, [""], [index],
                      ["registry.example/other@" + index], ["mirror.example/test@" + index]):
            with self.subTest(value=value), patch.dict(meta, repoDigests=value):
                self.save(self.expected)
                with self.assertRaisesRegex(ValueError, "another image digest"):
                    gate.verify(self.folder, self.expected)
        with patch.dict(meta):
            del meta["repoDigests"]
            self.save(self.expected)
            with self.assertRaises(KeyError):
                gate.verify(self.folder, self.expected)

    def test_full_scan_verifies_embedded_manifest_config_platform_and_layers(self):
        ref, arch, _ = self.platform
        expected = {"test-amd64": (ref, arch, None)}
        meta = self.report["source"]["target"]
        arm = image_source(ref, "arm64")["target"]
        # Even when the outer report hash is up to date, every embedded link must agree.
        for changes, reason in (
                (dict(manifest=arm["manifest"]), "manifest digest"),
                (dict(imageID=arm["imageID"]), "image config"),
                (dict(config=arm["config"]), "image config"),
                (dict(config=arm["config"], imageID=arm["imageID"]), "image config"),
                (dict(arm, architecture="amd64"), "embedded image platform"),
                (dict(layers=meta["layers"][::-1]), "scan layers"),
                (dict(layers=meta["layers"][:1]), "scan layers")):
            with self.subTest(fields=list(changes)), patch.dict(meta, changes):
                self.save(expected)
                with self.assertRaisesRegex(ValueError, reason):
                    gate.verify(self.folder, expected)
        self.save(expected)
        gate.verify(self.folder, expected)

    def test_duplicate_results_cannot_hide_a_critical_match(self):
        self.save(self.expected)
        path = self.folder / "reports/test-amd64.json"
        raw = b'{"matches":[{"vulnerability":{"severity":"Critical"}}],' + path.read_bytes()[1:]
        path.write_bytes(raw)
        (self.folder / "manifest.json").write_text(json.dumps(
            dict(reports={"test-amd64": gate.digest(raw)}, pins=gate.pins(self.expected))))
        with self.assertRaisesRegex(ValueError, "duplicate field"):
            gate.verify(self.folder, self.expected)

    def changed_pin(self):
        ref = "registry.example/test:1@sha256:" + "4"*64
        return {"test-amd64": (ref, "amd64", self.platform[2])}

    def test_reports_do_not_survive_a_changed_pin(self):
        self.save(self.expected)
        gate.verify(self.folder, self.expected)
        with self.assertRaisesRegex(ValueError, "other image pins"):
            gate.verify(self.folder, self.changed_pin())
        # Relabelling the request or the pin list is not enough.
        changed = self.changed_pin()
        self.save(self.expected, pins=gate.pins(changed))
        with self.assertRaisesRegex(ValueError, "wrong image"):
            gate.verify(self.folder, changed)
        self.report["source"]["target"]["userInput"] = changed["test-amd64"][0]
        self.save(self.expected, pins=gate.pins(changed))
        with self.assertRaisesRegex(ValueError, "another image digest"):
            gate.verify(self.folder, changed)

    def test_evidence_without_a_pin_list_is_refused(self):
        for value in (None, {}, gate.pins(dict(self.expected, extra=self.platform))):
            with self.subTest(value=value):
                self.save(self.expected, pins=value)
                with self.assertRaisesRegex(ValueError, "other image pins"):
                    gate.verify(self.folder, self.expected)

    def test_indexes_must_be_authentic_complete_and_unambiguous(self):
        index = image_index()
        amd, arm = index["manifests"]
        ref, indexes = index_fixture(index)
        for invalid in ({}, None, dict(indexes, extra=""), {ref: base64.b64encode(b"{}").decode()}):
            with self.assertRaisesRegex(ValueError, "image indexes|index digest"):
                gate.resolve_indexes({"test": (ref, "amd64", None)}, invalid)
        for entries in ([amd], [amd, arm, arm], [amd, dict(arm, digest=amd["digest"])],
                        [amd, dict(arm, digest=next(iter(gate.DENIED)))],
                        [amd, dict(arm, platform=dict(os="windows", architecture="arm64"))],
                        [amd, dict(arm, mediaType=index["mediaType"])]):
            ref, indexes = index_fixture(dict(index, manifests=entries))
            with self.subTest(entries=entries), self.assertRaises(ValueError):
                gate.resolve_indexes({"test": (ref, "amd64", None)}, indexes)

    def test_full_scan_captures_index_and_rechecks_membership_offline(self):
        index = image_index()
        index["manifests"].append(dict(platform=dict(os="unknown", architecture="unknown")))
        ref, indexes = index_fixture(index)
        raw = base64.b64decode(indexes[ref])
        expected = {"sbom": None, "test-amd64": (ref, "amd64", None), "test-arm64": (ref, "arm64", None)}
        calls = []

        def mock_run(cmd, **kwargs):
            if cmd[:2] == ["docker", "buildx"]:
                self.assertEqual(cmd, ["docker", "buildx", "imagetools", "inspect", "--raw", ref])
                self.assertTrue(kwargs["check"])
                calls.append(ref)
                return gate.subprocess.CompletedProcess(cmd, 0, stdout=raw)
            if cmd[:2] == ["docker", "run"]:
                self.assertEqual(calls, [ref])
                source = dict(type="file", target="onemarket")
                if "--platform" in cmd:
                    source = image_source(ref, cmd[cmd.index("--platform") + 1].split("/")[1])
                kwargs["stdout"].write(json.dumps(dict(self.report, source=source)).encode())

        sbom = self.folder / "sample.cdx.json"
        sbom.write_bytes(b"fixture")
        incident = self.folder / "incident.md"
        incident.write_text("# STOP-LINE 1 · OPEN\n")
        with patch.object(gate, "ROOT", self.folder), patch.object(gate, "disk"), \
                patch.object(gate, "INCIDENT", incident), \
                patch.object(gate, "SBOM", sbom), patch.object(gate, "check_sbom", return_value="bom"), \
                patch.object(gate.lint_pins, "tool_image", return_value=ref), \
                patch.object(gate, "targets", return_value=expected), \
                patch.dict(gate.os.environ, {"ONEMARKET_GRYPE_ARCHIVE": ""}), \
                patch.object(gate.subprocess, "run", side_effect=mock_run):
            with self.assertRaisesRegex(ValueError, "STOP-LINE 1 is open"):
                gate.scan(False, True)
        folder, = (self.folder / "build/vuln").glob("full.*")
        path = folder / "manifest.json"
        manifest = json.loads(path.read_bytes())
        self.assertEqual(manifest["indexes"], indexes)
        with patch.object(gate, "check_sbom", return_value="bom"), patch.object(gate.subprocess, "run") as run:
            gate.verify(folder, expected)
            path.write_text(json.dumps(dict(manifest, indexes={ref: base64.b64encode(raw + b" ").decode()})))
            with self.assertRaisesRegex(ValueError, "registry index digest"):
                gate.verify(folder, expected)
            # Internally valid Grype metadata and updated outer report hashes,
            # but the embedded image is absent from this pinned index.
            report = folder / "reports/test-arm64.json"
            altered = json.loads(report.read_bytes())
            meta = altered["source"]["target"]
            child = base64.b64decode(meta["manifest"]) + b" "
            meta.update(manifest=base64.b64encode(child).decode(), manifestDigest="sha256:" + gate.digest(child))
            gate.validate(altered, expected["test-arm64"])
            report.write_bytes(json.dumps(altered).encode())
            manifest["reports"]["test-arm64"] = gate.digest(report.read_bytes())
            path.write_text(json.dumps(manifest))
            with self.assertRaisesRegex(ValueError, "linux/arm64 child does not match pinned index"):
                gate.verify(folder, expected)
            run.assert_not_called()

    def test_clearance_needs_the_owners_record_and_current_pins(self):
        """The whole gate, on a temporary incident file, Compose file and evidence folder."""
        root = self.folder / "root"
        (root / "deploy").mkdir(parents=True)
        compose, tools = root / "deploy/docker-compose.yml", root / "deploy/tool-images.yaml"
        ref, indexes = index_fixture(image_index())
        compose.write_text(json.dumps(dict(services=dict(test=dict(image=ref)))))
        tools.write_text(json.dumps(dict(tools={})))
        incident = root / "incident.md"
        with patch.object(gate, "ROOT", root), patch.object(gate, "INCIDENT", incident), \
                patch.object(gate, "check_sbom", return_value="bom"), \
                patch.dict(gate.os.environ, ONEMARKET_SCAN_REPORTS=str(self.folder)):
            expected = gate.targets(False, arm=True)
            reports = self.folder / "reports"
            reports.mkdir()
            hashes = {}
            for name, target in expected.items():
                source = dict(type="file", target="onemarket")
                if target:
                    source = image_source(target[0], target[1])
                raw = json.dumps(dict(self.report, source=source)).encode()
                (reports / (name + ".json")).write_bytes(raw)
                hashes[name] = gate.digest(raw)
            manifest = self.folder / "manifest.json"
            manifest.write_text(json.dumps(dict(reports=hashes, pins=gate.pins(expected), sbom_sha256="bom",
                                                indexes=indexes)))
            # Evidence review must work before owner sign-off, without starting Docker.
            incident.write_text("# STOP-LINE 1 · OPEN")
            with patch.object(gate.subprocess, "run") as run:
                self.assertEqual(gate.review_full(self.folder), gate.digest(manifest.read_bytes()))
                run.assert_not_called()
            with self.assertRaisesRegex(ValueError, "STOP-LINE 1 is open"):
                gate.clearance()
            good = "Cleared-Scan-Manifest: sha256:" + gate.digest(manifest.read_bytes())
            closed = "# STOP-LINE 1 · CLOSED\n\nText.\n\n"
            incident.write_text(closed + good + "\n")
            self.assertEqual(gate.clearance(), expected)
            for name, text, reason in (
                ("open", "# STOP-LINE 1 · OPEN\n\n" + good + "\n", "STOP-LINE 1 is open"),
                ("missing", closed, "exactly one valid"),
                ("duplicate", closed + good + "\n" + good + "\n", "exactly one valid"),
                ("second, damaged", closed + good + "\n- " + good.lower() + "\n", "exactly one valid"),
                ("short hash", closed + good[:-1] + "\n", "exactly one valid"),
                ("upper case hash", closed + good[:30] + good[30:].upper() + "\n", "exactly one valid"),
                ("no algorithm", closed + good.replace("sha256:", "") + "\n", "exactly one valid"),
                ("trailing text", closed + good + " approved\n", "exactly one valid"),
                ("list item", closed + "- " + good + "\n", "exactly one valid"),
                ("carriage return", closed + good + "\r\n", "exactly one valid"),
                ("different", closed + good[:30] + "0"*64 + "\n", "different scan manifest"),
            ):
                with self.subTest(name=name):
                    incident.write_bytes(text.encode())
                    with self.assertRaisesRegex(ValueError, reason):
                        gate.clearance()
            incident.write_text(closed + good + "\n")
            # Evidence changed after the owner recorded it, even without changing its meaning.
            saved = manifest.read_bytes()
            manifest.write_bytes(saved + b"\n")
            with self.assertRaisesRegex(ValueError, "different scan manifest"):
                gate.clearance()
            manifest.write_bytes(saved)
            self.assertEqual(gate.clearance(), expected)
            compose.write_text(compose.read_text().replace(ref, self.platform[0]))
            with self.assertRaisesRegex(ValueError, "other image pins"):
                gate.clearance()

    def test_open_incident_and_denied_digest_are_separate_checks(self):
        incident = self.folder / "incident.md"
        with patch.object(gate, "INCIDENT", incident):
            incident.write_text("# STOP-LINE 1 · OPEN")
            with self.assertRaisesRegex(ValueError, "STOP-LINE"):
                gate.incident_closed(self.expected)
            incident.write_text("# STOP-LINE 1 · CLOSED\n\nCleared-Scan-Manifest: sha256:" + "a"*64 + "\n")
            self.assertEqual(gate.incident_closed(self.expected), "a"*64)
            for pin in gate.DENIED:
                with self.assertRaisesRegex(ValueError, "flagged image"):
                    gate.incident_closed({"service": ("registry.example/test:1@" + pin, "amd64", None)})

    def test_retagging_the_unsigned_grafana_base_cannot_authorize_it(self):
        target = ("example.org/new:1@" + gate.GRAFANA_BASE, "arm64", None)
        with self.assertRaisesRegex(ValueError, "unsigned plugins"):
            gate.safe_pins({"renamed": target})

    def test_tool_incident_is_an_independent_hold(self):
        incident = self.folder / "incident.md"
        incident.write_text("# STOP-LINE 1 · CLOSED\nCleared-Scan-Manifest: sha256:" + "a"*64 + "\n")
        with patch.object(gate, "INCIDENT", incident):
            self.tool_record.write_text("# STOP-LINE 2 · OPEN\n")
            with self.assertRaisesRegex(ValueError, "STOP-LINE 2"):
                gate.incident_closed(self.expected)
            self.tool_record.unlink()
            with self.assertRaises(FileNotFoundError):
                gate.incident_closed(self.expected)

    def test_denied_scanner_cannot_execute_even_under_a_new_tag(self):
        root = self.folder
        (root / "deploy").mkdir()
        tools = root / "deploy/tool-images.yaml"
        for pin in gate.lint_pins.BLOCKED_TOOLS:
            ref = "registry.example/tool:2@" + pin
            tools.write_text(json.dumps({"tools": {"grype": {"image": ref}}}))
            with self.subTest(pin=pin), self.assertRaisesRegex(SystemExit, "STOP-LINE 2"):
                gate.lint_pins.tool_image(root, "grype")
        tools.write_text(json.dumps({"tools": {"grype": {"image": self.platform[0]}}}))
        self.assertEqual(gate.lint_pins.tool_image(root, "grype"), self.platform[0])

    def test_unverified_native_archive_is_refused(self):
        archive = self.folder / "archive"
        archive.write_bytes(b"wrong archive")
        with patch.object(gate, "disk"), patch.object(gate.subprocess, "run") as run, \
                patch.dict(gate.os.environ, {"CI": "", "ONEMARKET_GRYPE_ARCHIVE": str(archive)}):
            for candidates in (True, False):
                with self.assertRaisesRegex(ValueError, "STOP-LINE 2: native Grype"):
                    gate.scan(candidates, True)
            run.assert_not_called()
        self.assertFalse((self.folder / "grype").exists())

    def test_full_ci_targets_include_actual_project_and_tool_pins(self):
        expected = gate.targets(False)
        components = []
        for _, ref in gate.lint_pins.all_images(gate.ROOT):
            tagged, pin = ref.split("@")
            name, version = tagged.rsplit(":", 1)
            components.append(dict(type="container", name=name, version=version + "@" + pin))
        bom = self.folder / "test.cdx.json"
        archive = self.folder / "onemarket.tar.gz"
        archive.write_bytes(b"packaged build")
        pin = dict(name=gate.artifact_hashes.PROPERTY, value=gate.digest(archive.read_bytes()))
        libraries = [dict(type="library", purl=p) for p in gate.artifact_hashes.required_packages(gate.ROOT)]
        metadata = dict(properties=[pin], component=dict(name="onemarket"),
                        tools=dict(components=[dict(name="syft", version="1.57.2")]))
        document = dict(bomFormat="CycloneDX", components=components + libraries, metadata=metadata)
        bom.write_text(json.dumps(document))
        reports = self.folder / "reports"
        reports.mkdir()
        hashes = {}
        for name, target in expected.items():
            if target is None:
                source = dict(type="file", target="onemarket")
            else:
                source = image_source(target[0], target[1])
            raw = json.dumps(dict(self.report, source=source)).encode()
            self.assertEqual(gate.validate(json.loads(raw), target), 0)
            (reports / (name + ".json")).write_bytes(raw)
            hashes[name] = gate.digest(raw)
        (self.folder / "manifest.json").write_text(json.dumps(
            dict(reports=hashes, pins=gate.pins(expected), sbom_sha256=gate.digest(bom.read_bytes()))))
        with patch.object(gate, "SBOM", bom), patch.object(gate, "ARCHIVE", archive):
            self.assertEqual(gate.check_sbom(expected), gate.digest(bom.read_bytes()))
            # Even correct current pins and SBOM cannot replace registry index evidence.
            with self.assertRaisesRegex(ValueError, "missing or extra image indexes"):
                gate.verify(self.folder, expected)
            for library in libraries:
                partial = dict(document, components=components + [c for c in libraries if c != library])
                with self.assertRaisesRegex(ValueError, "incomplete SBOM inventory"):
                    gate.check_sbom(expected, json.dumps(partial).encode())
            archive.write_bytes(b"different build")
            with self.assertRaisesRegex(ValueError, "another archive"):
                gate.verify(self.folder, expected)
            archive.write_bytes(b"packaged build")
            for props in ([], [pin, pin]):
                broken = dict(document, metadata=dict(properties=props))
                with self.assertRaisesRegex(ValueError, "exactly one archive"):
                    gate.check_sbom(expected, json.dumps(broken).encode())
            with self.assertRaisesRegex(ValueError, "missing"):
                gate.verify(self.folder, gate.targets(False, True))
            bom.write_bytes(bom.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "SBOM changed"):
                gate.verify(self.folder, expected)
            bom.write_text(json.dumps(dict(bomFormat="CycloneDX", components=components[1:])))
            with self.assertRaisesRegex(ValueError, "SBOM does not match"):
                gate.verify(self.folder, expected)
