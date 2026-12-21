"""Restart keyed watchlist clients against one unbound HTTP server in SIM."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from sdk.python.onemarket import APIError, ReplayClient

if __package__:
    from . import developer_api as api, market, market_stream, read_server, sandbox_access, watchlist
else:
    import developer_api as api
    import market
    import market_stream
    import read_server
    import sandbox_access
    import watchlist


SYMBOLS = ["AXIS", "FLUX", "ORBT", "VELA", "NEXA"]
SECOND = 1_000_000_000


def _reader():
    """Only replace the TCP connect step. Send the server its end of each pair."""
    args = json.load(sys.stdin)

    def connect(conn):
        if (conn.host, conn.port) != (api.HOST, api.PORT):
            raise AssertionError("unexpected destination")
        conn.sock, peer = socket.socketpair()
        with peer:
            conn.sock.settimeout(conn.timeout)
            socket.send_fds(channel, [b"!"], [peer.fileno()])

    with socket.socket(fileno=int(sys.argv[1])) as channel, patch.object(HTTPConnection, "connect", connect):
        try:
            result = watchlist.resume(ReplayClient(), args["tape"], Path(args["state"]), SYMBOLS,
                                      args["after"], args["until"], token=args["key"])
        except APIError as exc:
            result = dict(status=exc.status, code=exc.code, retry_after=exc.retry_after)
    print(json.dumps(result))


class KeyedWatchlist(TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.tape = market_stream.project(market.build_market())
        cls.replay = api.Replay(cls.tape)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "reader"
        self.pointer = self.root / "watchlist.json"
        self.now = 0

    def server(self, **kwargs):
        self.access = sandbox_access.Access(monotonic_ns=lambda: self.now, **kwargs)
        self.addCleanup(self.access.revoke)
        self.http = read_server.HTTPServer((api.HOST, api.PORT), api.handler(self.replay, self.access),
                                           bind_and_activate=False)
        self.http.server_port = api.PORT
        self.addCleanup(self.http.server_close)
        self.key = self.access.issue()

    def read(self, after, until, *, before_request=None):
        # The key travels only through a private pipe. The API process, clock
        # and quota stay alive while each reader starts with empty SDK state.
        def dispatch():
            connections = 0
            while True:
                message, fds, _, _ = socket.recv_fds(inbox, 1, 1)
                if not message:
                    return connections
                self.assertEqual((message, len(fds)), (b"!", 1))
                connections += 1
                if before_request:
                    before_request(connections)
                self.http.process_request(socket.socket(fileno=fds[0]), (api.HOST, 12345))

        payload = api.encode(dict(tape=self.tape, state=str(self.root), after=after, until=until, key=self.key))
        inbox, sender = socket.socketpair()
        with inbox, ThreadPoolExecutor(1) as worker, sender:
            inbox.settimeout(15)
            count = worker.submit(dispatch)
            proc = subprocess.run([sys.executable, "-B", "-Werror::ResourceWarning", "-c",
                                   "from dashboard.test_watchlist_http import _reader; _reader()", str(sender.fileno())],
                                  pass_fds=(sender.fileno(),), cwd=market.ROOT, env={"ONEMARKET_ENV": "SIM"},
                                  input=payload, capture_output=True, timeout=15)
        self.requests = count.result()
        self.assertFalse(b"om_sim_" in proc.stdout + proc.stderr)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        self.assertEqual(proc.stderr, b"")
        self.assertEqual(list(self.root.iterdir()), [self.pointer])
        self.assertFalse(b"om_sim_" in self.pointer.read_bytes())
        return json.loads(proc.stdout)

    def snapshot(self, n):
        return self.replay.get(f"/api/v1/quotes?symbols={','.join(SYMBOLS)}&at={n}")

    def check_view(self, result, n):
        self.assertEqual(result["snapshot"], self.snapshot(n))
        self.assertEqual(json.loads(self.pointer.read_bytes())["snapshot"], result["snapshot"])
        self.assertEqual(result["candles"], {s: self.replay.get(
            f"/api/v1/candles?symbol={s}&interval=1m&at={n}")["candles"] for s in SYMBOLS})

    def test_full_session_under_one_key_and_one_quota_window(self):
        self.server()
        result = self.read(0, 720)
        self.check_view(result, 720)
        self.assertEqual(self.requests, 1 + 15 * 2 + len(SYMBOLS))
        self.assertLessEqual(self.requests, sandbox_access.DEFAULT_LIMIT)
        self.assertEqual(sum(len(bars) for bars in result["candles"].values()), 900)
        quotes = result["snapshot"]["quotes"]
        self.assertEqual(sum(q["volume"] for q in quotes), 4_961_260)
        self.assertEqual(sum(q["turnover_minor"] for q in quotes), 52_830_121_600)

    def test_429_during_reconciliation_resumes_from_last_committed_page(self):
        self.server(limit=10)
        # Request 10 returns trades through 251. The quote check at 251 is
        # refused, leaving the inclusive 201 checkpoint as the retry cursor.
        error = self.read(0, 257)
        self.assertEqual(error, dict(status=429, code="rate_limited", retry_after=60))
        self.assertEqual(self.requests, 11)
        retained = self.pointer.read_bytes()
        self.assertEqual(json.loads(retained)["snapshot"], self.snapshot(201))
        self.now = 60 * SECOND - 1
        self.assertEqual(self.read(0, 257), dict(error, retry_after=1))
        self.assertEqual(self.requests, 1)
        self.assertEqual(self.pointer.read_bytes(), retained)
        self.now += 1
        # Exactly enough quota to verify 201, recover two pages and check five
        # candle series. Restarting from frame one would exhaust it again.
        self.check_view(self.read(0, 257), 257)
        self.assertEqual(self.requests, 10)

    def test_rotation_and_expiry_interrupt_then_recover_the_same_range(self):
        self.server()
        for after, until, event in ((0, 257, "rotate"), (257, 720, "expire")):
            replacement = None

            def interrupt(number):
                nonlocal replacement
                if number == 5:
                    if event == "rotate":
                        replacement = self.access.issue()
                    else:
                        self.now += sandbox_access.LIFETIME_SECONDS * SECOND

            denied = dict(status=401, code="invalid_key", retry_after=None)
            self.assertEqual(self.read(after, until, before_request=interrupt), denied)
            self.assertEqual(self.requests, 5)
            retained = self.pointer.read_bytes()
            self.assertEqual(json.loads(retained)["snapshot"], self.snapshot(max(1, after) + 50))
            self.assertEqual(self.read(after, until), denied)
            self.assertEqual(self.requests, 1)
            self.assertEqual(self.pointer.read_bytes(), retained)
            self.key = replacement or self.access.issue()
            self.check_view(self.read(after, until), until)
