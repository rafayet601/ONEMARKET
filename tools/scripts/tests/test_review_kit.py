"""The portable review must be repeatable and limited to named inputs."""
import hashlib
import io
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import review_kit


class Kit(unittest.TestCase):
    def test_same_bytes_and_exact_inventory(self):
        first, second = io.BytesIO(), io.BytesIO()
        for out in (first, second):
            review_kit.bundle(review_kit.ROOT, out)
        self.assertEqual(first.getvalue(), second.getvalue())
        first.seek(0)
        with tarfile.open(fileobj=first) as archive:
            self.assertTrue(all(m.isfile() and m.mode == 0o644 for m in archive))
            files = {m.name.removeprefix("review-kit/"): archive.extractfile(m).read() for m in archive}
        sums = files.pop("SHA256SUMS").decode().splitlines()
        self.assertEqual(len(files), len(review_kit.FILES))
        self.assertEqual(sums, [hashlib.sha256(data).hexdigest() + "  " + name for name, data in sorted(files.items())])
        self.assertIn("REVIEW.md", files)
        self.assertIn("tools/scripts/review_images.py", files)
        markets = "dashboard/requirements-markets.txt"
        self.assertEqual(files[markets], review_kit.ROOT.joinpath(markets).read_bytes())
        self.assertEqual([name for name in files if name.startswith("dashboard/")], [markets])
        self.assertFalse(any(name.startswith((".git/", ".env.local", "build/", "docs/incidents/")) for name in files))

    def test_rejects_indirection_before_writing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "directory").mkdir()
            (root / "directory/input").write_text("private")
            (root / "link").symlink_to("directory")
            (root / "file").symlink_to("directory/input")
            for name in ("link/input", "file", "directory", "directory/../directory/input"):
                with self.subTest(name=name), patch.object(review_kit, "FILES", (name,)):
                    out = io.BytesIO()
                    with self.assertRaisesRegex(ValueError, "unsafe review input"):
                        review_kit.bundle(root, out)
                    self.assertEqual(out.getvalue(), b"")
