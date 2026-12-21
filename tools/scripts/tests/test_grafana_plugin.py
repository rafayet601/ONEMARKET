"""Offline parser and publication controls. The test verifier never authenticates real code."""
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[3]
spec = importlib.util.spec_from_file_location("grafana_prepare", ROOT / "deploy/grafana/prepare.py")
plugin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(plugin)


class Plugin(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="grafana tests ")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        (root / ".env.example").write_text("ONEMARKET_ENV=SIM\n")
        disk = patch.object(plugin.review_images, "disk")
        disk.start()
        self.addCleanup(disk.stop)
        self.source = root / "inputs"
        self.source.mkdir()
        self.parent = root / "build/remediation"
        changed = patch.object(plugin, "ROOT", root)
        changed.start()
        self.addCleanup(changed.stop)
        self.signed = b"-----BEGIN PGP SIGNED MESSAGE-----\nfixture\n-----BEGIN PGP SIGNATURE-----\n-----END PGP SIGNATURE-----"
        self.entry = dict(id="prometheus", type="datasource", backend=True, info=dict(version=plugin.PLUGIN),
                          executable="gpx_grafana-prometheus-datasource")
        self.make_files("amd64")

    def make_files(self, arch):
        self.binary = "gpx_grafana-prometheus-datasource_linux_" + arch
        elf = b"\x7fELF\x02\x01\x01" + bytes(9) + b"\x02\x00" + plugin.MACHINE[arch].to_bytes(2, "little") + bytes(44)
        self.files = {self.binary: elf, "img/icon.svg": b"asset", "module.js": b"fixture", "plugin.json": json.dumps(self.entry).encode()}
        self.manifest = dict(plugin="prometheus", version=plugin.PLUGIN, manifestVersion="2.0.0",
                             keyId=plugin.SIGNER[-16:], time=1, signatureType="grafana", signedByOrg="grafana",
                             files={key: plugin.digest(data) for key, data in self.files.items()})

    def stage(self, arch="amd64", checksum=None, status="active"):
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as archive:
            archive.writestr("prometheus/MANIFEST.txt", self.signed)
            for name, raw in self.files.items():
                archive.writestr("prometheus/" + name, raw)
        (self.source / f"prometheus-{plugin.PLUGIN}-linux-{arch}.zip").write_bytes(data.getvalue())
        packages = {"linux-" + arch: dict(sha256=checksum or plugin.digest(data.getvalue()))}
        catalog = dict(items=[dict(version=plugin.PLUGIN, packages=packages, status=status)])
        (self.source / "versions.json").write_text(json.dumps(catalog))

    def prepare(self, arch="amd64"):
        def stage_reports(folder, platform, out):
            # These archive tests isolate signature and context handling.
            # The end-to-end receipt tests exercise complete scan records.
            (out / "trivy.json").write_bytes(b"{}")
            (out / "trivy-db.json").write_bytes(b"{}")
            return {"report_sha256": plugin.digest(b"{}"), "db_sha256": plugin.digest(b"{}")}

        with patch.object(plugin, "authenticate", return_value=(self.manifest, "test-verifier")), \
                patch.object(plugin, "scan_plugin", side_effect=stage_reports):
            return plugin.prepare(arch, self.source)

    def test_both_architectures_in_separate_review_contexts(self):
        for arch in plugin.MACHINE:
            self.make_files(arch)
            self.stage(arch)
            out = self.prepare(arch)
            ctx = out / "context"
            self.assertEqual({p.name for p in ctx.iterdir()}, {"prometheus", "Dockerfile", ".dockerignore"})
            self.assertEqual((ctx / "prometheus/MANIFEST.txt").read_bytes(), self.signed)
            self.assertEqual((ctx / "prometheus/img").stat().st_mode & 0o777, 0o755)
            self.assertEqual((ctx / "prometheus/MANIFEST.txt").stat().st_mode & 0o777, 0o644)
            self.assertEqual(ctx.joinpath("prometheus", self.binary).stat().st_mode & 0o777, 0o755)
            self.assertFalse(json.loads((out / "evidence.json").read_text())["release_authorized"])
            recipe = (ctx / "Dockerfile").read_text()
            self.assertIn("COPY --from=publisher --exclude=usr/share/grafana/data/plugins-bundled / /", recipe)
            self.assertIn('CMD ["cfg:plugins.allow_loading_unsigned_plugins="]', recipe)
            self.assertNotIn("RUN ", recipe)

    def test_untrusted_platform_archive_is_never_opened(self):
        for opts in (dict(checksum="0"*64), dict(status="revoked")):
            self.stage(**opts)
            with patch.object(plugin, "authenticate") as verify, self.assertRaises(ValueError):
                plugin.prepare("amd64", self.source)
            verify.assert_not_called()
            self.assertFalse(self.parent.exists())

    def test_wrong_architecture_even_with_matching_signed_hash(self):
        self.make_files("arm64")
        raw = self.files.pop(self.binary)
        self.manifest["files"].pop(self.binary)
        target = plugin.BACKEND + "amd64"
        self.files[target] = raw
        self.manifest["files"][target] = plugin.digest(raw)
        self.stage()
        with self.assertRaisesRegex(ValueError, "architecture"):
            self.prepare()
        self.assertFalse(list(self.parent.iterdir()))

    def test_executable_and_signed_filename_must_match_exactly(self):
        for renamed in ("metadata", "binary"):
            self.make_files("amd64")
            if renamed == "metadata":
                entry = dict(self.entry, executable="gpx_grafana_prometheus_datasource")
                self.files["plugin.json"] = json.dumps(entry).encode()
            else:
                self.files[self.binary.replace("-", "_")] = self.files.pop(self.binary)
            self.manifest["files"] = {name: plugin.digest(data) for name, data in self.files.items()}
            self.stage()
            with self.subTest(renamed=renamed), self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(list(self.parent.iterdir()))

    def test_unlisted_modified_missing_and_unsafe_files(self):
        for name, raw in (("other", b"new"), ("module.js", b"replaced"), ("plugin.json", None),
                          ("../outside", b"bad"), ("MODULE.JS", b"alias"), ("x\\file", b"bad")):
            self.make_files("amd64")
            if raw is None:
                del self.files[name]
            else:
                self.files[name] = raw
            self.stage()
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.prepare()
            self.assertFalse(list(self.parent.iterdir()))

    def test_archive_links_and_expansion_limits(self):
        for mode in (stat.S_IFLNK, stat.S_IFIFO, stat.S_IFREG):
            data = io.BytesIO()
            with zipfile.ZipFile(data, "w") as archive:
                item = zipfile.ZipInfo("prometheus/MANIFEST.txt")
                item.external_attr = mode << 16
                archive.writestr(item, b"bad")
            with zipfile.ZipFile(data) as archive, patch.object(plugin, "LIMIT", 2), self.assertRaises(ValueError):
                plugin.inventory(archive)

    def test_wrong_signer_name_id_or_version_is_rejected(self):
        self.stage()
        for key, wrong in (("plugin", "other"), ("version", "0"), ("signatureType", "private"),
                           ("signedByOrg", "other"), ("keyId", "wrong")):
            with patch.dict(self.manifest, {key: wrong}), self.assertRaisesRegex(ValueError, "wrong plugin"):
                self.prepare()
        with self.assertRaisesRegex(ValueError, "duplicate"):
            plugin.document(b'{"version":"one","version":"two"}')

    def test_only_verified_plaintext_from_pinned_key_is_consumed(self):
        def fake_run(cmd, **kwargs):
            self.assertTrue(kwargs["check"])
            self.assertEqual(kwargs["input"], self.signed)
            self.assertEqual(plugin.digest(cmd[cmd.index("--keyring") + 1].read_bytes()), plugin.KEY_HASH)
            cmd[cmd.index("--output") + 1].write_text(json.dumps(self.manifest))
            return subprocess.CompletedProcess(cmd, 0, stdout=proof)

        line = f"[GNUPG:] VALIDSIG {plugin.SIGNER} date 1 0 4 0 19 10 01 {plugin.SIGNER}\n".encode()
        with patch.object(plugin.shutil, "which", return_value=sys.executable), \
                patch.object(plugin.subprocess, "run", side_effect=fake_run):
            for proof in (b"", line + line, line.replace(b"10 01", b"2 01"),
                          line.replace(plugin.SIGNER.encode(), b"other"), line):
                with tempfile.TemporaryDirectory() as folder:
                    if proof == line:
                        self.assertEqual(plugin.authenticate(self.signed, Path(folder))[0], self.manifest)
                    else:
                        with self.assertRaisesRegex(ValueError, "signature"):
                            plugin.authenticate(self.signed, Path(folder))

    def test_missing_verifier_or_bad_signature_never_produces_a_context(self):
        self.stage()
        with patch.object(plugin.shutil, "which", return_value=None), self.assertRaisesRegex(ValueError, "gpgv"):
            plugin.prepare("amd64", self.source)
        with patch.object(plugin.shutil, "which", return_value=sys.executable), \
                patch.object(plugin.subprocess, "run", side_effect=subprocess.CalledProcessError(1, "gpgv")), \
                self.assertRaises(subprocess.CalledProcessError):
            plugin.prepare("amd64", self.source)
        self.assertFalse(list(self.parent.iterdir()))


    def test_plugin_scan_checks_backend_coverage_and_retains_failed_reports(self):
        self.stage()

        def scan(cmd, **opts):
            self.assertTrue(opts["check"])
            self.assertEqual(cmd[3], "rootfs")
            self.assertIn("--ignore-unfixed=false", cmd)
            self.assertIn("--show-suppressed", cmd)
            self.assertEqual(cmd[-1].name, "prometheus")
            self.assertNotIn("TRIVY_IGNORE_UNFIXED", opts["env"])
            now = datetime.now(timezone.utc).isoformat()
            db = cmd[2] / "db"
            db.mkdir(parents=True)
            metadata = db / "metadata.json"
            raw = json.dumps(dict(UpdatedAt=now), indent=2).encode() + b"\n"
            if case == "symlink":
                (db / "alternate").write_bytes(raw)
                metadata.symlink_to("alternate")
            elif case == "oversized":
                metadata.write_bytes(raw.ljust(plugin.review_images.METADATA_LIMIT))
            else:
                metadata.write_bytes(raw)
            modules = [dict(Name="stdlib", Version="1.27.5"),
                       dict(Name="github.com/grafana/grafana-plugin-sdk-go", Version="v0.303.2")]
            result = dict(Class="lang-pkgs", Type="gobinary", Target=self.binary,
                          Packages=modules)
            report = dict(ArtifactType="filesystem", ArtifactName=str(cmd[-1]), SchemaVersion=2,
                          CreatedAt=now, Trivy=dict(Version=plugin.review_images.TRIVY_VERSION), Results=[result])
            if case == "high":
                result["Vulnerabilities"] = [dict(Severity="HIGH", VulnerabilityID="example")]
            if case == "suppressed":
                result["ExperimentalModifiedFindings"] = ["example"]
            if case == "wrong backend":
                result["Target"] = "another"
            if case == "empty":
                result["Packages"] = []
            if case == "old compiler":
                modules[0]["Version"] = "go1.24.13"
            if case == "duplicated module":
                modules.append(dict(modules[1]))
            if case == "wrong target":
                report["ArtifactName"] = "different"
            if case == "later database":
                report["CreatedAt"] = (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(report).encode())

        with patch.object(plugin, "authenticate", return_value=(self.manifest, "fixture")), \
                patch.object(plugin.shutil, "which", return_value=sys.executable), \
                patch.object(plugin.subprocess, "run", side_effect=scan):
            failures = ("high", "suppressed", "wrong backend", "empty", "wrong target",
                        "later database", "symlink", "oversized", "old compiler", "duplicated module")
            for case in failures:
                with self.subTest(case=case), self.assertRaises(ValueError):
                    plugin.prepare("amd64", self.source)
                self.assertFalse(list(self.parent.glob("*/context")))
                self.assertFalse(list(self.parent.glob("*/receipt.json")))
            self.assertEqual(len(list(self.parent.glob("*/trivy.json"))), len(failures))
            case = "clean"
            out = plugin.prepare("amd64", self.source)
            report = json.loads((out / "evidence.json").read_text())
            self.assertEqual(report["report_sha256"], plugin.digest((out / "trivy.json").read_bytes()))
            database = (out / "trivy-db.json").read_bytes()
            self.assertEqual(database, json.dumps(dict(UpdatedAt=report["db_updated"]), indent=2).encode() + b"\n")
            self.assertEqual(report["db_sha256"], plugin.digest(database))
            self.assertTrue((out / "context").is_dir())
            receipt = json.loads((out / "receipt.json").read_bytes())
            self.assertEqual(receipt["files"]["trivy-db.json"], plugin.digest(database))
            self.assertIs(receipt["release_authorized"], False)
