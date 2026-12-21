"""Interrupt a fresh grouped SIM writer and recover from the original request."""
import os
import select
import signal
import stat
import subprocess
import tempfile
from time import monotonic_ns

from assess_scale import NS, digest, require
from run_continuous import GENESIS


def interrupt(command, marker, *, timeout=120):
    """Only signal the child created here. No PID is taken from disk or arguments."""
    require(timeout > 0 and not os.path.lexists(marker), "invalid interruption point")
    deadline = monotonic_ns() + timeout * NS
    pause = select.poll()
    with tempfile.TemporaryFile() as output, subprocess.Popen(
            command, stdin=subprocess.DEVNULL, stdout=output) as child:
        try:
            while not marker.is_file():
                require(child.poll() is None, "writer exited before the requested point")
                require(monotonic_ns() < deadline, "writer did not reach interruption point")
                pause.poll(2)  # Milliseconds. The observed prefix can be longer than requested.
            require(child.poll() is None, "writer already exited")
            child.kill()
            require(child.wait(timeout=10) == -signal.SIGKILL, "writer was not interrupted")
            require(os.fstat(output.fileno()).st_size == 0, "writer exposed an acknowledgement before interruption")
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)


def _inventory(inbox):
    info = inbox.lstat()
    require(stat.S_ISDIR(info.st_mode) and not info.st_mode & 0o077, "private inbox required")
    numbered, pending = {}, {}
    for path in inbox.iterdir():
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and not info.st_mode & 0o077 and info.st_size <= 4 << 20,
                "unexpected inbox entry")
        group = pending if path.name.startswith(".pending-") else numbered
        group[path.name] = path.read_bytes()
    return numbered, pending


def inspect_prefix(inbox, expected):
    numbered, pending = _inventory(inbox)
    n = len(numbered)
    require(0 < n < len(expected), "a nonempty incomplete history is required")
    for i in range(1, n+1):
        name = f"{i:08d}.json"
        require(name in expected and numbered.get(name) == expected[name], "interrupted history changed")
    return n, pending


def recover(inbox, tool, source, paths, archive, replies, after):
    require(os.environ.get("ONEMARKET_ENV") == "SIM" and 1 <= after < len(paths), "invalid restart trial")
    inbox.mkdir(mode=0o700)
    command = [tool, *source, inbox]
    original = [GENESIS, *paths]
    interrupt([*command, *original], inbox / f"{after:08d}.json")
    n, pending = inspect_prefix(inbox, archive)
    require(n >= after, "published marker disappeared")
    prefix_head, prefix_reply = replies[n-1]
    head, final = replies[-1]

    def check(args, wanted, count):
        actual = subprocess.check_output([*command, *args], timeout=120)
        require(digest(actual) == wanted, "unexpected recovery acknowledgement")
        numbered, retained = _inventory(inbox)
        require(retained == pending, "recovery modified temporary evidence")
        require(len(numbered) == count and all(numbered.get(f"{i:08d}.json") == archive[f"{i:08d}.json"]
                                               for i in range(1, count+1)), "recovery changed revision bytes")

    # The independent oracle supplied the expected digest before the original
    # invocation. A name found after the crash never becomes a trusted head.
    check([prefix_head], prefix_reply, n)
    check(original, final, len(paths))
    check([head], final, len(paths))
    check(original, final, len(paths))
    check([GENESIS, *paths[:n]], prefix_reply, len(paths))
    return dict(signal="SIGKILL", requested_after=after, visible_revisions=n, pending_files=len(pending),
                original_reply_bytes=0, prefix_head=prefix_head, resumed_revisions=len(paths)-n,
                recovered_head=head, historical_reply_sha256=prefix_reply, final_reply_sha256=final)
