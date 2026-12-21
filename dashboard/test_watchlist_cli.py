"""SIM reader entry points, hidden key prompt and storage isolation."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest import TestCase
from unittest.mock import patch
import warnings

if __package__:
    from . import storage, watchlist
else:
    import storage
    import watchlist


class WatchlistCLI(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve() / "reader"

    def test_help_and_keyed_mode_without_terminal(self):
        script = Path(watchlist.__file__).resolve()
        help_text = subprocess.check_output(
            [sys.executable, "-IB", script, "--help"], timeout=10, cwd=self.root.parent)
        self.assertIn(b"--after", help_text)
        with patch("sys.argv", ["watchlist", "--keyed", "--state", str(self.root), "--after", "0"]), \
                patch.object(watchlist, "getpass") as prompt, patch("sys.stdin", StringIO()), \
                redirect_stderr(StringIO()) as errors, redirect_stdout(StringIO()) as output, \
                self.assertRaises(SystemExit) as refusal:
            watchlist.main()
        self.assertNotEqual(refusal.exception.code, 0)
        prompt.assert_not_called()
        self.assertNotIn("Traceback", errors.getvalue())
        self.assertFalse(output.getvalue() or self.root.exists())

    def test_terminal_losing_echo_control_stops_before_read(self):
        def fallback(message):
            warnings.warn("cannot disable echo", watchlist.GetPassWarning)
            self.fail("attempted a visible key read")

        with patch.object(sys.stdin, "isatty", return_value=True), \
                patch.object(sys.stderr, "isatty", return_value=True), \
                patch.object(watchlist, "getpass", side_effect=fallback), \
                self.assertRaisesRegex(ValueError, "hidden input unavailable"):
            watchlist._key()

    def test_practice_and_watchlist_roots_are_not_interchangeable(self):
        for writer, reader in [(storage.Store, storage.WatchlistStore), (storage.WatchlistStore, storage.Store)]:
            root = self.root.parent / writer.__name__
            with writer(root) as store:
                store.commit(b"private")
            with reader(root) as store, self.assertRaises(ValueError):
                store.commit(b"replacement")
            with writer(root) as store:
                self.assertEqual(store.read(), b"private")

    def test_pending_and_generation_names_are_scoped_to_one_store(self):
        self.root.mkdir(mode=0o700)
        name = "a" * 32
        for other in (name, ".pending-" + name, ".watchlist-" + name):
            path = self.root / other
            if other == name:
                path.mkdir(mode=0o700)
            else:
                path.touch(mode=0o600)
            reader = storage.Store if other.startswith(".watchlist-") else storage.WatchlistStore
            with reader(self.root) as store, self.assertRaises(ValueError):
                store.read()
            if path.is_dir():
                path.rmdir()
            else:
                path.unlink()
