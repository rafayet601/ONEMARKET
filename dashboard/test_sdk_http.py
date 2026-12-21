"""Real SIM SDK HTTP exchanges over connected socket pairs without a listener."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection
import os
import socket
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from sdk.python.onemarket import APIError, ReplayClient

if __package__:
    from . import developer_api as api
    from .sandbox_access import Access
else:
    import developer_api as api
    from sandbox_access import Access


class SDKHTTP(TestCase):
    @classmethod
    def setUpClass(cls):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        cls.addClassCleanup(env.stop)
        cls.replay = api.Replay.build()

    @contextmanager
    def exchanges(self, access=None):
        handler = api.handler(self.replay, access)
        requests = []

        def serve(peer):
            with peer:
                handler(peer, ("127.0.0.1", 12345), SimpleNamespace(server_port=8767))

        def connect(conn):
            self.assertEqual((conn.host, conn.port, conn.timeout), ("127.0.0.1", 8767, 3))
            conn.sock, peer = socket.socketpair()
            conn.sock.settimeout(conn.timeout)
            requests.append(worker.submit(serve, peer))

        # Only the connection setup changes. Both HTTP parsers, framing, header
        # handling, error translation and pagination run through the public SDK.
        with ThreadPoolExecutor(max_workers=1) as worker, patch.object(HTTPConnection, "connect", connect):
            try:
                yield requests
            finally:
                for request in requests:
                    request.result(timeout=5)

    def refusal(self, status, code, call, *args, **kwargs):
        with self.assertRaises(APIError) as result:
            call(*args, **kwargs)
        error = result.exception
        self.assertEqual(error.retry_after, 60 if status == 429 else None)
        self.assertEqual((error.status, error.code, str(error)), (status, code, code))

    def test_anonymous_snapshot_and_interrupted_replay_to_close(self):
        client = ReplayClient()
        symbols = ["ORBT", "NEXA"]
        with self.exchanges():
            self.refusal(403, "local_get_required", client.instruments, token=Access().issue())
            self.assertEqual(client.instruments(), self.replay.get("/api/v1/instruments"))
            quote = client.quotes(symbols, at=255)
            # Discard the response after the server has sent it. Reuse the
            # last accepted cursor, then reconcile the entire replay at close.
            lost = client.updates(symbols, quote["cursor"], limit=2)
            self.assertEqual([r["sequence"] for r in lost["updates"]], [256, 257])
            self.refusal(409, "snapshot_required", client.updates, symbols[::-1], quote["cursor"])
            rows = list(client.iter_updates(quote, limit=50))
            self.assertEqual(rows[:2], lost["updates"])
            self.assertEqual([r["sequence"] for r in rows], list(range(256, 721)))
            close = client.quotes(symbols, at=720)
            for i, symbol in enumerate(symbols):
                trades = [row["trades"][i] for row in rows]
                before, after = quote["quotes"][i], close["quotes"][i]
                self.assertEqual(before["volume"] + sum(t["quantity"] for t in trades), after["volume"])
                value = sum(t["quantity"] * t["price_minor"] for t in trades)
                self.assertEqual(before["turnover_minor"] + value, after["turnover_minor"])
                bars = client.candles(symbol, "1m", at=720)["candles"]
                self.assertEqual(sum(b["volume"] for b in bars), after["volume"])
                self.assertEqual(bars[-1]["close_minor"], after["last_minor"])

    def test_key_required_for_each_call_including_after_rotation(self):
        access = Access()
        previous = access.issue()
        key = access.issue()
        client = ReplayClient()
        with self.exchanges(access) as requests:
            self.refusal(401, "invalid_key", client.instruments)
            self.refusal(401, "invalid_key", client.instruments, token=previous)
            self.assertEqual(client.instruments(token=key), self.replay.get("/api/v1/instruments"))
            end = client.quotes(["NEXA"], at=718, token=key)
            pages = list(client.iter_updates(end, limit=1, token=key))
            self.assertEqual([r["sequence"] for r in pages], [719, 720])
            self.refusal(401, "invalid_key", client.instruments)
            access.revoke()
            self.refusal(401, "invalid_key", client.instruments, token=key)
            self.assertEqual(len(requests), 8)

    def test_quota_stops_pagination_and_retries_from_last_accepted_cursor(self):
        now = 0
        access = Access(limit=2, monotonic_ns=lambda: now)
        key = access.issue()
        client = ReplayClient()
        symbols = ["NEXA"]
        with self.exchanges(access) as requests:
            quote = client.quotes(symbols, at=717, token=key)
            first = client.updates(symbols, quote["cursor"], limit=1, token=key)
            self.assertEqual(first["updates"][0]["sequence"], 718)
            self.refusal(429, "rate_limited", client.updates, symbols, first["cursor"], token=key)
            self.assertEqual(len(requests), 3)
            now += 60_000_000_000
            rest = client.updates(symbols, first["cursor"], token=key)
            self.assertEqual([r["sequence"] for r in rest["updates"]], [719, 720])
            self.assertTrue(rest["complete"])
            self.assertEqual(rest["cursor"], client.quotes(symbols, at=720, token=key)["cursor"])
            now = 3_600_000_000_000
            self.refusal(401, "invalid_key", client.instruments, token=key)
            self.assertEqual(len(requests), 6)
