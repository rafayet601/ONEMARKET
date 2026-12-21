"""Exercise post-Syft checks and rollover in a private tree. No scanner or daemon."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import artifact_hashes
import image_scan
import publish_package


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="package tests ")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.build = self.root / "build"
        self.work = self.build / "package.test"
        for name in ("dist", "sbom"):
            self.build.joinpath(name).mkdir(parents=True)
            self.build.joinpath(name, "prior").write_text(name)
            self.work.joinpath(name).mkdir(parents=True)
        for rel in ("go.mod", "tools/scripts/requirements.txt", "dashboard/requirements-markets.txt",
                    "cmake/third_party/components.json",
                    "deploy/tool-images.yaml", "deploy/docker-compose.yml"):
            self.root.joinpath(rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(image_scan.ROOT.joinpath(rel), self.root.joinpath(rel))
        ctx = patch.object(image_scan, "ROOT", self.root)
        ctx.start()
        self.addCleanup(ctx.stop)
        self.archive = self.work / "dist/onemarket.tar.gz"
        self.archive.write_bytes(b"synthetic archive")
        self.bom = self.work / "sbom/onemarket.cdx.json"
        source = self.work / "sbom/syft.cdx.json"
        metadata = dict(component=dict(name="onemarket"),
                        tools=dict(components=[dict(name="syft", version="1.57.2")]))
        libs = [dict(type="library", purl=p) for p in artifact_hashes.required_packages(self.root)
                if not p.startswith("pkg:github/")]
        source.write_text(json.dumps(dict(bomFormat="CycloneDX", metadata=metadata, components=libs)))
        subprocess.run([sys.executable, str(SCRIPTS / "sbom_merge.py"), source, self.bom,
                        self.archive, self.root], check=True, capture_output=True)

    def previous(self, root):
        for name in ("dist", "sbom"):
            self.assertEqual(root.joinpath(name, "prior").read_text(), name)

    def test_verified_pair_retains_earlier_evidence(self):
        raw = self.bom.read_bytes()
        publish_package.publish(self.work)
        self.previous(self.work / "previous")
        self.assertEqual((self.build / "sbom/onemarket.cdx.json").read_bytes(), raw)
        self.assertEqual((self.build / "dist/onemarket.tar.gz").read_bytes(), b"synthetic archive")

    def test_markets_pin_is_required_before_replacing_prior_evidence(self):
        doc = json.loads(self.bom.read_bytes())
        prefix = "pkg:pypi/websockets@"
        expected = prefix + "17.4"
        others = [c for c in doc["components"] if not c["purl"].startswith(prefix)]
        for replacement in ([], [dict(type="library", purl=prefix + "16.0")]):
            doc["components"] = others + replacement
            self.bom.write_text(json.dumps(doc))
            with self.assertRaisesRegex(ValueError, "incomplete SBOM inventory", msg=replacement) as error:
                publish_package.publish(self.work)
            self.assertIn(expected, str(error.exception))
            self.previous(self.build)
        doc["components"] = others + [dict(type="library", purl=expected + "?package-id=fixture")]
        self.bom.write_text(json.dumps(doc))
        publish_package.publish(self.work)
        self.previous(self.work / "previous")

    def test_invalid_markets_manifest_cannot_hide_missing_websockets(self):
        path = self.root / "dashboard/requirements-markets.txt"
        pin = path.read_text()
        doc = json.loads(self.bom.read_bytes())
        doc["components"] = [c for c in doc["components"] if not c["purl"].startswith("pkg:pypi/websockets@")]
        self.bom.write_text(json.dumps(doc))
        for fixture in (None, "", "# empty\n", pin + pin, pin.replace("websockets", "PyYAML"),
                        pin.replace("==17.4", ">=17.4"), pin.replace("==17.4", "==17.*"),
                        "websockets==17.4\n", pin.replace("sha256:", "sha256:0")):
            if fixture is None:
                path.unlink()
            else:
                path.write_text(fixture)
            with self.assertRaisesRegex(ValueError, r"dashboard/requirements-markets\.txt", msg=fixture):
                publish_package.publish(self.work)
            self.previous(self.build)

    def test_wrong_archive_or_incomplete_inventory_never_replaces_previous(self):
        self.archive.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "another archive"):
            publish_package.publish(self.work)
        self.previous(self.build)
        self.archive.write_bytes(b"synthetic archive")
        doc = json.loads(self.bom.read_bytes())
        doc["components"] = [c for c in doc["components"] if c["type"] == "container"]
        self.bom.write_text(json.dumps(doc))
        with self.assertRaisesRegex(ValueError, "incomplete SBOM"):
            publish_package.publish(self.work)
        self.previous(self.build)

    def test_pins_changed_since_staging(self):
        path = self.root / "deploy/docker-compose.yml"
        path.write_text(path.read_text().replace("@sha256:", "@sha256:f", 1))
        with self.assertRaisesRegex(ValueError, "invalid pin"):
            publish_package.publish(self.work)
        self.previous(self.build)

    def test_rolls_back_on_second_install_error(self):
        rename = Path.rename

        def fail(path, target):
            if path == self.work / "sbom":
                raise OSError("interrupted")
            return rename(path, target)

        with patch.object(Path, "rename", fail), self.assertRaisesRegex(OSError, "interrupted"):
            publish_package.publish(self.work)
        self.previous(self.build)
        self.assertTrue(self.archive.is_file() and self.bom.is_file())

    def test_archive_must_be_a_local_regular_file(self):
        redirected = self.work / "other"
        self.archive.rename(redirected)
        self.archive.symlink_to(redirected)
        with self.assertRaisesRegex(ValueError, "regular file"):
            publish_package.publish(self.work)
        self.previous(self.build)


class ScannerExit(unittest.TestCase):
    def test_detached_nonzero_oom_and_inspection_failure_are_not_success(self):
        script = """
source tools/scripts/common.sh
tool_image() { echo fixture; }
docker() {
    echo "$@" >&2
    case "$1" in
        create) echo id ;;
        inspect) [ "$state" != unavailable ] || return 1; echo "$state" ;;
        cp|start|rm) return 0 ;;
        *) return 1 ;;
    esac
}
state=$1
scan_copy syft fixture /stage scan dir:/stage
"""
        for state in ("exited:0:false", "exited:17:false", "exited:0:true", "running:0:false", "unavailable"):
            with self.subTest(state=state):
                result = subprocess.run(["bash", "-c", script, "test", state], cwd=SCRIPTS.parents[1],
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode == 0, state == "exited:0:false", result.stderr)
                self.assertIn("--network none --cap-drop=ALL --security-opt=no-new-privileges", result.stderr)
                self.assertTrue(result.stderr.rstrip().endswith("rm -f id"), result.stderr)
