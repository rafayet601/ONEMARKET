"""Return a synthetic Grafana review bundle to an independent offline reader."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch
import zipfile

if __package__:
    from . import test_grafana_plugin as fixtures
else:
    import test_grafana_plugin as fixtures

plugin = fixtures.plugin


def digest(raw):
    return sha256(raw).hexdigest()


class ReturnedPlugin(unittest.TestCase):
    def setUp(self):
        # Reuse the fixture builder without inheriting its collector tests.
        self.fx = fixtures.Plugin()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.tool = self.fx.source.parent / "synthetic scanner"
        self.tool.write_bytes(b"inert scanner fixture")
        self.verify = self.mock(plugin, "authenticate")
        self.mock(plugin, "urlopen", side_effect=AssertionError("unexpected network"))
        self.mock(plugin.subprocess, "run", side_effect=AssertionError("unexpected tool execution"))
        self.now = datetime.now(timezone.utc)
        self.collect("amd64")

    def mock(self, obj, name, **kwargs):
        replacement = patch.object(obj, name, **kwargs)
        self.addCleanup(replacement.stop)
        return replacement.start()

    def scan(self, cmd, **options):
        # Exercise the real collector and scan policy. Provide only the two
        # outputs that would otherwise require an independently trusted tool.
        self.assertEqual(cmd[3], "rootfs")
        self.target = str(cmd[-1])
        db = cmd[2] / "db"
        db.mkdir(parents=True)
        (db / "metadata.json").write_text(json.dumps({"UpdatedAt": self.now.isoformat()}))
        modules = [dict(Name="stdlib", Version="1.27.5"),
                   dict(Name="github.com/grafana/grafana-plugin-sdk-go", Version="v0.303.2")]
        result = dict(Class="lang-pkgs", Type="gobinary", Target=self.fx.binary,
                      Packages=modules)
        report = dict(ArtifactType="filesystem", ArtifactName=self.target, SchemaVersion=2,
                      CreatedAt=self.now.isoformat(), Trivy=dict(Version=plugin.review_images.TRIVY_VERSION),
                      Results=[result])
        return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(report).encode())

    def collect(self, arch):
        self.arch = arch
        self.archive = f"prometheus-13.4.0-linux-{arch}.zip"
        self.fx.make_files(arch)
        self.fx.stage(arch)
        self.verify.return_value = (deepcopy(self.fx.manifest), digest(b"collector gpgv"))
        with patch.object(plugin.shutil, "which", return_value=str(self.tool)), \
                patch.object(plugin.subprocess, "run", side_effect=self.scan) as scan, redirect_stdout(StringIO()):
            out = plugin.prepare(arch, self.fx.source)
        scan.assert_called_once()
        self.verify.reset_mock()
        self.verify.return_value = (deepcopy(self.fx.manifest), digest(b"reviewer gpgv"))
        self.folder = out.rename(self.fx.source.parent / ("returned " + arch))
        self.original = {p.name: p.read_bytes() for p in self.folder.iterdir() if p.is_file()}
        self.trusted = digest(self.original["receipt.json"])

    def read(self, name):
        return json.loads(self.original[name])

    def seal(self, *, receipt=None, signature=None, evidence=None, catalog=None, archive=None, report=None, db=None):
        # Deliberately refresh every dependent checksum. A stale outer hash
        # must not be the only reason a contradictory bundle is refused.
        files = self.original.copy()
        root = json.loads(files.pop("receipt.json"))

        def put(name, data):
            if data is not None:
                files[name] = data if isinstance(data, bytes) else json.dumps(data).encode()
            return digest(files[name])

        signed = self.read("signature.json")
        signed.update(catalog_sha256=put("versions.json", catalog), archive_sha256=put(self.archive, archive))
        signed.update(signature or {})
        put("signature.json", signed)
        summary = self.read("evidence.json")
        summary.update(signed, report_sha256=put("trivy.json", report), db_sha256=put("trivy-db.json", db))
        summary.update(evidence or {})
        put("evidence.json", summary)
        root["files"] = {name: digest(raw) for name, raw in files.items()}
        root.update(receipt or {})
        files["receipt.json"] = json.dumps(root).encode()
        for name, raw in files.items():
            self.folder.joinpath(name).write_bytes(raw)
        return digest(files["receipt.json"])

    def check(self, expected):
        with patch.object(plugin, "scan_plugin", side_effect=AssertionError("unexpected rescan")):
            return plugin.check_receipt(self.folder, self.arch, expected)

    def test_both_platforms_are_portable_reauthenticated_and_read_only(self):
        for arch in ("amd64", "arm64"):
            if arch != self.arch:
                self.collect(arch)
            names = {"versions.json", self.archive, "signature.json", "trivy.json", "trivy-db.json", "evidence.json"}
            files = {key: digest(self.original[key]) for key in names}
            base = next(line.split()[1] for line in (plugin.HERE / "Dockerfile").read_text().splitlines()
                        if line.startswith("FROM "))
            self.assertEqual(self.read("receipt.json"),
                             dict(schema="onemarket.grafana-plugin.review.v1", arch=arch, base=base,
                                  scan_target=self.target, release_authorized=False, files=files))
            self.assertEqual(self.read("evidence.json")["gpgv_sha256"], digest(b"collector gpgv"))
            self.assertEqual(self.read("evidence.json")["trivy_sha256"], digest(self.tool.read_bytes()))
            self.assertEqual(self.original[self.archive], self.fx.source.joinpath(self.archive).read_bytes())
            self.assertFalse(Path(self.target).exists())

            def tree():
                return {p: (p.stat().st_mode, p.read_bytes() if p.is_file() else None)
                        for p in self.folder.rglob("*")}

            before = tree()
            self.assertEqual(self.check(self.trusted), self.trusted)
            self.verify.assert_called_once()
            self.assertEqual(self.verify.call_args.args[0], self.fx.signed)
            self.assertEqual(tree(), before)
            expected = self.seal()
            self.assertEqual(self.check(expected), expected)
        self.verify.side_effect = ValueError("invalid signature")
        with self.assertRaisesRegex(ValueError, "invalid signature"):
            self.check(expected)

    def test_cli_requires_platform_and_paired_options_without_collection(self):
        path = str(self.folder)
        valid = [self.arch, "--check", path, "--sha256", self.trusted]
        with patch.object(plugin, "prepare", side_effect=AssertionError("unexpected collection")):
            for args in (valid[1:], valid[:3], [self.arch, "--sha256", self.trusted], valid + ["--source", path]):
                with self.subTest(args=args), redirect_stderr(StringIO()), self.assertRaises(SystemExit) as refused:
                    plugin.cli(args)
                self.assertEqual(refused.exception.code, 2)
            with redirect_stdout(StringIO()) as output:
                plugin.cli(valid)
            self.assertIn(self.trusted, output.getvalue())

    def test_external_digest_architecture_and_every_raw_file_are_bound(self):
        for expected in ("", "0" * 64, self.trusted.upper(), "sha256:" + self.trusted):
            with self.subTest(expected=expected), self.assertRaises(ValueError):
                self.check(expected)
        for arch in ("arm64", "unknown"):
            with self.subTest(arch=arch), self.assertRaises(ValueError):
                plugin.check_receipt(self.folder, arch, self.trusted)
        for name, raw in self.original.items():
            path = self.folder.joinpath(name)
            path.write_bytes(raw + b" ")
            with self.subTest(file=name), self.assertRaises(ValueError):
                self.check(self.trusted)
            path.write_bytes(raw)

    def test_rehashed_duplicate_fields_invalid_tool_claims_and_release_flags(self):
        path = self.folder / "receipt.json"
        raw = b'{"release_authorized":true,' + self.original[path.name][1:]
        path.write_bytes(raw)
        with self.assertRaises(ValueError):
            self.check(digest(raw))
        for section, fields in (
            ("receipt", dict(arch="arm64", base="different", scan_target="/tmp/unrelated",
                             schema="unknown", unexpected=True, release_authorized=True)),
            ("signature", dict(arch="arm64", signer="other", backend_sha256="a" * 64,
                               manifest_sha256="b" * 64, gpgv_sha256="bad", release_authorized=True)),
            ("evidence", dict(trivy_sha256="bad", gpgv_sha256="b" * 64, release_authorized=True))
        ):
            # JSON numbers that compare equal to False are not a denial.
            with self.subTest(section=section, value=0), self.assertRaises(ValueError):
                self.check(self.seal(**{section: dict(release_authorized=0)}))
            for key, value in fields.items():
                with self.subTest(section=section, key=key):
                    expected = self.seal(**{section: {key: value}})
                    with self.assertRaises(ValueError):
                        self.check(expected)

    def test_catalog_archive_and_staged_files_cannot_replace_the_signed_inventory(self):
        with self.assertRaisesRegex(ValueError, "archive checksum"):
            self.check(self.seal(archive=self.original[self.archive] + b" "))
        catalog = self.read("versions.json")
        catalog["items"][0]["status"] = "revoked"
        with self.assertRaises(ValueError):
            self.check(self.seal(catalog=catalog))
        corrupt = b"malformed archive"
        catalog = self.read("versions.json")
        catalog["items"][0]["packages"]["linux-amd64"]["sha256"] = digest(corrupt)
        with self.assertRaises((zipfile.BadZipFile, ValueError)):
            self.check(self.seal(catalog=catalog, archive=corrupt))
        self.fx.files["module.js"] = b"changed"
        self.fx.stage()
        (self.folder / "context/prometheus/module.js").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "checksum"):
            self.check(self.seal(catalog=(self.fx.source / "versions.json").read_bytes(),
                                 archive=self.fx.source.joinpath(self.archive).read_bytes()))

    def test_wrong_machine_even_with_matching_signed_backend_and_staging(self):
        name = self.fx.binary
        raw = bytearray(self.fx.files[name])
        raw[18:20] = plugin.MACHINE["arm64"].to_bytes(2, "little")
        self.fx.files[name] = bytes(raw)
        self.verify.return_value[0]["files"][name] = digest(raw)
        self.fx.stage()
        (self.folder / "context/prometheus" / name).write_bytes(raw)
        expected = self.seal(catalog=(self.fx.source / "versions.json").read_bytes(),
                             archive=self.fx.source.joinpath(self.archive).read_bytes(),
                             signature=dict(backend_sha256=digest(raw)))
        with self.assertRaisesRegex(ValueError, "architecture"):
            self.check(expected)

    def test_rehashed_scan_requires_original_target_and_unmodified_backend_coverage(self):
        for version in (None, "go1.24.13", "1.26.11", "1.27.4"):
            report = self.read("trivy.json")
            report["Results"][0]["Packages"][0]["Version"] = version
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, "Go coverage"):
                self.check(self.seal(report=report))
        for target in ("relative/prometheus", "/tmp/../prometheus", "/tmp/other"):
            report = dict(self.read("trivy.json"), ArtifactName=target)
            with self.subTest(target=target), self.assertRaises(ValueError):
                self.check(self.seal(report=report, receipt=dict(scan_target=target)))
        for level, fields in (
            ("report", dict(ArtifactType="image", ArtifactName="/tmp/unrelated", SchemaVersion=1,
                            Trivy=dict(Version="0"), Results=[])),
            ("backend", dict(Target=plugin.BACKEND + "arm64", Type="jar", Packages=[dict(Name="stdlib")],
                             ExperimentalModifiedFindings=["synthetic"]))
        ):
            for key, value in fields.items():
                report = self.read("trivy.json")
                (report if level == "report" else report["Results"][0])[key] = value
                with self.subTest(key=key), self.assertRaises(ValueError):
                    self.check(self.seal(report=report))
        for severity in ("HIGH", "CRITICAL"):
            report = self.read("trivy.json")
            report["Results"].append(dict(Class="os-pkgs", Vulnerabilities=[
                dict(Severity=severity, VulnerabilityID="fixture")]))
            with self.subTest(severity=severity), self.assertRaisesRegex(ValueError, "blocking"):
                self.check(self.seal(report=report))

    def test_database_and_scan_dates_are_reverified_after_rehashing(self):
        different = (self.now - timedelta(hours=1)).isoformat()
        with self.assertRaises(ValueError):
            self.check(self.seal(db=dict(UpdatedAt=different)))
        for scan_age, db_age, reason in ((2, 0, "postdates"), (2, 144, "stale"), (48, 49, "stale")):
            report = self.read("trivy.json")
            report["CreatedAt"] = (self.now - timedelta(hours=scan_age)).isoformat()
            date = (self.now - timedelta(hours=db_age)).isoformat()
            expected = self.seal(report=report, db=dict(UpdatedAt=date), evidence=dict(db_updated=date))
            with self.subTest(scan=scan_age, db=db_age), self.assertRaisesRegex(ValueError, reason):
                self.check(expected)
        for raw in (b'{"UpdatedAt":"x","UpdatedAt":"y"}', b"not JSON"):
            with self.assertRaises(ValueError):
                self.check(self.seal(db=raw))

    def test_context_is_complete_with_exact_recipe_payload_and_modes(self):
        context = self.folder / "context"
        for path in (context, *context.rglob("*")):
            mode = 0o755 if path.is_dir() or path.name == self.fx.binary else 0o644
            self.assertEqual(path.stat().st_mode & 0o7777, mode)
            path.chmod(mode ^ 0o002)
            with self.subTest(mode=path.name), self.assertRaises(ValueError):
                self.check(self.trusted)
            path.chmod(mode)
            if path.is_file():
                raw = path.read_bytes()
                path.write_bytes(raw + b" ")
                with self.subTest(contents=path.name), self.assertRaises(ValueError):
                    self.check(self.trusted)
                path.write_bytes(raw)
        for parent in (self.folder, context, context / "prometheus/img"):
            extra = parent / "extra"
            extra.mkdir()
            with self.subTest(extra=parent.name), self.assertRaises(ValueError):
                self.check(self.trusted)
            extra.rmdir()

    def test_missing_files_and_links_to_identical_evidence_or_context(self):
        for name in (*self.original, "context", "context/prometheus/img", "context/prometheus/module.js"):
            path = self.folder.joinpath(name)
            moved = path.rename(self.folder.parent / "moved")
            with self.subTest(missing=name), self.assertRaises(ValueError):
                self.check(self.trusted)
            path.symlink_to(moved)
            with self.subTest(link=name), self.assertRaises(ValueError):
                self.check(self.trusted)
            path.unlink()
            moved.rename(path)
        os.link(self.folder / "context/prometheus/module.js", self.folder.parent / "alias")
        with self.assertRaises(ValueError):
            self.check(self.trusted)
