"""Check the assembled trading script without building or serving SIM data."""
import io
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import build
else:
    import build


class DeskSyntax(unittest.TestCase):
    def test_optional_node_preserves_rendered_page(self):
        model = dict(standalone=True, market={"instruments": []})
        checked = build.render(model)
        with patch.object(build.shutil, "which", return_value=None), \
                patch.object(build.sys, "stderr", new_callable=io.StringIO) as warnings:
            self.assertEqual(build.render(model), checked)
            self.assertIn("skipping dashboard JavaScript", warnings.getvalue())

    def test_syntax_error_stops_before_preparation_or_publication(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "index.html").write_bytes((build.HERE / "index.html").read_bytes())
            for name in ("style.css", "drill.js", "feed.js", "flow.js", "order_history.js", "app.js"):
                (root / name).touch()
            (root / "app.js").write_text("const warning = 1;")
            saved = root / "OneMarket.html"
            saved.write_bytes(b"previous demo")
            for source in ("const text = 'Insuffic\nient buying power.';", "const warning = 2;", "return 1;"):
                (root / "amend.js").write_text(source)
                with self.subTest(source=source), patch.multiple(build, HERE=root, OUT=root), \
                        patch.dict(os.environ, ONEMARKET_ENV="SIM"), patch.object(os, "chdir"), \
                        patch.object(os, "umask"), patch.object(build.sys, "argv", ["build.py", "--journey", "."]), \
                        patch.object(build, "prepare") as prepare:
                    with self.assertRaisesRegex(ValueError, "SyntaxError"):
                        build.main()
                    prepare.assert_not_called()
                    self.assertEqual(saved.read_bytes(), b"previous demo")
