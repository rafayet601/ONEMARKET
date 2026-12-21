"""The private SIM handoff must be repeatable, complete and source-only."""
import hashlib
import io
import os
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pilot_kit as kit


class PilotKit(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory(prefix="pilot kit ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.root.joinpath(kit.GUIDE).parent.mkdir(parents=True)
        self.root.joinpath(kit.GUIDE).write_text("guide")

    def test_full_inventory_and_checksums(self):
        with tarfile.open(fileobj=io.BytesIO(kit.bundle(kit.ROOT))) as archive:
            self.assertTrue(all(m.isfile() and m.mode == 0o644 and m.mtime == 0 for m in archive))
            files = {m.name: archive.extractfile(m).read() for m in archive}
            self.assertEqual(len(files), len(archive.getmembers()))
        sums = files.pop("SHA256SUMS").decode().splitlines()
        self.assertEqual(sorted(sums), sorted(hashlib.sha256(data).hexdigest() + "  " + name
                                              for name, data in files.items()))
        self.assertEqual(files.pop("START-HERE.md"), kit.ROOT.joinpath(kit.GUIDE).read_bytes())
        for name in ("Makefile", "dashboard/amend.js", "dashboard/requirements-markets.txt",
                     "tools/replayctl/requirements.txt", "tools/scripts/pilot_linux.sh",
                     "tools/scripts/pilot_checkpoint.py", "tools/scripts/check_linux_recovery.py"):
            self.assertEqual(files[name], kit.ROOT.joinpath(name).read_bytes())
        self.assertFalse(any(name.startswith((".git", "build/", "deploy/", ".env.local", "docs/incidents/"))
                             for name in files))

    def test_repeated_private_exports_ignore_other_files(self):
        source = self.root / "dashboard"
        source.mkdir()
        (source / "app.js").write_text("demo")
        with patch.object(kit, "SOURCES", {"dashboard": "app.js"}):
            first, one = kit.create(self.root)
            (source / "extra.js").write_text("private")
            (self.root / ".env.local").write_text("private")
            second, two = kit.create(self.root)
        self.assertNotEqual(one.parent, two.parent)
        self.assertEqual(self.root.joinpath(one.parent).stat().st_mode & 0o077, 0)
        self.assertEqual(first, second)
        self.assertEqual(first, hashlib.sha256(self.root.joinpath(one).read_bytes()).hexdigest())
        self.assertEqual(self.root.joinpath(one).read_bytes(), self.root.joinpath(two).read_bytes())
        with tarfile.open(self.root.joinpath(two)) as archive:
            self.assertEqual(set(archive.getnames()), {"dashboard/app.js", "SHA256SUMS", "START-HERE.md"})
        (self.root / "build/pilot-kits").rename(self.root / "hold")
        (self.root / "build/pilot-kits").symlink_to(self.root / "hold")
        with patch.object(kit, "SOURCES", {"dashboard": "app.js"}), self.assertRaisesRegex(
                ValueError, "redirected pilot output"):
            kit.create(self.root)

    def test_refuses_missing_or_redirected_inputs_before_writing(self):
        folder = self.root / "folder"
        folder.mkdir()
        (folder / "file").write_text("private")
        (self.root / "link").symlink_to(folder)
        (self.root / "file").symlink_to(folder / "file")
        os.link(folder / "file", self.root / "alias")
        for name in ("missing", "folder", "link/file", "file", "alias", "../input"):
            with self.subTest(name=name), patch.object(kit, "SOURCES", {"": name}):
                with self.assertRaises((ValueError, FileNotFoundError)):
                    kit.create(self.root)
        self.assertFalse((self.root / "build").exists())

    def test_sim_is_required(self):
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaisesRegex(ValueError, "SIM"):
            kit.create(self.root)
