"""Kill a disposable SIM reader at real checkpoint boundaries and retry its range."""
from hashlib import sha256
import json
import os
from pathlib import Path
import select
import signal
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from sdk.python.onemarket import ReplayClient

if __package__:
    from . import developer_api, market, market_stream, markets_page, watchlist
    from .storage import WatchlistStore
else:
    import developer_api
    import market
    import market_stream
    import markets_page
    import watchlist
    from storage import WatchlistStore


SYMBOLS = ("ORBT", "NEXA", "AXIS", "FLUX", "VELA")
# Two full pages through 669 and 719, then one print per symbol at 720.
AFTER, END = 619, 720


def _writer(root, boundary):
    tape = json.loads((root.parent / "tape.json").read_bytes())
    client = ReplayClient(developer_api.Replay(tape).respond)
    commit, write, fsync, replace = WatchlistStore.commit, os.write, os.fsync, os.replace

    def pause(point):
        if point == boundary:
            write(1, b"!")
            select.select([0], [], [], 10)
            raise AssertionError("writer advanced beyond the selected boundary")

    def partial(fd, data):
        if boundary == "partial":
            write(fd, data[:17])
            pause("partial")
        return write(fd, data)

    def sync(fd):
        fsync(fd)
        pause("directory-sync" if stat.S_ISDIR(os.fstat(fd).st_mode) else "file-sync")

    def publish(*args, **kwargs):
        replace(*args, **kwargs)
        pause("replace")

    def save(store, raw):
        # Limit instrumentation to the second page. Keep the initial read,
        # the first committed page and the final short page untouched.
        if json.loads(raw)["snapshot"]["sequence"] != 719:
            return commit(store, raw)
        with patch.object(os, "write", partial), patch.object(os, "fsync", sync), \
                patch.object(os, "replace", publish):
            commit(store, raw)

    with patch.object(WatchlistStore, "commit", save):
        watchlist.resume(client, tape, root, SYMBOLS, AFTER, END)
    pause("lost-reply")
    raise AssertionError("checkpoint boundary never reached")


class WatchlistCrash(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.tape = market_stream.project(market.build_market())
        cls.api = developer_api.Replay(cls.tape)

    def stop_writer(self, root, boundary):
        command = [sys.executable, "-B", "-m", "dashboard.test_watchlist_crash",
                   "--child", str(root), boundary]
        with subprocess.Popen(command, cwd=market.ROOT, env={"ONEMARKET_ENV": "SIM"},
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                self.assertTrue(select.select([child.stdout], [], [], 15)[0], "checkpoint timeout")
                marker = os.read(child.stdout.fileno(), 1)
                if marker == b"!" and boundary != "lost-reply":
                    # The writer has published no reply and still owns the directory.
                    with self.assertRaises(BlockingIOError), WatchlistStore(root):
                        self.fail("admitted a second writer")
            finally:
                if child.poll() is None:
                    child.kill()
                out, err = child.communicate(timeout=5)
            self.assertEqual((marker, out, child.returncode), (b"!", b"", -signal.SIGKILL), err)

    def expected(self, n):
        # Construct the exact checkpoint independently of the writer's accumulator.
        client = ReplayClient(self.api.respond)
        snapshot = client.quotes(SYMBOLS, at=n)
        bars = {s: client.candles(s, at=n)["candles"] for s in SYMBOLS}
        record = dict(schema="onemarket.sim.watchlist.v1", tape_sha256=markets_page.TAPE_SHA256,
                      snapshot=snapshot, candles_sha256=sha256(developer_api.encode(bars)).hexdigest())
        return developer_api.encode(record), dict(snapshot=snapshot, candles=bars)

    def test_resume_last_complete_page_after_process_death(self):
        final, view = self.expected(END)
        prepared, _ = self.expected(719)
        for boundary, visible in (("partial", 669), ("file-sync", 669), ("replace", 719),
                                  ("directory-sync", 719), ("lost-reply", 720)):
            with self.subTest(boundary=boundary), TemporaryDirectory() as folder:
                parent = Path(folder).resolve()
                (parent / "tape.json").write_bytes(developer_api.encode(self.tape))
                root = parent / "reader"
                watchlist.resume(ReplayClient(self.api.respond), self.tape, root, SYMBOLS, 0, AFTER)
                self.stop_writer(root, boundary)

                pointer = root / "watchlist.json"
                self.assertEqual(pointer.read_bytes(), self.expected(visible)[0])
                pending = {p: p.read_bytes() for p in root.glob(".watchlist-*")}
                staged = {"partial": [prepared[:17]], "file-sync": [prepared]}
                self.assertEqual(list(pending.values()), staged.get(boundary, []))

                delivered = []

                def respond(path):
                    status, body = self.api.respond(path)
                    delivered.extend(row["sequence"] for row in body.get("updates", []))
                    return status, body

                # The caller knows only its original floor, even if 720 committed.
                recovered = watchlist.resume(ReplayClient(respond), self.tape, root, SYMBOLS, AFTER, END)
                self.assertEqual(delivered, list(range(visible + 1, END + 1)))
                self.assertEqual(recovered, view)
                self.assertEqual(pointer.read_bytes(), final)
                self.assertEqual({p: p.read_bytes() for p in root.glob(".watchlist-*")}, pending)


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        _writer(Path(sys.argv[2]), sys.argv[3])
    else:
        unittest.main()
