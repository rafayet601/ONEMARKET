"""Opt-in SIM acceptance over real IPv4 loopback. A failed bind fails the run."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPResponse
import json
import os
from pathlib import Path
import socket
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from sdk.python import onemarket as sdk
from . import developer_api as api, market, market_stream, sandbox_access, watchlist


SYMBOLS = ("NEXA", "ORBT", "FLUX", "VELA", "AXIS")


@unittest.skipUnless(os.getenv("ONEMARKET_TEST_LOOPBACK") == "1", "requires explicit TCP loopback opt-in")
class ReaderListener(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.getenv("ONEMARKET_ENV") != "SIM":
            raise RuntimeError("ONEMARKET_ENV=SIM required")
        cls.tape = market_stream.project(market.build_market())

    @contextmanager
    def listener(self, *, started=None, interrupt=None):
        replay = api.Replay(self.tape)
        access = sandbox_access.Access()

        class Handler(api.handler(replay, access)):
            def setup(self):
                super().setup()
                if started is not None:
                    started.set()

            def end_headers(self):
                super().end_headers()
                if interrupt is not None and self.path == f"/api/v1/quotes?symbols={','.join(SYMBOLS)}&at=355":
                    # The GET has no body. Hold the server after flushing the
                    # response headers until shutdown interrupts this socket.
                    interrupt.set()
                    self.rfile.read(1)

        try:
            server = api.HTTPServer(("127.0.0.1", 0), Handler)
        except OSError as error:
            raise RuntimeError("SIM API requires permission to bind an ephemeral 127.0.0.1 port") from error
        with server, ThreadPoolExecutor(1) as workers:
            address = server.socket.getsockname()
            self.assertEqual(address, ("127.0.0.1", server.server_port))
            self.assertGreater(server.server_port, 0)

            def local(host, port, *, timeout):
                # Change only the test port. The SDK still opens real TCP
                # connections and sends every header through both HTTP parsers.
                self.assertEqual((host, port), ("127.0.0.1", 8767))
                return HTTPConnection(*address, timeout=timeout)

            loop = workers.submit(server.serve_forever, 0.01)
            try:
                with patch.object(sdk.http, "HTTPConnection", local):
                    yield server, access.issue()
            finally:
                access.revoke()
                server.shutdown()
                loop.result(timeout=5)
        self.assertEqual(server.stats()["active"], 0)
        self.assertEqual(server.stats()["errors"], 0)

    def test_partial_headers_leave_capacity_for_an_authenticated_reader(self):
        started = Event()
        with self.listener(started=started) as (server, key):
            with socket.create_connection(server.server_address, timeout=5) as slow:
                slow.sendall(f"GET /api/v1/instruments HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\n".encode())
                self.assertTrue(started.wait(5), "partial request did not reach the worker")
                catalog = sdk.ReplayClient().instruments(token=key)
                self.assertEqual(tuple(row["symbol"] for row in catalog["instruments"]), SYMBOLS)
                self.assertEqual(server.stats()["peak"], 2)
                slow.sendall(b"\r\n")
                with HTTPResponse(slow) as reply:
                    reply.begin()
                    self.assertEqual(reply.status, 401)
                    self.assertEqual(json.loads(reply.read())["error"], "invalid_key")
        self.assertEqual(server.stats()["completed"], 2)

    def test_restart_during_reconciliation_and_resume_with_new_key(self):
        interrupt = Event()
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve() / "reader"
            pointer = root / "watchlist.json"

            def resume(key, after=255, until=720):
                return watchlist.resume(sdk.ReplayClient(), self.tape, root, SYMBOLS, after, until, token=key)

            def checkpoint():
                raw = pointer.read_bytes()
                self.assertFalse(b"om_sim_" in raw, "retained a temporary key")
                return raw

            with self.listener(interrupt=interrupt) as (first, old):
                self.assertEqual(resume(old, 0, 255)["snapshot"]["sequence"], 255)
                with ThreadPoolExecutor(1) as reader:
                    future = reader.submit(resume, old)
                    self.assertTrue(interrupt.wait(10), "reader did not reach the selected quote")
                    first.shutdown()
                    with self.assertRaises((sdk.ProtocolError, sdk.TransportError)):
                        future.result(timeout=10)
                self.assertEqual(first.stats()["interrupted"], 1)

            retained = checkpoint()
            self.assertEqual(json.loads(retained)["snapshot"]["sequence"], 305)
            with self.listener() as (second, fresh):
                with self.assertRaises(sdk.APIError) as refused:
                    resume(old)
                self.assertEqual((refused.exception.status, refused.exception.code), (401, "invalid_key"))
                self.assertEqual(checkpoint(), retained)
                result = resume(fresh)

            # Old key refusal, saved quote, nine page/quote pairs, five charts.
            self.assertEqual(second.stats()["admitted"], 1 + 1 + 9 * 2 + len(SYMBOLS))
            self.assertEqual(result["snapshot"]["sequence"], 720)
            self.assertEqual(sum(q["volume"] for q in result["snapshot"]["quotes"]), 4_961_260)
            self.assertEqual(sum(map(len, result["candles"].values())), 900)
            self.assertEqual(json.loads(checkpoint())["snapshot"], result["snapshot"])
