"""Opt-in checks for the dedicated synthetic market transport."""
import asyncio
from base64 import b64encode
from contextlib import asynccontextmanager, redirect_stderr
from hashlib import sha256
from http.client import HTTPConnection
from io import StringIO
import json
import os
import socket
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from . import developer_api, market, market_stream, markets_page, markets_server as server
from .api_recovery import Watchlist


class Headers:
    def __init__(self, pairs):
        self.pairs = pairs

    def get_all(self, key):
        return [value for name, value in self.pairs if name.lower() == key.lower()]

    def __contains__(self, key):
        return bool(self.get_all(key))


class Peer:
    """Exercise the callbacks without a listener, network access or WebSocket imports."""
    def __init__(self, path="/stream"):
        self.request = SimpleNamespace(path=path)
        self.messages = []
        self.inbound = asyncio.Queue()
        self.closed = None

    def respond(self, status, text):
        return SimpleNamespace(status_code=status, headers={"Content-Type": "text/plain"}, body=text.encode())

    async def send(self, message):
        self.messages.append(message)

    async def recv(self):
        return await self.inbound.get()

    async def close(self, code, reason):
        self.closed = code


def wire(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False)


class MarketsTransport(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        server._sim()
        cls.market = market.build_market()
        cls.tape = market_stream.project(cls.market)
        cls.page = b"<!doctype html><script>const synthetic=true;</script>"

    def setUp(self):
        self.site = server._Viewer(8766, self.tape, self.page)

    def request(self, path="/", method="GET", headers=(), host="127.0.0.1:8766", protocol="HTTP/1.1"):
        req = SimpleNamespace(path=path, method=method, protocol=protocol,
                              headers=Headers([("Host", host), *headers]))
        return self.site.request(Peer(), req)

    def test_local_page_and_csp(self):
        response = self.request()
        self.assertEqual((response.status_code, response.body), (200, self.page))
        self.assertEqual(response.headers["Content-Type"], "text/html; charset=utf-8")
        self.assertEqual(response.headers["Cache-Control"], "no-store")
        policy = response.headers["Content-Security-Policy"]
        expected = b64encode(sha256(b"const synthetic=true;").digest()).decode()
        self.assertIn(f"script-src 'sha256-{expected}'", policy)
        self.assertIn("connect-src ws://127.0.0.1:8766/stream;", policy)
        self.assertIn("frame-ancestors 'none'", policy)
        self.assertIn("default-src 'none'", policy)
        self.assertNotIn("Access-Control-Allow-Origin", response.headers)
        for path in ("/api/reset", "/api/order", "/practice", "/?after=12", "/index.html", "//", "/style.css"):
            with self.subTest(path=path):
                self.assertEqual(self.request(path).status_code, 404)

    def test_page_is_bound_to_same_origin_and_tape(self):
        page = markets_page.render_socket(8766, self.tape)
        self.site = server._Viewer(8766, self.tape, page)
        response = self.request()
        self.assertEqual(response.body, page)
        html = page.decode()
        script = html.split("<script>", 1)[1].split("</script>", 1)[0]
        checksum = b64encode(sha256(script.encode()).digest()).decode()
        self.assertIn(f"script-src 'sha256-{checksum}'", response.headers["Content-Security-Policy"])
        payload = json.loads(html.split('id="markets-data" type="application/json">')[1].split("</script>")[0])
        self.assertEqual(set(payload), {"mode", "pin", "endpoint"})
        self.assertEqual(payload["pin"]["head"], self.tape["head"])
        self.assertEqual(payload["endpoint"], "ws://127.0.0.1:8766/stream")
        self.assertNotIn(wire(self.tape["frames"]), html)

    def test_cli_accepts_no_external_address_or_input(self):
        for arguments in (["--port", "0"], ["--port", "65536"], ["--host", "0.0.0.0"],
                          ["--url", "unused"], ["--po", "8766"], ["--tape", "unused"]):
            with self.subTest(arguments=arguments), patch("sys.argv", ["markets_server", *arguments]), \
                    redirect_stderr(StringIO()), self.assertRaises(SystemExit) as failure:
                server.main()
            self.assertEqual(failure.exception.code, 2)

    def test_reject_credentials_wrong_host_origin_and_extra_fields(self):
        origin = ("Origin", self.site.origin)
        upgrade = ("Upgrade", "websocket")
        self.assertIsNone(self.request("/stream", headers=[origin, upgrade]))
        for params in (dict(method="POST"), dict(protocol="HTTP/1.0"), dict(host="localhost:8766"),
                       dict(host="127.0.0.1:8767"), dict(host=""), dict(headers=[origin, origin]),
                       dict(headers=[("HOST", self.site.authority)]), dict(headers=[("Origin", "null")]),
                       dict(headers=[("Authorization", "synthetic")]), dict(headers=[("Cookie", "a=b")]),
                       dict(headers=[("Content-Length", "0")]), dict(headers=[upgrade])):
            with self.subTest(params=params):
                self.assertEqual(self.request(**params).status_code, 403)
        for headers in ([origin], [upgrade], [origin, origin, upgrade], [origin, upgrade, upgrade],
                        [origin, upgrade, ("Sec-WebSocket-Protocol", "control")],
                        [origin, upgrade, ("host", self.site.authority)],
                        [("Origin", "http://127.0.0.1:8765"), upgrade], [("Origin", "null"), upgrade]):
            with self.subTest(headers=headers):
                self.assertEqual(self.request("/stream", headers=headers).status_code, 403)

    def test_exact_resume_path(self):
        for n in range(1, 720):
            self.assertEqual(server._cursor(f"/stream?after={n}"), max(n, 240))
        for path in ("/stream/", "/STREAM", "/stream?", "/stream?after=", "/stream?after=0", "/stream?after=720",
                     "/stream?after=1000", "/stream?after=01", "/stream?after=+2", "/stream?after=-1",
                     "/stream?after=%32", "/stream?after=11&after=12", "/stream?after=7#x", "/stream?after=1\n",
                     "/stream?key=value", "/stream?after=١", "http://127.0.0.1:8766/stream"):
            with self.subTest(path=path):
                self.assertIsNone(server._cursor(path))
                self.assertEqual(self.request(path).status_code, 404)

    async def test_sim_and_dependency_gates_before_any_bind(self):
        with patch.object(server.socket, "socket", side_effect=AssertionError("must not bind")), \
                patch.object(market, "build_market", side_effect=AssertionError("must not build tape")):
            for mode in ("DEV", "PROD", ""):
                with patch.dict(os.environ, ONEMARKET_ENV=mode), self.assertRaisesRegex(ValueError, "SIM"):
                    async with server._listen(8766):
                        self.fail("listener started")
            for version in ("15.0.1", "16.0", "17.3", "unverified"):
                with patch.object(server.metadata, "version", return_value=version), self.assertRaisesRegex(
                        RuntimeError, "17.4"):
                    async with server._listen(8766):
                        self.fail("unsupported dependency")
            for port in (-1, 80, 65536, True, "8766"):
                with self.assertRaises(ValueError):
                    async with server._listen(port):
                        self.fail("invalid port")

    async def test_single_verified_tape_and_library_limits(self):
        loop_thread = threading.get_ident()

        def build_tape():
            self.assertNotEqual(threading.get_ident(), loop_thread)
            listener.bind.assert_not_called()
            return self.market

        @asynccontextmanager
        async def fake_serve(handler, **options):
            self.assertIs(options["sock"], listener)
            self.assertEqual(options["origins"], ["http://127.0.0.1:23456"])
            self.assertIsNone(options["compression"])
            self.assertIsNone(options["server_header"])
            for key in ("open_timeout", "close_timeout", "ping_timeout", "max_size", "max_queue", "write_limit"):
                self.assertGreater(options[key], 0)
            self.assertEqual(options["max_queue"], 1)
            for _ in range(2):
                peer = Peer("/stream?after=719")
                await handler(peer)
                self.assertEqual(peer.closed, 1000)
            yield object()

        with patch.object(server, "_serve", return_value=fake_serve), patch.object(server.socket, "socket") as bind, \
                patch.object(market, "build_market", side_effect=build_tape) as build, \
                patch.object(market_stream, "project", wraps=market_stream.project) as project, \
                patch.object(markets_page, "render_socket", return_value=self.page) as render, \
                patch.object(server, "INTERVAL_MS", 0):
            listener = bind.return_value.__enter__.return_value
            listener.getsockname.return_value = ("127.0.0.1", 23456)
            async with server._listen(0) as (origin, _):
                self.assertEqual(origin, "http://127.0.0.1:23456")
            listener.bind.assert_called_once_with(("127.0.0.1", 0))
            build.assert_called_once_with()
            project.assert_called_once_with(self.market)
            render.assert_called_once_with(23456, self.tape)

    async def test_canonical_frames_and_independent_reconnect(self):
        self.assertEqual(server.INTERVAL_MS, 250)
        peers = [Peer(), Peer("/stream?after=1"), Peer("/stream?after=718"), Peer("/stream?after=719")]
        with patch.object(server, "INTERVAL_MS", 0), patch.object(server, "_now", return_value=0):
            await asyncio.gather(*(self.site.stream(peer) for peer in peers))
        for start, peer in zip((240, 240, 718, 719), peers):
            self.assertEqual(peer.closed, 1000)
            self.assertEqual(len(peer.messages), 721-start)
            self.assertEqual(peer.messages[0], wire(market_stream.snapshot(self.tape, start)))
            for n, raw in enumerate(peer.messages[1:], start + 1):
                self.assertEqual(raw, wire(market_stream.tick(self.tape, n)))
        self.assertEqual(self.site.players, 0)

    async def test_early_connection_limit_includes_pending_http_and_upgrades(self):
        # Exercise the actual asyncio transport callbacks without binding a port.
        loop = asyncio.get_running_loop()
        entered = asyncio.Queue()
        left = asyncio.Queue()

        class Protocol(asyncio.Protocol):
            def connection_made(self, transport):
                entered.put_nowait(self)

            def connection_lost(self, exc):
                left.put_nowait(self)

        async def connect(factory):
            local, peer = socket.socketpair()
            self.addCleanup(peer.close)
            self.addCleanup(local.close)
            peer.setblocking(False)
            transport, protocol = await loop.connect_accepted_socket(factory, local)
            self.addCleanup(transport.abort)
            return peer, protocol

        async with asyncio.timeout(3):
            factory = server._bounded_connections(Protocol)
            peers = [await connect(factory) for _ in range(server.MAX_CONNECTIONS)]
            for _, protocol in peers:
                self.assertIs(await entered.get(), protocol)
            for _ in range(3):
                extra, refused = await connect(factory)
                self.assertEqual(await loop.sock_recv(extra, 1), b"")
                self.assertFalse(refused.admitted)
            self.assertTrue(entered.empty())
            self.assertTrue(left.empty())
            # An unrelated server doesn't share slots.
            _, independent = await connect(server._bounded_connections(Protocol))
            self.assertIs(await entered.get(), independent)
            peers[0][0].close()
            self.assertIs(await left.get(), peers[0][1])
            _, replacement = await connect(factory)
            self.assertIs(await entered.get(), replacement)

    def test_failed_connection_start_returns_capacity_once(self):
        class Broken:
            def connection_made(self, transport):
                if not transport.healthy:
                    raise RuntimeError("setup failed")

            def connection_lost(self, exc):
                pass

        stops = []
        transport = SimpleNamespace(healthy=False, abort=lambda: stops.append(True))
        factory = server._bounded_connections(Broken)
        with patch.object(server, "MAX_CONNECTIONS", 1):
            failed = factory()
            with self.assertRaisesRegex(RuntimeError, "setup failed"):
                failed.connection_made(transport)
            transport.healthy = True
            good = factory()
            good.connection_made(transport)
            self.assertTrue(good.admitted)
            failed.connection_lost(None)
            extra = factory()
            extra.connection_made(transport)
            self.assertFalse(extra.admitted)
            self.assertEqual(len(stops), 2)
            good.connection_lost(None)

    async def test_fixed_cadence_bounded_catchup_and_isolated_overrun(self):
        # Simulated send durations in integer milliseconds. Each player has a
        # separate controlled clock so a slow send can overlap healthy sends.
        clocks = {}

        class TimedPeer(Peer):
            def __init__(self, delays, path="/stream?after=715"):
                super().__init__(path)
                self.delays = iter(delays)
                self.begins = []

            async def send(self, message):
                task = asyncio.current_task()
                self.begins.append(clocks[task])
                clocks[task] += next(self.delays, 0)
                await super().send(message)

        async def wait(incoming, due):
            task = asyncio.current_task()
            clocks[task] = max(clocks[task], round(due * 1000))
            done, _ = await asyncio.wait([incoming], timeout=0)
            return bool(done)

        async def run(peer):
            clocks[asyncio.current_task()] = 0
            await self.site.stream(peer)

        cursor = self.site.api.get("/v1/quotes?symbols=NEXA&at=715")["cursor"]
        fast = TimedPeer([75] * 6)
        catching_up = TimedPeer([600])
        slow = TimedPeer([500] * 6)
        api = TimedPeer([75] * 5, f"/v1/stream?symbols=NEXA&cursor={cursor}")
        with patch.object(server, "_now", lambda: clocks[asyncio.current_task()] / 1000), \
                patch.object(server, "_input_before", wait):
            await asyncio.gather(*(run(peer) for peer in (fast, catching_up, slow, api)))
        self.assertEqual(fast.begins, [0, 250, 500, 750, 1000, 1250])
        self.assertEqual(catching_up.begins, [0, 600, 725, 850, 1000, 1250])
        self.assertEqual(api.begins, fast.begins[1:])
        self.assertEqual(catching_up.messages, fast.messages)
        self.assertEqual([fast.closed, catching_up.closed, api.closed], [1000] * 3)
        self.assertEqual(slow.begins, [0, 500, 1000])
        self.assertEqual(slow.messages, fast.messages[:3])
        self.assertEqual((slow.closed, self.site.players, self.site.overruns), (1013, 0, 1))

    async def test_suspended_timer_cannot_publish_expired_frame(self):
        peer = Peer("/stream?after=719")
        now = 0

        async def suspended(incoming, due):
            nonlocal now
            now = due + 1
            return False

        with patch.object(server, "_now", lambda: now), patch.object(server, "_input_before", suspended):
            await self.site.stream(peer)
        self.assertEqual(peer.messages, [wire(market_stream.snapshot(self.tape, 719))])
        self.assertEqual((peer.closed, self.site.players, self.site.overruns), (1013, 0, 1))

    async def test_developer_stream_resumes_at_exact_watchlist_cursor(self):
        headers = [("Origin", self.site.origin), ("Upgrade", "websocket")]
        cursor = self.site.api.get("/v1/quotes?symbols=ORBT,NEXA&at=718")["cursor"]
        query = f"?symbols=ORBT,NEXA&cursor={cursor}"
        path = "/v1/stream" + query
        self.assertIsNone(self.request(path, headers=headers))
        self.assertEqual(self.request(path).status_code, 403)
        self.assertEqual(self.request(path.replace("ORBT,NEXA", "NEXA"), headers=headers).status_code, 409)
        self.assertEqual(self.request(path + "&limit=1", headers=headers).status_code, 400)
        peer = Peer(path)
        with patch.object(server, "INTERVAL_MS", 0):
            await self.site.stream(peer)
        self.assertEqual(peer.closed, 1000)
        page = self.site.api.get("/v1/updates" + query)
        messages = [json.loads(raw) for raw in peer.messages]
        self.assertEqual([message["updates"][0] for message in messages], page["updates"])
        self.assertEqual([message["complete"] for message in messages], [False, True])
        self.assertEqual(messages[-1]["cursor"], page["cursor"])
        final = Peer(path.replace(cursor, page["cursor"]))
        await self.site.stream(final)
        self.assertEqual((final.closed, final.messages), (1000, []))
        terminal = Peer(final.request.path)
        terminal.inbound.put_nowait(b"no client commands")
        await self.site.stream(terminal)
        self.assertEqual((terminal.closed, terminal.messages), (1008, []))
        wrong = Peer(path.replace("ORBT,NEXA", "ORBT"))
        await self.site.stream(wrong)
        self.assertEqual((wrong.closed, wrong.messages), (1008, []))

    async def test_application_input_rejected_and_capacity_released(self):
        class LateInput(Peer):
            async def send(self, message):
                await super().send(message)
                if len(self.messages) == 2:
                    self.inbound.put_nowait("late input")

        late = LateInput("/stream?after=719")
        with patch.object(server, "INTERVAL_MS", 0):
            await self.site.stream(late)
        self.assertEqual((late.closed, len(late.messages), self.site.players), (1008, 2, 0))
        peer = Peer()
        peer.inbound.put_nowait("unexpected")
        await self.site.stream(peer)
        self.assertEqual((peer.closed, len(peer.messages), self.site.players), (1008, 1, 0))
        self.site.players = server.MAX_PLAYERS
        peer = Peer()
        response = self.request("/stream", headers=[("Origin", self.site.origin), ("Upgrade", "websocket")])
        self.assertEqual(response.status_code, 503)
        await self.site.stream(peer)
        self.assertEqual((peer.closed, peer.messages), (1013, []))
        self.site.players = 0
        peer = Peer()
        with patch.object(peer, "send", side_effect=TimeoutError):
            await self.site.stream(peer)
        self.assertEqual((peer.closed, self.site.players), (1013, 0))
        with patch.object(server, "MAX_MESSAGE", 1), self.assertRaisesRegex(ValueError, "Oversized"):
            await self.site.stream(Peer())
        self.assertEqual(self.site.players, 0)

    async def check_gap_reconnect(self, receive):
        """Drop 719 at the consumer, then resume the five-symbol stream from 718."""
        api = self.site.api
        book = Watchlist(api)
        book.advance(api, 717)
        path = f"/v1/stream?symbols={book.symbols}&cursor="
        # Both connections can repeat the same corruption. Calculate the
        # expected pages using only the trusted single-update API cursors.
        expected = []
        cursor = book.cursor
        for _ in range(3):
            expected.append(book.read(api, cursor))
            cursor = expected[-1]["cursor"]
        original = await receive(path + book.cursor)
        self.assertEqual(wire(original), wire(expected), "original stream diverged from replay")
        first, missing, ahead = original
        self.assertTrue(book.accept(first))
        self.assertEqual(book.sequence, 718)
        saved = book.cursor
        for page in (ahead, ahead, missing):
            self.assertFalse(book.accept(page))
            self.assertEqual((book.sequence, book.cursor), (718, saved))
        book.reconcile(api)

        # A fresh connection must supply the exact pages needed by the
        # recovery reader. Never substitute in-process updates for that data.
        resumed = await receive(path + saved)
        self.assertEqual(wire(resumed), wire(expected[1:]), "resumed stream diverged from replay")
        self.assertEqual(resumed, [missing, ahead])
        by_target = {f"/v1/updates?symbols={book.symbols}&cursor={cursor}&limit=1": page
                     for cursor, page in zip((saved, missing["cursor"]), resumed, strict=True)}
        recovered = book.recover(SimpleNamespace(get=by_target.pop))
        self.assertFalse(by_target)
        self.assertEqual(recovered.sequence, 720)
        self.assertFalse(recovered.accept(ahead))
        recovered.reconcile(api)
        self.assertEqual(await receive(path + recovered.cursor), [])

    async def test_gap_reconnect_over_stream_handler(self):
        async def receive(path):
            peer = Peer(path)
            await self.site.stream(peer)
            self.assertEqual((peer.closed, self.site.players), (1000, 0))
            return [json.loads(raw) for raw in peer.messages]

        with patch.object(server, "INTERVAL_MS", 0):
            await self.check_gap_reconnect(receive)

    async def test_reconnect_refuses_corruption_even_when_aggregates_match(self):
        for stream in ("original", "resumed"):
            async def receive(path):
                pages = list(self.site.api.stream(path))
                if pages and (stream == "original" or len(pages) == 2):
                    page = pages[-2]  # 719 on either connection.
                    update, = page["updates"]
                    update["trades"][0]["side"] = "INVALID"
                    update["event_time"] = update["event_time"].replace(":36+", ":37+")
                    page["complete"] = True
                return pages

            with self.subTest(stream=stream), self.assertRaisesRegex(AssertionError, f"{stream} stream diverged"):
                await self.check_gap_reconnect(receive)

    @unittest.skipUnless(os.environ.get("ONEMARKET_TEST_LOOPBACK") == "1", "requires explicit loopback opt-in")
    async def test_developer_http_loopback(self):
        def request(port, key=None):
            client = HTTPConnection(server.HOST, port, timeout=5)
            try:
                headers = {"Authorization": "Bearer " + key} if key else {}
                client.request("GET", "/api/v1/quotes?symbols=ORBT,NEXA&at=255", headers=headers)
                response = client.getresponse()
                return response.status, json.loads(response.read())
            finally:
                client.close()

        expected = self.site.api.respond("/v1/quotes?symbols=ORBT,NEXA&at=255")
        access = developer_api.sandbox_access.Access()
        key = access.issue()
        try:
            for gate, credential, result in (
                (None, None, expected),
                (access, None, (401, developer_api.RequestError(401, "invalid_key").body)),
                (access, key, expected),
            ):
                with developer_api.HTTPServer((server.HOST, 0), developer_api.handler(self.site.api, gate)) as http:
                    http.timeout = 5
                    _, response = await asyncio.gather(asyncio.to_thread(http.handle_request),
                                                       asyncio.to_thread(request, http.server_port, credential))
                    self.assertEqual(response, result)
        finally:
            access.revoke()

    async def check_ingress(self, port, released):
        # An incomplete request must reserve a slot even before HTTP parsing.
        held = []
        with patch.object(server, "MAX_CONNECTIONS", 2):
            try:
                for _ in range(2):
                    reader, writer = await asyncio.open_connection(server.HOST, port)
                    held.append((reader, writer))
                    writer.write(b"GET / HTTP/1.1\r\n")
                    await writer.drain()
                # This must finish before the four-second handshake timeout.
                async with asyncio.timeout(2):
                    extra, refused = await asyncio.open_connection(server.HOST, port)
                    try:
                        self.assertEqual(await extra.read(1), b"")
                    finally:
                        refused.close()
                        await refused.wait_closed()
                for reader, writer in held:
                    writer.write(f"Host: 127.0.0.1:{port}\r\n\r\n".encode())
                    await writer.drain()
                    self.assertTrue((await reader.read()).startswith(b"HTTP/1.1 200 "))
                    writer.close()
                    await writer.wait_closed()
                # Client EOF can arrive before the server releases its slot.
                async with asyncio.timeout(2):
                    for _ in held:
                        await released.get()
                # Exercise re-admission before restoring the larger limit.
                fresh, writer = await asyncio.open_connection(server.HOST, port)
                held.append((fresh, writer))
                writer.write(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
                await writer.drain()
                self.assertTrue((await fresh.read()).startswith(b"HTTP/1.1 200 "))
            finally:
                for _, writer in held:
                    writer.close()
                    await writer.wait_closed()

    @unittest.skipUnless(os.environ.get("ONEMARKET_TEST_LOOPBACK") == "1", "requires explicit loopback opt-in")
    async def test_real_loopback(self):
        server._serve()  # Require the pinned version before importing its client.
        from websockets.asyncio.client import connect
        from websockets.exceptions import ConnectionClosedOK, InvalidStatus

        released = asyncio.Queue()
        bounded_connections = server._bounded_connections

        def observe_release(base):
            class TrackedConnection(bounded_connections(base)):
                def connection_lost(self, exc):
                    admitted = self.admitted
                    super().connection_lost(exc)
                    if admitted:
                        released.put_nowait(None)
            return TrackedConnection

        @asynccontextmanager
        async def observed_listener():
            with patch.object(server, "_bounded_connections", observe_release):
                async with server._listen(0) as listener:
                    yield listener

        async with asyncio.timeout(20), observed_listener() as (origin, _):
            port = int(origin.rsplit(":", 1)[1])
            await self.check_ingress(port, released)
            reader, writer = await asyncio.open_connection(server.HOST, port)
            try:
                writer.write(f"GET / HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
                await writer.drain()
                headers, body = (await reader.read()).split(b"\r\n\r\n", 1)
                self.assertTrue(headers.startswith(b"HTTP/1.1 200 "))
                self.assertEqual(body, markets_page.render_socket(port, self.tape))
            finally:
                writer.close()
                await writer.wait_closed()

            url = f"ws://127.0.0.1:{port}/stream"
            for endpoint, sender, status in ((url, None, 403), (url, "http://127.0.0.1:1", 403),
                                             (url + "?after=720", origin, 404)):
                with self.assertRaises(InvalidStatus) as error:
                    async with connect(endpoint, proxy=None, origin=sender):
                        self.fail("unapproved upgrade")
                self.assertEqual(error.exception.response.status_code, status)
            async with connect(url + "?after=719", proxy=None, origin=origin) as conn:
                self.assertEqual(await conn.recv(), wire(market_stream.snapshot(self.tape, 719)))
                self.assertEqual(await conn.recv(), wire(market_stream.tick(self.tape, 720)))
                with self.assertRaises(ConnectionClosedOK):
                    await conn.recv()
                self.assertEqual(conn.close_code, 1000)
            token = self.site.api.get("/v1/quotes?symbols=NEXA&at=719")["cursor"]
            query = f"?symbols=NEXA&cursor={token}"
            async with connect(f"ws://127.0.0.1:{port}/v1/stream" + query, proxy=None, origin=origin) as conn:
                self.assertEqual(await conn.recv(), wire(self.site.api.get("/v1/updates" + query)))
                with self.assertRaises(ConnectionClosedOK):
                    await conn.recv()
                self.assertEqual(conn.close_code, 1000)

            async def receive(path):
                async with connect(f"ws://127.0.0.1:{port}" + path, proxy=None, origin=origin) as conn:
                    messages = []
                    async for raw in conn:
                        self.assertIsInstance(raw, str)
                        messages.append(json.loads(raw))
                    self.assertEqual(conn.close_code, 1000)
                    return messages

            with self.assertRaises(InvalidStatus) as mismatch:
                await receive(f"/v1/stream?symbols=ORBT&cursor={token}")
            self.assertEqual(mismatch.exception.response.status_code, 409)
            await self.check_gap_reconnect(receive)
