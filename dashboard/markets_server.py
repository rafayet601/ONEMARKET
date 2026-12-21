"""An isolated, one-way SYNTHETIC_REFERENCE market replay on IPv4 loopback."""
import argparse
import asyncio
from base64 import b64encode
from contextlib import asynccontextmanager
from functools import partial
from hashlib import sha256
from importlib import metadata
import json
import os
import re
import socket
import sys

from . import developer_api, market, market_stream

HOST = "127.0.0.1"
DEFAULT_PORT = 8766
VERSION = "17.4"
INITIAL = 240
INTERVAL_MS = 250
MAX_LATE_MS = 1000
MAX_CONNECTIONS = 8
MAX_PLAYERS = 4
MAX_MESSAGE = 96 << 10


def _sim():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise ValueError("Markets replay requires ONEMARKET_ENV=SIM.")


def _serve():
    # Check distribution metadata before importing any WebSocket implementation.
    if sys.version_info < (3, 11):
        raise RuntimeError("Markets replay requires Python 3.11 or newer.")
    try:
        installed = metadata.version("websockets")
    except metadata.PackageNotFoundError:
        installed = None
    if installed != VERSION:
        raise RuntimeError(f"Markets replay requires websockets {VERSION} from dashboard/requirements-markets.txt.")
    from websockets.asyncio.server import ServerConnection, serve
    return partial(serve, create_connection=_bounded_connections(ServerConnection))


def _bounded_connections(base):
    """One budget per listener, including HTTP and incomplete upgrades."""
    active = 0

    class BoundedConnection(base):
        admitted = False

        def connection_made(self, transport):
            nonlocal active
            # The upstream callback creates a handshake task. Decide before
            # calling it. These callbacks are synchronous on one event loop.
            if active >= MAX_CONNECTIONS:
                transport.abort()
                return
            active += 1
            try:
                super().connection_made(transport)
                self.admitted = True
            except BaseException:
                active -= 1
                transport.abort()
                raise

        def connection_lost(self, exc):
            nonlocal active
            if self.admitted:
                self.admitted = False
                active -= 1
                super().connection_lost(exc)

    return BoundedConnection


def _now():
    return asyncio.get_running_loop().time()


async def _input_before(incoming, due):
    done, _ = await asyncio.wait([incoming], timeout=max(0, due - _now()))
    return bool(done)


def _cursor(path):
    if path == "/stream":
        return INITIAL
    match = re.fullmatch(r"/stream\?after=([1-9][0-9]{0,2})", path)
    if match and int(match[1]) < market_stream.FRAMES:
        return max(INITIAL, int(match[1]))
    return None


