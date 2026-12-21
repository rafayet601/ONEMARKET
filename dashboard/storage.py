"""Private, single-writer snapshot storage for local SIM clients.

The caller owns canonical encoding, schema validation and controller replay.
Only the named metadata file is replaced. Practice generations are append-only.
A failed directory sync leaves publication uncertain until read()
reestablishes the barrier under the same exclusive directory lock.
"""
from contextlib import contextmanager
import fcntl
import os
from pathlib import Path
import re
import secrets
import stat


_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_LIMIT = 64 << 10
_GENERATION = re.compile("[0-9a-f]{32}")


@contextmanager
def _parent(path):
    # Walk from / so a symlink in an ancestor cannot redirect creation.
    fd = os.open("/", _DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            old, fd = fd, os.open(part, _DIRECTORY, dir_fd=fd)
            os.close(old)
        yield fd
    finally:
        os.close(fd)


def _private_dir(info):
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) != 0o700):
        raise ValueError("expected a private 0700 directory")


@contextmanager
def _child(parent, name):
    fd = os.open(name, _DIRECTORY, dir_fd=parent)
    try:
        _private_dir(os.fstat(fd))
        yield fd
    finally:
        os.close(fd)


def _file(parent, name, limit, *, allow_pair=False):
    info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or stat.S_IMODE(info.st_mode) not in (0o400, 0o600)
            or not 1 <= info.st_nlink <= (2 if allow_pair else 1)
            or info.st_size > limit):
        raise ValueError("expected a bounded private regular file")
    return info


def _check_archive(fd):
    # Go publishes by linking a synced .pending-<uint32> to a record.
    # Process death can leave both names for the same inode. Any other
    # additional link (including one outside this archive) is unexpected.
    pairs = {}
    count = 0
    for name in sorted(os.listdir(fd)):
        pending = name.startswith(".pending-")
        if pending:
            suffix = name[len(".pending-"):]
            if not re.fullmatch("0|[1-9][0-9]{0,9}", suffix) or int(suffix) >= 2**32:
                raise ValueError("unexpected archive temporary file")
        else:
            count += 1
            if name != f"{count:08d}.json":
                raise ValueError("unexpected or missing archive record")
        info = _file(fd, name, 4 << 20, allow_pair=True)
        if not pending and not info.st_size:
            raise ValueError("empty archive record")
        if info.st_nlink == 2:
            pairs.setdefault((info.st_dev, info.st_ino), []).append(pending)
    if not count or any(pair != [True, False] for pair in pairs.values()):
        raise ValueError("empty archive or unverified archive links")


class _PointerStore:
    """One metadata file per private directory, locked for the whole operation."""

    _generations = False

    def __init__(self, root: Path):
        if (not isinstance(root, Path) or root.anchor != "/" or not root.name
                or ".." in root.parts):
            raise ValueError("absolute store directory required")
        self._root = root
        self._published = None
        self._fd = None
        try:
            with _parent(root) as parent:
                try:
                    os.mkdir(root.name, 0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                self._fd = os.open(root.name, _DIRECTORY, dir_fd=parent)
                _private_dir(os.fstat(self._fd))
                fcntl.flock(self._fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                os.fsync(parent)
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._fd is not None:
            fd, self._fd = self._fd, None
            os.close(fd)

    def _locked(self):
        if self._fd is None:
            raise ValueError("store is closed")
        # Returned Paths must still refer to the locked directory.
        with _parent(self._root) as parent, _child(parent, self._root.name) as current:
            if not os.path.samestat(os.fstat(current), os.fstat(self._fd)):
                raise ValueError("store directory changed")
        return self._fd

    def read(self):
        root = self._locked()
        names = os.listdir(root)
        generations = False
        for name in names:
            if self._generations and _GENERATION.fullmatch(name):
                _private_dir(os.stat(name, dir_fd=root, follow_symlinks=False))
                generations = True
            elif name.startswith(self._pending) and _GENERATION.fullmatch(name[len(self._pending):]):
                _file(root, name, _LIMIT)
            elif name != self._receipt:
                raise ValueError("unexpected store entry")
        if self._receipt not in names:
            if generations or self._published:
                raise ValueError("missing store metadata")
            self._published = False
            return None
        raw = self._read_pointer(root)
        os.fsync(root)
        self._published = raw
        return raw

    def _read_pointer(self, root):
        info = _file(root, self._receipt, _LIMIT)
        fd = os.open(self._receipt, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=root)
        try:
            if not os.path.samestat(info, os.fstat(fd)):
                raise ValueError("store metadata changed")
            raw = os.read(fd, _LIMIT + 1)
            if not raw or len(raw) != info.st_size:
                raise ValueError("incomplete store metadata")
        finally:
            os.close(fd)
        return raw

    def verify_pointer(self):
        """Detect unexpected changes while this process holds the writer lock."""
        if not self._published or self._read_pointer(self._locked()) != self._published:
            raise ValueError("store metadata changed")

    def commit(self, raw: bytes):
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError("expected 1 to 65536 session metadata bytes")
        if self._published is None:
            self.read()
        root = self._locked()
        if self._published:
            self.verify_pointer()
        elif self._receipt in os.listdir(root):
            raise ValueError("unexpected store metadata")
        name = self._pending + secrets.token_hex(16)
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=root)
        try:
            if os.write(fd, raw) != len(raw):
                raise OSError("incomplete store metadata write")
            os.fsync(fd)
        finally:
            os.close(fd)
        # Failed commits can leave private temporary files. Never reuse them.
        self._locked()
        os.replace(name, self._receipt, src_dir_fd=root, dst_dir_fd=root)
        self._published = raw
        os.fsync(root)
        self._locked()


class WatchlistStore(_PointerStore):
    """A watchlist cannot open a practice session or its pending metadata."""

    _receipt = "watchlist.json"
    _pending = ".watchlist-"


class Store(_PointerStore):
    """Hold the practice root lock for the entire server lifetime."""

    _receipt = "session.json"
    _pending = ".pending-"
    _generations = True

    def allocate(self):
        if self._published is None:
            self.read()
        root = self._locked()
        name = secrets.token_hex(16)
        os.mkdir(name, 0o700, dir_fd=root)
        os.fsync(root)
        return self.folder(name)

    def folder(self, name: str):
        if type(name) is not str or not _GENERATION.fullmatch(name):
            raise ValueError("invalid practice generation")
        with _child(self._locked(), name):
            return self._root / name

    def check_generation(self, folder: Path):
        """Check paths before resuming a retained controller archive."""
        if (not isinstance(folder, Path) or folder.parent != self._root
                or not _GENERATION.fullmatch(folder.name)):
            raise ValueError("invalid practice generation path")
        with _child(self._locked(), folder.name) as generation:
            files = set(os.listdir(generation))
            if files - {"opening.json", "archive", "wave.json"}:
                raise ValueError("unexpected practice generation entry")
            if not _file(generation, "opening.json", 1 << 20).st_size:
                raise ValueError("empty practice opening")
            if "wave.json" in files:
                _file(generation, "wave.json", 1 << 20)
            with _child(generation, "archive") as archive:
                _check_archive(archive)
