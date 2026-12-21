"""Private SIM storage tests. Every writer uses a disposable directory."""
import errno
import os
from pathlib import Path
import signal
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import storage
else:
    import storage


Store = storage.Store
INVALID = (ValueError, OSError)
FIRST = b'{"revision":1}'
SECOND = b'{"revision":2}'


def _write(path, data=b"{}"):
    path.write_bytes(data)
    path.chmod(0o600)
    return path


def _generation(store):
    folder = store.allocate()
    _write(folder / "opening.json")
    archive = folder / "archive"
    archive.mkdir(0o700)
    _write(archive / "00000001.json")
    return folder


class Storage(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.parent = Path(temp.name).resolve()
        self.root = self.parent / "desk"
        self.metadata = self.root / "session.json"

    def test_private_and_exclusive(self):
        child = """
from pathlib import Path
import sys
from storage import Store
try:
    with Store(Path(sys.argv[1])) as writer:
        writer.commit(b'{}')
except BlockingIOError:
    sys.exit(17)
"""
        with Store(self.root) as store:
            self.assertIsNone(store.read())
            first = store.allocate()
            store.commit(FIRST)
            second = store.allocate()
            store.commit(SECOND)
            self.assertNotEqual(first, second)
            for path in (first, second):
                self.assertRegex(path.name, r"^[0-9a-f]{32}$")
                self.assertEqual(path, store.folder(path.name))
            for path in (self.root, first, second, self.metadata):
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600 if path == self.metadata else 0o700)
            with self.assertRaises(BlockingIOError):
                Store(self.root)
            result = self.child(child)
            self.assertEqual(result.returncode, 17, result.stderr)
            self.assertEqual(store.read(), SECOND)
        store.close()
        with self.assertRaises(ValueError):
            store.commit(FIRST)
        with Store(self.root) as reopened:
            self.assertEqual(reopened.read(), SECOND)
            self.assertEqual(reopened.folder(first.name), first)

    def child(self, code, *args):
        return subprocess.run([sys.executable, "-B", "-c", code, self.root, *args],
                              cwd=Path(__file__).resolve().parent, capture_output=True, timeout=10)

    def test_process_death_at_publication_boundaries(self):
        # Stop precisely after file sync or replace, without sleeps or
        # production fault switches. A killed writer must release the lock.
        child = """
from pathlib import Path
import os, signal, sys
from storage import Store
with Store(Path(sys.argv[1])) as writer:
    assert writer.read() == sys.argv[2].encode()
    operation = sys.argv[3]
    original = getattr(os, operation)
    def stop(*args, **kwargs):
        original(*args, **kwargs)
        os.kill(os.getpid(), signal.SIGKILL)
    setattr(os, operation, stop)
    writer.commit(sys.argv[4].encode())
"""
        with Store(self.root) as store:
            store.commit(FIRST)
        for operation, expected in (("fsync", FIRST), ("replace", SECOND)):
            with self.subTest(operation=operation):
                result = self.child(child, FIRST.decode(), operation, SECOND.decode())
                self.assertEqual(result.returncode, -signal.SIGKILL, result.stderr)
                with Store(self.root) as reopened:
                    self.assertEqual(reopened.read(), expected)
        with Store(self.root) as reopened:
            self.assertEqual(reopened.read(), SECOND)
            self.assertEqual(len(list(self.root.glob(".pending-*"))), 1)

    def test_io_errors_before_publish_leave_prior_receipt(self):
        with Store(self.root) as store:
            store.commit(FIRST)
            write = os.write
            for method, fault in (("write", lambda fd, data: write(fd, data[:1])),
                                  ("write", OSError(errno.ENOSPC, "disk full")),
                                  ("fsync", OSError(errno.EIO, "file sync")),
                                  ("replace", OSError(errno.EIO, "replace"))):
                with self.subTest(method=method), patch.object(os, method, side_effect=fault):
                    with self.assertRaises(OSError):
                        store.commit(SECOND)
                self.assertEqual(store.read(), FIRST)
            store.commit(SECOND)
            self.assertEqual(store.read(), SECOND)

    def test_directory_sync_after_replace_and_on_recovery(self):
        with Store(self.root) as store:
            store.commit(FIRST)
            sync = os.fsync

            def fail_directory(fd):
                if stat.S_ISDIR(os.fstat(fd).st_mode):
                    self.assertEqual(self.metadata.read_bytes(), SECOND)
                    raise OSError(errno.EIO, "directory sync")
                sync(fd)

            with patch.object(os, "fsync", side_effect=fail_directory), self.assertRaises(OSError):
                store.commit(SECOND)
        with Store(self.root) as reopened:
            with patch.object(os, "fsync", side_effect=fail_directory), self.assertRaises(OSError):
                reopened.read()
            self.assertEqual(reopened.read(), SECOND)

    def test_missing_metadata_cannot_reinitialize_archived_sessions(self):
        with Store(self.root) as store:
            _write(self.root / (".pending-" + "d"*32), b"partial")
            self.assertIsNone(store.read())
            folder = _generation(store)
            store.commit(FIRST)
        self.metadata.unlink()
        with Store(self.root) as reopened:
            for operation in (reopened.read, reopened.allocate, lambda: reopened.commit(SECOND)):
                with self.assertRaisesRegex(ValueError, "missing"):
                    operation()
            self.assertTrue(folder.is_dir())
            self.assertFalse(self.metadata.exists())

    def test_initial_sync_failure_and_name_collisions(self):
        with patch.object(os, "fsync", side_effect=OSError(errno.EIO, "parent sync")):
            with self.assertRaises(OSError):
                Store(self.root)
        # Even failed initialization must release the exclusive lock.
        with Store(self.root) as store:
            folder = _generation(store)
            store.commit(FIRST)
            temp = _write(self.root / (".pending-" + folder.name), b"unpublished")
            with patch.object(storage.secrets, "token_hex", return_value=folder.name):
                with self.assertRaises(FileExistsError):
                    store.allocate()
                with self.assertRaises(FileExistsError):
                    store.commit(SECOND)
            self.assertEqual(temp.read_bytes(), b"unpublished")
            self.assertEqual(store.read(), FIRST)
            store.check_generation(folder)

    def test_bounds_and_regular_files(self):
        with Store(self.root) as store:
            largest = b"x" * (64 << 10)
            store.commit(largest)
            for raw in (b"", largest+b"x", "{}", None):
                with self.assertRaises(ValueError):
                    store.commit(raw)
            self.assertEqual(store.read(), largest)
            self.metadata.chmod(0o644)
            with self.assertRaises(ValueError):
                store.read()
            _write(self.metadata, largest+b"x")
            with self.assertRaises(ValueError):
                store.read()
            self.metadata.unlink()
            target = _write(self.parent / "outside", FIRST)
            for create in (lambda: self.metadata.symlink_to(target),
                           lambda: os.link(target, self.metadata),
                           lambda: os.mkfifo(self.metadata, 0o600)):
                create()
                with self.assertRaises(INVALID):
                    store.read()
                with self.assertRaises(INVALID):
                    store.commit(SECOND)
                self.metadata.unlink()
                self.assertEqual(target.read_bytes(), FIRST)

    def test_no_escape_or_implicit_parent_creation(self):
        link = self.parent / "link"
        other = self.parent / "other"
        other.mkdir(0o700)
        link.symlink_to(other)
        for bad in (Path("/"), Path("relative"), self.root / ".." / "desk", link,
                    link / "store", self.root / "missing"):
            with self.subTest(root=bad), self.assertRaises(INVALID):
                Store(bad)
        self.assertFalse(self.root.exists())
        self.assertEqual(list(other.iterdir()), [])
        self.root.mkdir(0o700)
        self.root.chmod(0o755)
        with self.assertRaises(ValueError):
            Store(self.root)
        self.root.chmod(0o700)
        with patch.object(os, "geteuid", return_value=os.geteuid()+1), self.assertRaises(ValueError):
            Store(self.root)
        with Store(self.root) as store:
            folder = store.allocate()
            (self.root / ("a"*32)).symlink_to(other)
            for name in ("a"*32, "..", "../other", folder.name+"/", "F"*32, 5):
                with self.assertRaises(INVALID):
                    store.folder(name)
            with self.assertRaises(INVALID):
                store.check_generation(other / folder.name)
            self.root.rename(self.parent / "previous")
            self.root.mkdir(0o700)
            with self.assertRaises(ValueError):
                store.commit(FIRST)
            self.assertFalse(self.metadata.exists())

    def test_resume_checks_all_paths_and_limits(self):
        with Store(self.root) as store:
            folder = _generation(store)
            store.check_generation(folder)
            wave = _write(folder / "wave.json")
            archive = folder / "archive"
            for path, limit in ((folder / "opening.json", 1 << 20), (wave, 1 << 20),
                                (archive / "00000001.json", 4 << 20)):
                with self.subTest(path=path):
                    os.truncate(path, limit+1)
                    with self.assertRaises(ValueError):
                        store.check_generation(folder)
                    _write(path)
                    path.chmod(0o644)
                    with self.assertRaises(ValueError):
                        store.check_generation(folder)
                    path.unlink()
                    path.symlink_to(_write(self.parent / "outside"))
                    with self.assertRaises(INVALID):
                        store.check_generation(folder)
                    path.unlink()
                    _write(path)
            archive.rename(self.parent / "elsewhere")
            archive.symlink_to(self.parent / "elsewhere")
            with self.assertRaises(INVALID):
                store.check_generation(folder)

    def test_resume_tolerates_only_go_pending_links(self):
        with Store(self.root) as store:
            folder = _generation(store)
            archive = folder / "archive"
            record = archive / "00000001.json"
            _write(archive / ".pending-0", b"")
            os.link(record, archive / ".pending-4294967295")
            store.check_generation(folder)
            for name in ("00000003.json", ".pending-4294967296", ".pending-untrusted", "junk"):
                extra = _write(archive / name)
                with self.assertRaises(ValueError):
                    store.check_generation(folder)
                extra.unlink()
            second = _write(archive / "00000002.json")
            os.link(second, self.parent / "elsewhere")
            with self.assertRaises(ValueError):
                store.check_generation(folder)
