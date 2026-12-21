"""Read-only Python 3.9+ client for the five-instrument OneMarket SIM API."""
from hashlib import sha256
from http import client as http
import json
import os
import re
from threading import Lock


_SYMBOLS = ("NEXA", "ORBT", "FLUX", "VELA", "AXIS")
_BASE = "label source session currency price_scale "
_POSITION = "sequence event_time health received_at "
_MAX_BODY = 256 * 1024
_TICK, _LOT, _MAX_QUANTITY = 5, 10, 100000
_MIN_PRICE, _MAX_PRICE = 100, 20000
_ERRORS = {"invalid_request", "invalid_query", "invalid_symbols", "invalid_interval", "out_of_range",
           "sim_required", "local_get_required", "snapshot_required", "unknown_route", "get_only",
           "path_too_long", "invalid_key", "rate_limited"}


class ReplayError(Exception):
    """A stable code and optional HTTP status, without request or response contents."""
    def __init__(self, code, status=None):
        self.code, self.status = code, status
        super().__init__(code)


class APIError(ReplayError):
    """The sandbox refused this request."""
    def __init__(self, code, status, retry_after=None):
        super().__init__(code, status)
        self.retry_after = retry_after


class ProtocolError(ReplayError):
    """The reply cannot safely advance the recording."""


class TransportError(ReplayError):
    """The request could not be completed."""


def _check(ok):
    if not ok:
        raise ProtocolError("invalid_response")


def _shape(row, fields):
    _check(type(row) is dict and row.keys() == set(fields.split()))


def _number(value, maximum=720):
    if type(value) is not int or not 1 <= value <= maximum:
        raise ReplayError("out_of_range")
    return value


def _symbols(values):
    if (type(values) not in (list, tuple) or not 1 <= len(values) <= 5
            or not all(type(s) is str and s in _SYMBOLS for s in values) or len(set(values)) != len(values)):
        raise ReplayError("invalid_symbols")
    return ",".join(values)


def _cursor_sequence(value):
    # Forward a well-formed token unchanged. The server owns refusal status.
    if type(value) is str and re.fullmatch(r"[1-9][0-9]{0,2}[.][a-f0-9]{32}", value):
        n = int(value.partition(".")[0])
        if n <= 720:
            return n
    return None


def _check_cursor(value, session, symbols, sequence):
    # This public binding detects a mixed-up v1 reply. It grants no access.
    scope = json.dumps(["v1", session, symbols, sequence], separators=(",", ":")).encode()
    _check(type(value) is str and value == f"{sequence}." + sha256(scope).hexdigest()[:32])


def _position(row, sequence):
    minute, slot = divmod(sequence-1, 4)
    clock = f"2026-12-12T{10+minute//60:02}:{minute%60:02}:{(1,17,36,56)[slot]:02}+06:00"
    _check(type(row["sequence"]) is int and row["sequence"] == sequence and row["event_time"] == clock
           and row["health"] == "UNKNOWN" and row["received_at"] is None)


def _price(n):
    return type(n) is int and _MIN_PRICE <= n <= _MAX_PRICE and n % _TICK == 0


def _shares(n, frames):
    # The SIM recording contains exactly one execution per symbol per frame.
    return type(n) is int and _LOT * frames <= n <= _MAX_QUANTITY * frames and n % _LOT == 0


def _rows(rows, symbols):
    _check(type(rows) is list and len(rows) == len(symbols))
    _check(all(type(row) is dict and row.get("symbol") == s for row, s in zip(rows, symbols)))


