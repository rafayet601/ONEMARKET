"""Read-only v1 API over the verified five-instrument SIM recording."""
import argparse
from copy import deepcopy
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import parse_qsl

if __package__:
    from . import market, market_stream, markets_page, sandbox_access
    from .read_server import HTTPServer, check_deadline
else:
    import market
    import market_stream
    import markets_page
    import sandbox_access
    from read_server import HTTPServer, check_deadline


HOST = "127.0.0.1"
PORT = 8767
START = 240
END = market_stream.FRAMES
PAGE_SIZE = 50
INTERVALS = {"1m": 1, "5m": 5, "15m": 15}
HERE = Path(__file__).resolve().parent


def _sim():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise ValueError("The developer sandbox requires ONEMARKET_ENV=SIM.")


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


class RequestError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.body = dict(label=market.LABEL, source="SIM", error=code)


def _arguments(target, required, optional=()):
    if len(target) > 512 or not re.fullmatch(r"/v1/[a-z]+\?[A-Za-z0-9=,._&%-]+", target):
        raise RequestError(400, "invalid_query")
    try:
        items = parse_qsl(target.partition("?")[2], strict_parsing=True, keep_blank_values=True,
                          max_num_fields=3, errors="strict")
    except ValueError:
        raise RequestError(400, "invalid_query") from None
    args = dict(items)
    if (len(args) != len(items) or not set(required) <= args.keys()
            or args.keys() - set(required) - set(optional) or not all(args.values())):
        raise RequestError(400, "invalid_query")
    return args


def _number(raw, high):
    if not re.fullmatch("[1-9][0-9]{0,2}", raw) or int(raw) > high:
        raise RequestError(400, "out_of_range")
    return int(raw)


