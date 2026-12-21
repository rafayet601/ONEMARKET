"""Exercise the restart harness with real disposable children and synthetic files."""
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_receipt_restart as restart


# Publish the PID atomically. Any partial stdout must precede the marker,
# and the process cannot finish naturally after publishing it.
CHILD = """
import os, signal, sys
from pathlib import Path
mode, marker = sys.argv[1], Path(sys.argv[2])
if mode == "exit":
    sys.exit(0)
if mode == "died":
    os.kill(os.getpid(), signal.SIGKILL)
if mode == "partial":
    os.write(1, b"x")
if mode != "timeout":
    pending = marker.with_suffix(".tmp")
    pending.write_text(str(os.getpid()))
    pending.replace(marker)
signal.pause()
"""


class InterruptedWriter(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.marker = Path(tmp.name) / "ready"
        self.children = []
        spawn = subprocess.Popen

        def capture(*args, **kwargs):
            child = spawn(*args, **kwargs)
            self.children.append(child)
            self.addCleanup(self.cleanup_child, child)
            return child

        observer = patch.object(subprocess, "Popen", capture)
        observer.start()
        self.addCleanup(observer.stop)

    @staticmethod
    def cleanup_child(child):
        if child.poll() is None:
            child.kill()
        child.wait(timeout=5)

    def interrupt(self, mode):
        command = [sys.executable, "-I", "-S", "-B", "-c", CHILD, mode, str(self.marker)]
        restart.interrupt(command, self.marker, timeout=1 if mode == "timeout" else 5)

    def check_reaped(self, status, marked):
        self.assertEqual(len(self.children), 1)
        child = self.children[0]
        self.assertEqual(child.returncode, status)
        if marked:
            self.assertEqual(self.marker.read_text(), str(child.pid))
        else:
            self.assertFalse(self.marker.exists())
        with self.assertRaises(ChildProcessError):
            os.waitpid(child.pid, os.WNOHANG)

    def test_kills_and_reaps_exactly_the_marked_child(self):
        self.interrupt("ready")
        self.check_reaped(-signal.SIGKILL, True)

    def test_rejects_even_one_byte_of_stdout_before_kill(self):
        with self.assertRaises(ValueError):
            self.interrupt("partial")
        self.check_reaped(-signal.SIGKILL, True)

    def test_exit_before_marker_cannot_count_as_an_interruption(self):
        for mode, status in (("exit", 0), ("died", -signal.SIGKILL)):
            self.children.clear()
            with self.subTest(mode=mode):
                with self.assertRaises(ValueError):
                    self.interrupt(mode)
                self.check_reaped(status, False)

    def test_timeout_reaps_unmarked_child(self):
        with self.assertRaises(ValueError):
            self.interrupt("timeout")
        self.check_reaped(-signal.SIGKILL, False)

    def test_preexisting_marker_refused_before_launch(self):
        self.marker.write_bytes(b"old")
        with self.assertRaises(ValueError):
            self.interrupt("ready")
        self.assertEqual(self.children, [])
        self.assertEqual(self.marker.read_bytes(), b"old")


class ReceiptPrefix(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.inbox = Path(tmp.name) / "inbox"
        self.inbox.mkdir(mode=0o700)
        self.expected = {"00000001.json": b"a", "00000002.json": b"b", "00000003.json": b"c"}

    def write(self, name, data):
        path = self.inbox.joinpath(name)
        path.touch(mode=0o600)
        path.write_bytes(data)
        return path

    def test_strict_prefix_and_pending_bytes_preserved(self):
        self.write("00000001.json", b"a")
        self.assertEqual(restart.inspect_prefix(self.inbox, self.expected), (1, {}))
        second = self.write("00000002.json", b"b")
        pending = {".pending-first": b"", ".pending-second": b"\x00\xff"}
        for name, data in pending.items():
            self.write(name, data)
        # A death between link and cleanup leaves the pending inode under
        # two names. Only the numbered entry advances the recovered prefix.
        os.link(second, self.inbox / ".pending-linked")
        pending[".pending-linked"] = b"b"
        self.assertEqual(restart.inspect_prefix(self.inbox, self.expected), (2, pending))
        self.assertEqual({p.name: p.read_bytes() for p in self.inbox.iterdir()},
                         {"00000001.json": b"a", "00000002.json": b"b", **pending})

    def test_rejects_empty_changed_gapped_complete_or_foreign_histories(self):
        for files in ({}, {".pending-only": b"x"}, {"00000001.json": b"a\n"}, {"00000002.json": b"b"},
                      {"00000001.json": b"a", "00000003.json": b"c"}, self.expected,
                      {"00000001.json": b"a", "foreign": b"x"}):
            with self.subTest(files=files):
                for name, data in files.items():
                    self.write(name, data)
                with self.assertRaises(ValueError):
                    restart.inspect_prefix(self.inbox, self.expected)
                for item in self.inbox.iterdir():
                    item.unlink()

    def test_rejects_nonregular_entries_even_with_matching_bytes(self):
        self.write("00000001.json", b"a")
        target = self.inbox.parent / "target"
        target.write_bytes(b"b")
        target.chmod(0o600)
        for name in ("00000002.json", ".pending-second"):
            with self.subTest(name=name):
                entry = self.inbox.joinpath(name)
                entry.symlink_to(target)
                with self.assertRaises(ValueError):
                    restart.inspect_prefix(self.inbox, self.expected)
                entry.unlink()
                entry.mkdir(mode=0o700)
                with self.assertRaises(ValueError):
                    restart.inspect_prefix(self.inbox, self.expected)
                entry.rmdir()

    def test_rejects_public_revision(self):
        self.write("00000001.json", b"a").chmod(0o644)
        with self.assertRaises(ValueError):
            restart.inspect_prefix(self.inbox, self.expected)