def _watchlist(data, symbols, at):
    _shape(data, _BASE + _POSITION + "quotes cursor")
    _position(data, at)
    _check_cursor(data["cursor"], data["session"], symbols, at)
    _rows(data["quotes"], symbols)
    for q in data["quotes"]:
        _shape(q, "symbol last_minor previous_minor volume turnover_minor")
        last, qty, value = q["last_minor"], q["volume"], q["turnover_minor"]
        _check(_price(last) and _price(q["previous_minor"]) and _shares(qty, at)
               and type(value) is int and value % (_TICK * _LOT) == 0)
        # The last print must account for at least a lot, or all shares
        # the preceding frames could not hold. At frame one the value is exact.
        minimum_last = max(_LOT, qty - (at - 1) * _MAX_QUANTITY)
        rest = qty - minimum_last
        _check(_MIN_PRICE * rest <= value - last * minimum_last <= _MAX_PRICE * rest)
        if at == 2:
            # For two prints we can check every possible lot split exactly.
            # value - last * qty = (first_price - last) * first_quantity.
            delta = value - last * qty
            splits = range(minimum_last, rest + 1, _LOT)
            _check(any(delta % first == 0 and _price(last + delta // first) for first in splits))
        if qty == at * _MAX_QUANTITY:
            # Each trade must be at the maximum size, even at different prices.
            _check(value % (_TICK * _MAX_QUANTITY) == 0)


def _unique(pairs):
    obj = dict(pairs)
    _check(len(obj) == len(pairs))
    return obj


def _reject(_):
    raise ProtocolError("invalid_response")


def _http_get(path, token):
    headers = {"Accept": "application/json", "Connection": "close"}
    if token is not None:
        if type(token) is not str or not re.fullmatch(r"om_sim_[0-9a-f]{64}", token):
            raise ReplayError("invalid_token")
        headers["Authorization"] = "Bearer " + token
    for attempt in range(2):
        conn = http.HTTPConnection("127.0.0.1", 8767, timeout=3)
        response = None
        try:
            conn.request("GET", path, headers=headers)
            response = conn.getresponse()
            length = response.getheader("Content-Length", "")
            _check(re.fullmatch(r"[1-9][0-9]{0,5}", length) and int(length) <= _MAX_BODY
                   and response.getheader("Content-Type", "").lower() in ("application/json", "application/json; charset=utf-8")
                   and response.getheader("Content-Encoding") is None and response.getheader("Transfer-Encoding") is None)
            retry_after = None
            if response.status == 429:
                delay = response.getheader("Retry-After", "")
                _check(re.fullmatch(r"[1-9]|[1-5][0-9]|60", delay))
                retry_after = int(delay)
            raw = response.read(int(length))
            _check(len(raw) == int(length))
            body = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                              parse_float=_reject, parse_constant=_reject)
            return response.status, body, retry_after
        except OSError:
            if attempt or response is not None:
                raise TransportError("unavailable") from None
        except (ValueError, RecursionError, http.HTTPException):
            raise ProtocolError("invalid_response") from None
        finally:
            conn.close()


class ReplayClient:
    """Pass a trusted path -> (status, dict) fixture or omit it for local HTTP."""
    def __init__(self, transport=None):
        if transport is not None and not callable(transport):
            raise ReplayError("invalid_transport")
        self._transport, self._session = transport, None
        self._pin_lock = Lock()

    def _get(self, request, token):
        if os.getenv("ONEMARKET_ENV") != "SIM":
            raise ReplayError("sim_required")
        path = "/api/v1/" + request
        if self._transport is None:
            status, data, retry_after = _http_get(path, token)
        else:
            if token is not None:
                raise ReplayError("invalid_token")
            result = self._transport(path)
            _check(type(result) is tuple and len(result) == 2)
            status, data = result
            retry_after = None
        _check(type(status) is int and type(data) is dict and data.get("label") == "SYNTHETIC_REFERENCE"
               and data.get("source") == "SIM")
        if status != 200:
            _shape(data, "label source error")
            _check(400 <= status <= 599 and type(data["error"]) is str and data["error"] in _ERRORS)
            _check((status == 429) == (data["error"] == "rate_limited"))
            raise APIError(data["error"], status, retry_after)
        self._identity(data)
        return data

    def _identity(self, data):
        session = data.get("session")
        _check(type(session) is str and re.fullmatch("[0-9a-f]{24}", session)
               and data.get("currency") == "BDT" and type(data.get("price_scale")) is int
               and data["price_scale"] == 100)
        with self._pin_lock:
            self._check_session(session)

    def _check_session(self, session):
        if self._session is not None and session != self._session:
            raise ProtocolError("session_changed")

    def _accept(self, data):
        # Another first response may have won while this one was validating.
        # Never hold the lock during I/O or a custom transport callback.
        with self._pin_lock:
            self._check_session(data["session"])
            self._session = data["session"]
        return data

    def instruments(self, *, token=None):
        data = self._get("instruments", token)
        _shape(data, _BASE + "instruments")
        _rows(data["instruments"], _SYMBOLS)
        for item in data["instruments"]:
            _shape(item, "name symbol previous_minor tick_minor lot_size")
            _check(type(item["name"]) is str and item["name"] and _price(item["previous_minor"])
                   and type(item["tick_minor"]) is int and item["tick_minor"] == _TICK and item["lot_size"] == _LOT
                   and type(item["lot_size"]) is int)
        return self._accept(data)

    def quotes(self, symbols, at=240, *, token=None):
        scope = _symbols(symbols)
        data = self._get(f"quotes?symbols={scope}&at={_number(at)}", token)
        _watchlist(data, scope.split(","), at)
        return self._accept(data)

    def candles(self, symbol, interval="1m", at=240, *, token=None):
        if interval not in ("1m", "5m", "15m"):
            raise ReplayError("invalid_interval")
        data = self._get(f"candles?symbol={_symbols([symbol])}&interval={interval}&at={_number(at)}", token)
        _shape(data, _BASE + _POSITION + "symbol interval candles")
        _position(data, at)
        width = int(interval[:-1])*4
        bars = data["candles"]
        _check(data["symbol"] == symbol and data["interval"] == interval
               and type(bars) is list and len(bars) == (at+width-1)//width)
        for i, bar in enumerate(bars):
            _shape(bar, "start open_minor high_minor low_minor close_minor volume partial")
            minute = i*width//4
            count = min(width, at - i*width)
            opening, high, low, close = (bar[k+"_minor"] for k in ("open", "high", "low", "close"))
            _check(bar["start"] == f"2026-12-12T{10+minute//60:02}:{minute%60:02}:00+06:00"
                   and all(map(_price, (opening, high, low, close))) and low <= min(opening, close)
                   and max(opening, close) <= high and _shares(bar["volume"], count)
                   and bar["partial"] is (count < width))
            # Every extreme beyond the endpoints needs another execution.
            interior = int(low < min(opening, close)) + int(high > max(opening, close))
            _check(low == high if count == 1 else interior <= count - 2)
        return self._accept(data)

    def updates(self, symbols, cursor, limit=50, *, token=None):
        with self._pin_lock:
            session = self._session
        return self._page(symbols, cursor, limit, token, session)

    def _page(self, symbols, cursor, limit, token, session):
        after = _cursor_sequence(cursor)
        if after is None:
            raise ReplayError("snapshot_required")
        scope = _symbols(symbols)
        data = self._get(f"updates?symbols={scope}&cursor={cursor}&limit={_number(limit,50)}", token)
        symbols = scope.split(",")
        _shape(data, _BASE + "updates cursor complete")
        if session is not None and data["session"] != session:
            raise ProtocolError("session_changed")
        rows = data["updates"]
        _check(type(rows) is list and len(rows) <= limit)
        end = after + len(rows)
        _check(end <= 720 and data["complete"] is (end == 720))
        _check_cursor(cursor, data["session"], symbols, after)
        _check_cursor(data["cursor"], data["session"], symbols, end)
        _check(rows or (after == 720 and data["cursor"] == cursor))
        for sequence, row in enumerate(rows, after+1):
            _shape(row, _POSITION + "trades")
            _position(row, sequence)
            _rows(row["trades"], symbols)
            for trade in row["trades"]:
                _shape(trade, "symbol price_minor quantity side")
                _check(_price(trade["price_minor"]) and _shares(trade["quantity"], 1)
                       and trade["side"] in ("BUY", "SELL"))
        return self._accept(data)

    def iter_updates(self, snapshot, limit=50, *, token=None):
        """Yield complete, validated pages as individual ordered updates."""
        if os.getenv("ONEMARKET_ENV") != "SIM":
            raise ReplayError("sim_required")
        _number(limit, 50)
        _check(type(snapshot) is dict and type(snapshot.get("quotes")) is list
               and all(type(q) is dict for q in snapshot["quotes"])
               and snapshot.get("label") == "SYNTHETIC_REFERENCE" and snapshot.get("source") == "SIM")
        symbols = [q.get("symbol") for q in snapshot["quotes"]]
        _symbols(symbols)
        at = _number(snapshot.get("sequence"))
        self._identity(snapshot)
        _watchlist(snapshot, symbols, at)
        self._accept(snapshot)
        cursor, session = snapshot["cursor"], snapshot["session"]
        while at < 720:
            page = self._page(symbols, cursor, limit, token, session)
            rows = page["updates"]
            at, cursor = rows[-1]["sequence"], page["cursor"]
            yield from rows


if __name__ == "__main__":
    from dashboard.developer_api import Replay
    client = ReplayClient(Replay.build().respond)
    snapshot = client.quotes(["NEXA", "ORBT"], at=255)
    updates = list(client.iter_updates(snapshot))
    print("SYNTHETIC_REFERENCE", len(updates), "updates", updates[0]["sequence"], "through", updates[-1]["sequence"])