class Replay:
    """The same recording has the same session and cursors on each transport."""
    def __init__(self, tape):
        _sim()
        recording = deepcopy(tape)
        digest = sha256(encode(recording)).hexdigest()
        if digest != markets_page.TAPE_SHA256:
            raise ValueError("Unverified developer recording.")
        self._frames = recording["frames"]
        self._date = recording["date"]
        self._catalog = {s["symbol"]: s for s in recording["symbols"]}
        self._columns = {s: i for i, s in enumerate(self._catalog, 1)}
        self._session = digest[:24]
        # Prepare only after checking the entire recording. Readers share
        # these private indexes. No cursor, quota or response is cached here.
        self._times = tuple(self._time(frame[0]) for frame in self._frames)
        self._totals = {}
        self._bars = {}
        for col in self._columns.values():
            totals = [(0, 0)]
            volume = turnover = 0
            for frame in self._frames:
                price, qty, _ = frame[col]
                volume += qty
                turnover += price * qty
                totals.append((volume, turnover))
            self._totals[col] = tuple(totals)
            for minutes in INTERVALS.values():
                width = minutes * len(market_stream.SECONDS)
                self._bars[col, width] = tuple(
                    self._bar(col, end-width, end, partial=False) for end in range(width, END+1, width))

    @classmethod
    def build(cls):
        _sim()
        return cls(market_stream.project(market.build_market()))

    def _result(self, **data):
        return dict(label=market.LABEL, source="SIM", session=self._session,
                    currency="BDT", price_scale=100, **data)

    def _time(self, second):
        minutes, seconds = divmod(second, 60)
        hours, minute = divmod(minutes, 60)
        return f"{self._date}T{hours:02d}:{minute:02d}:{seconds:02d}+06:00"

    def _position(self, n):
        return dict(sequence=n, event_time=self._times[n-1],
                    received_at=None, health="UNKNOWN")

    def _symbols(self, raw):
        symbols = raw.split(",")
        if (len(symbols) > len(self._catalog) or len(set(symbols)) != len(symbols)
                or not self._catalog.keys() >= set(symbols)):
            raise RequestError(400, "invalid_symbols")
        return symbols

    def _cursor(self, symbols, n):
        # Consistency check for public fixture data, never an authorization token.
        scope = encode(["v1", self._session, symbols, n])
        return f"{n}." + sha256(scope).hexdigest()[:32]

    def _resume(self, args):
        symbols = self._symbols(args["symbols"])
        token = args["cursor"]
        match = re.fullmatch(r"([1-9][0-9]{0,2})\.[a-f0-9]{32}", token)
        if match:
            n = int(match[1])
            if n <= END and token == self._cursor(symbols, n):
                return symbols, n
        raise RequestError(409, "snapshot_required")

    def _quote(self, symbol, n):
        col = self._columns[symbol]
        volume, turnover = self._totals[col][n]
        return dict(symbol=symbol, last_minor=self._frames[n-1][col][0],
                    previous_minor=self._catalog[symbol]["previous"],
                    volume=volume, turnover_minor=turnover)

    def _bar(self, col, first, end, *, partial):
        prices = [row[col][0] for row in self._frames[first:end]]
        totals = self._totals[col]
        return dict(start=self._time(self._frames[first][0] // 60 * 60),
                    open_minor=prices[0], high_minor=max(prices), low_minor=min(prices),
                    close_minor=prices[-1], volume=totals[end][0] - totals[first][0], partial=partial)

    def _candles(self, symbol, interval, n):
        if interval not in INTERVALS:
            raise RequestError(400, "invalid_interval")
        width = INTERVALS[interval] * len(market_stream.SECONDS)
        col = self._columns[symbol]
        complete, partial = divmod(n, width)
        # Values are scalars. Copy each row so caller edits cannot reach
        # another reader, and never use a completed bar for a partial one.
        candles = [bar.copy() for bar in self._bars[col, width][:complete]]
        if partial:
            candles.append(self._bar(col, n-partial, n, partial=True))
        return self._result(**self._position(n), symbol=symbol, interval=interval, candles=candles)

    def _updates(self, symbols, n, limit):
        _sim()
        end = min(n + limit, END)
        updates = []
        for seq in range(n+1, end+1):
            trades = []
            for symbol in symbols:
                price, qty, side = self._frames[seq-1][self._columns[symbol]]
                trades.append(dict(symbol=symbol, price_minor=price, quantity=qty, side=side))
            updates.append(dict(**self._position(seq), trades=trades))
        return self._result(updates=updates, cursor=self._cursor(symbols, end), complete=end == END)

    def stream(self, target):
        """Validate before upgrade. Each message is a resumable one-update page."""
        _sim()
        if target.partition("?")[0] != "/v1/stream":
            raise RequestError(404, "unknown_route")
        symbols, after = self._resume(_arguments(target, ("symbols", "cursor")))
        return (self._updates(symbols, n, 1) for n in range(after, END))

    def get(self, target):
        _sim()
        # The sandbox contract uses /api/v1. Keep the original short replay paths
        # available for the recorded explorer and in-process clients.
        if len(target) > 512:
            raise RequestError(414, "path_too_long")
        if target.startswith("/api/v1/"):
            target = target[4:]
        path = target.partition("?")[0]
        if path == "/v1/instruments":
            if path != target:
                raise RequestError(400, "invalid_query")
            return self._result(instruments=[
                dict(symbol=symbol, name=entry["name"], previous_minor=entry["previous"],
                     tick_minor=market.TICK, lot_size=market.LOT)
                for symbol, entry in self._catalog.items()])
        if path == "/v1/quotes":
            args = _arguments(target, ("symbols",), ("at",))
            symbols = self._symbols(args["symbols"])
            n = _number(args.get("at", str(START)), END)
            return self._result(**self._position(n), cursor=self._cursor(symbols, n),
                                quotes=[self._quote(symbol, n) for symbol in symbols])
        if path == "/v1/candles":
            args = _arguments(target, ("symbol", "interval"), ("at",))
            if len(self._symbols(args["symbol"])) != 1:
                raise RequestError(400, "invalid_symbols")
            return self._candles(args["symbol"], args["interval"], _number(args.get("at", str(START)), END))
        if path == "/v1/updates":
            args = _arguments(target, ("symbols", "cursor"), ("limit",))
            return self._updates(*self._resume(args), _number(args.get("limit", str(PAGE_SIZE)), PAGE_SIZE))
        raise RequestError(404, "unknown_route")

    def respond(self, target):
        if os.environ.get("ONEMARKET_ENV") != "SIM":
            return 403, RequestError(403, "sim_required").body
        try:
            return 200, self.get(target)
        except RequestError as exc:
            return exc.status, exc.body


def explorer(api):
    """Freeze real GET results into a browser demo with no fetch or server."""
    _sim()
    paths = ["/v1/instruments"]
    groups = ("NEXA,ORBT", "FLUX,VELA,AXIS")
    for n in (240, 255, 257, END):
        paths.extend(f"/v1/quotes?symbols={symbols}&at={n}" for symbols in groups)
        paths.extend(f"/v1/candles?symbol={symbol}&interval=1m&at={n}" for symbol, *_ in market.ISSUERS)
    examples = {path: api.get(path) for path in paths}
    for symbols in groups:
        cursor = examples[f"/v1/quotes?symbols={symbols}&at=255"]["cursor"]
        recovery = f"/v1/updates?symbols={symbols}&cursor={cursor}&limit=2"
        examples[recovery] = api.get(recovery)
    html = HERE.joinpath("api_explorer.html").read_text()
    for key, content in (("/*__API_JS__*/", HERE.joinpath("api_explorer.js").read_text()),
                         ("__API_DATA__", encode(examples).decode().replace("<", "\\u003c"))):
        if html.count(key) != 1:
            raise ValueError("Invalid API explorer template.")
        html = html.replace(key, content)
    return html.encode()


def handler(api, access=None):
    class Handler(BaseHTTPRequestHandler):
        timeout = 3
        server_version = "OneMarket"
        sys_version = ""

        def log_message(self, *args):
            pass

        def _send(self, status, data, *, retry_after=None):
            body = encode(data)
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("Content-Security-Policy", "default-src 'none'; frame-ancestors 'none'")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            if status == 405:
                self.send_header("Allow", "GET")
            if status == 401:
                self.send_header("WWW-Authenticate", 'Bearer realm="OneMarket SIM"')
            if retry_after is not None:
                self.send_header("Retry-After", str(retry_after))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def send_error(self, code, *args, **kwargs):
            # Disallow the default HTML error page, including request echoes.
            status, reason = (405, "get_only") if code == 501 else (code, "invalid_request")
            self._send(status, RequestError(status, reason).body)

        def do_GET(self):
            authority = f"{HOST}:{self.server.server_port}"
            forbidden = ("Proxy-Authorization", "Cookie", "Upgrade", "Transfer-Encoding",
                         "Content-Length", "Content-Encoding", "Expect")
            if (self.client_address[0] != HOST or self.headers.defects or self.headers.get_all("Host") != [authority]
                    or self.headers.get_all("Origin", []) not in ([], ["http://" + authority])
                    or self.headers.get_all("Sec-Fetch-Site", []) not in ([], ["same-origin"], ["none"])
                    or any(name in self.headers for name in forbidden)
                    or (access is None and "Authorization" in self.headers)
                    or self.request_version != "HTTP/1.1"
                    or self.requestline != f"GET {self.path} HTTP/1.1"):
                self._send(403, RequestError(403, "local_get_required").body)
                return
            check_deadline(self.connection)
            if access is not None:
                try:
                    access.authorize(self.headers.get_all("Authorization", []))
                except sandbox_access.AccessError as exc:
                    self._send(exc.status, RequestError(exc.status, exc.code).body, retry_after=exc.retry_after)
                    return
            self._send(*api.respond(self.path))

    return Handler


def serve(api, port=PORT, *, keyed=False):
    _sim()
    if type(port) is not int or not 1024 <= port <= 65535:
        raise ValueError("Invalid local API port.")
    if keyed and not sys.stderr.isatty():
        raise ValueError("Keyed SIM requires an interactive terminal for the temporary key.")
    access = sandbox_access.Access() if keyed else None
    with HTTPServer((HOST, port), handler(api, access)) as server:
        try:
            if access is not None:
                print("Temporary SIM key (one hour, local use only):", access.issue(), file=sys.stderr, flush=True)
            print(f"Read-only SIM API at http://{HOST}:{port}/v1/instruments", flush=True)
            server.serve_forever()
        finally:
            if access is not None:
                access.revoke()


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    args = parser.add_mutually_exclusive_group(required=True)
    args.add_argument("query", nargs="?", help="A local GET path such as /v1/instruments")
    args.add_argument("--serve", action="store_true", help=f"Serve on {HOST}:{PORT} only")
    args.add_argument("--keyed", action="store_true", help="Require a temporary SIM bearer key on loopback")
    args.add_argument("--explorer", action="store_true", help="Build the offline API explorer")
    options = parser.parse_args()
    try:
        api = Replay.build()
        if options.serve or options.keyed:
            serve(api, keyed=options.keyed)
        elif options.explorer:
            if __package__:
                from . import build
            else:
                import build
            build.OUT.mkdir(exist_ok=True, parents=True)
            print(build.publish("Developer.html", explorer(api)))
        else:
            status, body = api.respond(options.query)
            print(json.dumps(body, indent=2, sort_keys=True))
            return 0 if status == 200 else 1
    except KeyboardInterrupt:
        return 130
    except subprocess.SubprocessError:
        parser.error("Could not verify the SIM controller recording.")
    except (OSError, ValueError, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