def _policy(html, authority):
    scripts = re.findall(r"<script>(.*?)</script>", html.replace("\r\n", "\n").replace("\r", "\n"), re.S)
    if not scripts:
        raise ValueError("Missing embedded market viewer.")
    hashes = " ".join("'sha256-" + b64encode(sha256(body.encode()).digest()).decode() + "'" for body in scripts)
    return (f"default-src 'none'; script-src {hashes}; style-src 'unsafe-inline'; "
            f"connect-src ws://{authority}/stream; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


class _Viewer:
    def __init__(self, port, tape, page):
        _sim()
        self.authority = f"{HOST}:{port}"
        self.origin = "http://" + self.authority
        self.tape = tape
        self.api = developer_api.Replay(tape)
        self.page = page.decode("utf-8")
        self.policy = _policy(self.page, self.authority)
        self.players = 0
        self.overruns = 0

    def request(self, conn, request):
        headers = request.headers

        def reply(status, text):
            response = conn.respond(status, text)
            fields = response.headers
            if status == 200:
                # websockets.Headers appends on assignment. Replace its default.
                del fields["Content-Type"]
                fields["Content-Type"] = "text/html; charset=utf-8"
            fields["Content-Security-Policy"] = self.policy
            fields["Cache-Control"] = "no-store"
            fields["X-Content-Type-Options"] = "nosniff"
            fields["Referrer-Policy"] = "no-referrer"
            fields["Cross-Origin-Resource-Policy"] = "same-origin"
            return response

        if (os.environ.get("ONEMARKET_ENV") != "SIM" or request.method != "GET" or request.protocol != "HTTP/1.1"
                or headers.get_all("Host") != [self.authority]
                or any(key in headers for key in ("Authorization", "Proxy-Authorization", "Cookie",
                                                 "Content-Length", "Transfer-Encoding", "Sec-WebSocket-Protocol"))):
            return reply(403, "Request refused.")
        origins = headers.get_all("Origin")
        upgrades = headers.get_all("Upgrade")
        if request.path == "/":
            if (origins not in ([], [self.origin]) or upgrades or "Sec-WebSocket-Key" in headers
                    or "Sec-WebSocket-Version" in headers):
                return reply(403, "Request refused.")
            return reply(200, self.page)
        try:
            self._messages(request.path)
        except developer_api.RequestError as error:
            return reply(error.status, str(error))
        if origins != [self.origin] or len(upgrades) != 1 or upgrades[0].lower() != "websocket":
            return reply(403, "Stream upgrade refused.")
        if self.players >= MAX_PLAYERS:
            return reply(503, "Replay capacity reached.")
        return None  # The protocol implementation still validates the opening handshake.

    def _messages(self, path):
        if path.partition("?")[0] == "/v1/stream":
            # v1 clients already have their quote snapshot and cursor.
            return None, self.api.stream(path)
        start = _cursor(path)
        if start is None:
            raise developer_api.RequestError(404, "unknown_route")
        return start, (market_stream.tick(self.tape, n) for n in range(start + 1, market_stream.FRAMES + 1))

    async def stream(self, conn):
        _sim()
        try:
            start, messages = self._messages(conn.request.path)
        except developer_api.RequestError:
            await conn.close(1008, "Invalid replay request")
            return
        if self.players >= MAX_PLAYERS:
            await conn.close(1013, "Replay unavailable")
            return
        self.players += 1
        try:
            await self._play(conn, start, messages)
        finally:
            self.players -= 1

    async def _play(self, conn, start, messages):
        interval = INTERVAL_MS / 1000
        epoch = _now()

        async def send(message, due):
            deadline = due + MAX_LATE_MS / 1000
            data = json.dumps(message, sort_keys=True, separators=(",", ":"), allow_nan=False)
            if len(data) > MAX_MESSAGE:
                raise ValueError("Oversized market replay frame.")
            began = _now()
            if began >= deadline:
                raise TimeoutError
            async with asyncio.timeout(deadline - began):
                await conn.send(data)
            # A sender or event loop stalled in synchronous work can return
            # before the timeout callback gets a chance to run.
            if _now() >= deadline:
                raise TimeoutError
            return began

        # A single outstanding receive detects disconnects and forbidden
        # application input. Ping, pong and close are handled by websockets.
        incoming = asyncio.create_task(conn.recv())

        async def stopped(due):
            if not await _input_before(incoming, due):
                return False
            if not incoming.cancelled() and incoming.exception() is None:
                await conn.close(1008, "Read-only replay")
            return True

        try:
            last = epoch
            if start is not None:
                last = await send(market_stream.snapshot(self.tape, start), epoch)
            for index, message in enumerate(messages, 1):
                due = epoch + index * interval
                if await stopped(max(due, last + interval / 2)):
                    return
                last = await send(message, due)
            # A terminal watchlist cursor has no frames. Still check the
            # pending receive, including input buffered during the last send.
            if not await stopped(_now()):
                await conn.close(1000, "Replay complete")
        except TimeoutError:
            self.overruns += 1
            await conn.close(1013, "Replay timed out")
        finally:
            incoming.cancel()
            await asyncio.gather(incoming, return_exceptions=True)


@asynccontextmanager
async def _listen(port):
    _sim()
    if type(port) is not int or not (port == 0 or 1024 <= port <= 65535):
        raise ValueError("Invalid local port.")
    serve = _serve()
    from . import markets_page
    # Generating the tape runs the simulator and reads back the entire
    # session. Keep the loop responsive and finish verification before bind.
    tape = await asyncio.to_thread(lambda: market_stream.project(market.build_market()))
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind((HOST, port))
        bound = listener.getsockname()[1]  # Port zero is reserved for isolated tests.
        viewer = _Viewer(bound, tape, markets_page.render_socket(bound, tape))
        async with serve(viewer.stream, sock=listener, process_request=viewer.request, origins=[viewer.origin],
                         compression=None, server_header=None, open_timeout=4, close_timeout=2,
                         ping_interval=15, ping_timeout=5, max_size=256, max_queue=1,
                         write_limit=32768, backlog=MAX_CONNECTIONS) as server:
            yield viewer.origin, server


async def _run(port):
    async with _listen(port) as (origin, server):
        print(f"Local SIM market replay at {origin}/", flush=True)
        await server.serve_forever()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("--port must be between 1024 and 65535")
    try:
        _sim()
        asyncio.run(_run(args.port))
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, RuntimeError, ImportError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
