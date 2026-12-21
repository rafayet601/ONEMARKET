"""Public Python client against the verified recording and local HTTP doubles."""
from copy import deepcopy
from io import BytesIO
import os
import secrets
import subprocess
import sys
from unittest import TestCase
from unittest.mock import Mock, patch

from sdk.python import onemarket as sdk

if __package__:
    from .developer_api import Replay, encode
else:
    from developer_api import Replay, encode


def response(raw, status=200, headers=b""):
    payload = (f"HTTP/1.1 {status} SIM\r\nContent-Type: application/json; charset=utf-8\r\n"
               f"Content-Length: {len(raw)}\r\n").encode() + headers + b"\r\n" + raw
    sock = Mock()
    sock.makefile.return_value = BytesIO(payload)
    reply = sdk.http.HTTPResponse(sock)
    reply.begin()
    return reply


def ephemeral_token():
    return "om_sim_" + secrets.token_hex(32)


class ReplaySDK(TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.api = Replay.build()

    def setUp(self):
        self.transport = Mock(side_effect=self.api.respond)
        self.client = sdk.ReplayClient(self.transport)
        self.symbols = ["ORBT", "NEXA"]

    def test_four_operations_and_split_pages(self):
        self.assertEqual(self.client.instruments(), self.api.get("/api/v1/instruments"))
        for interval in ("1m", "5m", "15m"):
            result = self.client.candles("NEXA", interval, at=257)
            self.assertTrue(result["candles"][-1]["partial"])
            self.assertEqual(result, self.api.get(f"/api/v1/candles?symbol=NEXA&interval={interval}&at=257"))
        quote = self.client.quotes(self.symbols, at=255)
        self.assertEqual(quote, self.api.get("/api/v1/quotes?symbols=ORBT,NEXA&at=255"))
        first = self.client.updates(self.symbols, quote["cursor"], limit=2)
        rows = list(self.client.iter_updates(quote, limit=17))
        self.assertEqual(rows[:2], first["updates"])
        self.assertEqual([r["sequence"] for r in rows], list(range(256, 721)))
        self.assertEqual(rows, list(self.client.iter_updates(quote, limit=50)))
        self.assertTrue(all([t["symbol"] for t in r["trades"]] == self.symbols for r in rows))
        self.assertTrue(all(c.args[0].startswith("/api/v1/") for c in self.transport.call_args_list))
        final = self.client.quotes(self.symbols, at=720)
        self.assertEqual(list(self.client.iter_updates(final)), [])
        self.assertEqual(self.client.updates(self.symbols, final["cursor"])["updates"], [])
        with self.assertRaises(sdk.APIError) as err:
            self.client.updates(self.symbols[::-1], quote["cursor"])
        self.assertEqual((err.exception.status, err.exception.code), (409, "snapshot_required"))

    def test_invalid_arguments_do_not_reach_transport(self):
        for call in (lambda: self.client.quotes(["NEXA", "NEXA"]), lambda: self.client.quotes(["NEXA&at=2"]),
                     lambda: self.client.quotes(self.symbols, at=True), lambda: self.client.candles("NEXA", "2m"),
                     lambda: self.client.updates(self.symbols, "bad/route"), lambda: self.client.instruments(token="x")):
            with self.assertRaises(sdk.ReplayError):
                call()
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaises(sdk.ReplayError):
            self.client.instruments()
        self.transport.assert_not_called()
        with self.assertRaises(sdk.ReplayError):
            sdk.ReplayClient("https://example.invalid")

    def test_standalone_recorded_demo_without_site_packages(self):
        path = "/api/v1/quotes?symbols=NEXA,ORBT&at=255"
        quote = self.api.get(path)
        next_path = f"/api/v1/updates?symbols=NEXA,ORBT&cursor={quote['cursor']}&limit=2"
        examples = {path: quote, next_path: self.api.get(next_path)}
        script = """
import json, runpy, sys
client_type = runpy.run_path(sys.argv[1])["ReplayClient"]
recording = json.load(sys.stdin)
client = client_type(lambda path: (200, recording[path]))
symbols = ["NEXA", "ORBT"]
quote = client.quotes(symbols, at=255)
print([u["sequence"] for u in client.updates(symbols, quote["cursor"], limit=2)["updates"]])
"""
        self.assertEqual(subprocess.check_output(
            [sys.executable, "-I", "-S", "-B", "-c", script, sdk.__file__],
            input=encode(examples), timeout=10, env={"ONEMARKET_ENV": "SIM"}), b"[256, 257]\n")

    @patch.object(sdk.http, "HTTPConnection")
    def test_authentication_and_quota_errors_never_retry(self, connection):
        for status, code, seconds in ((401, "invalid_key", None), (429, "rate_limited", 1),
                                      (429, "rate_limited", 19), (429, "rate_limited", 60)):
            connection.reset_mock()
            raw = encode(dict(source="SIM", label="SYNTHETIC_REFERENCE", error=code))
            headers = (f"Retry-After: {seconds}\r\n" if seconds else 'WWW-Authenticate: Bearer realm="OneMarket SIM"\r\n')
            connection.return_value.getresponse.return_value = response(raw, status, headers.encode())
            with self.assertRaises(sdk.APIError) as denied:
                sdk.ReplayClient().instruments(token=ephemeral_token())
            self.assertEqual((denied.exception.status, denied.exception.code), (status, code))
            self.assertEqual(denied.exception.retry_after, seconds)
            connection.assert_called_once()
        connection.reset_mock()
        stalled = response(raw, 429, b"Retry-After: 4\r\n")
        self.addCleanup(stalled.close)
        stalled.read = Mock(side_effect=TimeoutError())
        connection.return_value.getresponse.return_value = stalled
        with self.assertRaises(sdk.TransportError):
            sdk.ReplayClient().instruments()
        connection.assert_called_once()

    @patch.object(sdk.http, "HTTPConnection")
    def test_retry_after_requires_one_bounded_integer_on_http_only(self, connection):
        body = dict(source="SIM", label="SYNTHETIC_REFERENCE", error="rate_limited")
        with self.assertRaises(sdk.APIError) as denied:
            sdk.ReplayClient(lambda path: (429, body)).instruments()
        self.assertIsNone(denied.exception.retry_after)
        for value in (None, "0", "61", "01", "-1", "2.5", "1\r\nRetry-After: 2", "tomorrow"):
            connection.reset_mock()
            headers = b"" if value is None else f"Retry-After: {value}\r\n".encode()
            reply = response(encode(body), 429, headers)
            self.addCleanup(reply.close)
            connection.return_value.getresponse.return_value = reply
            with self.assertRaises(sdk.ProtocolError):
                sdk.ReplayClient().instruments()
            connection.assert_called_once()

    def test_direct_page_continuity_and_terminal_cursor(self):
        snap = self.client.quotes(self.symbols, at=718)
        final = self.client.quotes(self.symbols, at=720)
        page = self.client.updates(self.symbols, snap["cursor"])
        empty = self.client.updates(self.symbols, final["cursor"])
        skipped = dict(page, updates=page["updates"][1:])
        for cursor, bad in (
            (snap["cursor"], skipped),
            (snap["cursor"], dict(page, cursor=snap["cursor"])),
            (snap["cursor"], dict(page, complete=False)),
            (snap["cursor"], dict(empty, cursor=snap["cursor"])),
            (final["cursor"], dict(empty, complete=False)),
            (final["cursor"], dict(empty, cursor="720."+"0"*32)),
            (final["cursor"], page),
        ):
            with self.assertRaises(sdk.ProtocolError):
                sdk.ReplayClient(lambda path: (200, bad)).updates(self.symbols, cursor)
        with self.assertRaises(sdk.ReplayError):
            self.client.updates(self.symbols, "721."+"f"*32)

    def test_invalid_response_does_not_pin_session(self):
        quote = self.client.quotes(self.symbols, at=719)
        final = self.client.quotes(self.symbols, at=720)
        bad = dict(quote, session="a"*24, cursor=final["cursor"])
        client = sdk.ReplayClient(Mock(side_effect=[(200, bad), (200, quote)]))
        with self.assertRaises(sdk.ProtocolError):
            client.quotes(self.symbols, at=719)
        self.assertEqual(client.quotes(self.symbols, at=719), quote)
        fresh = sdk.ReplayClient(self.api.respond)
        with self.assertRaises(sdk.ProtocolError):
            list(fresh.iter_updates(dict(final, cursor=quote["cursor"])))
        with self.assertRaises(sdk.ProtocolError):
            list(fresh.iter_updates(dict(quote, session="a"*24)))
        self.assertEqual(fresh.quotes(self.symbols, at=719), quote)

    def test_no_partial_delivery_of_invalid_page(self):
        snap = self.client.quotes(self.symbols, at=255)
        good = self.client.updates(self.symbols, snap["cursor"], limit=2)
        for edit in (lambda p: p.update(session="0"*24), lambda p: p.update(complete=True),
                     lambda p: p.update(cursor=snap["cursor"]), lambda p: p.update(updates=[]),
                     lambda p: p["updates"].pop(0), lambda p: p["updates"][1].update(sequence=256),
                     lambda p: p["updates"][1]["trades"].reverse(),
                     lambda p: p["updates"][1]["trades"][0].update(quantity=True)):
            changed = deepcopy(good)
            edit(changed)
            send = Mock(return_value=(200, changed))
            with self.assertRaises(sdk.ProtocolError):
                next(sdk.ReplayClient(send).iter_updates(snap, limit=2))
            send.assert_called_once()

    @patch.object(sdk.http, "HTTPConnection")
    def test_loopback_bounds_and_ephemeral_header(self, connection):
        expected = self.api.get("/api/v1/instruments")
        token = ephemeral_token()
        conn = connection.return_value
        conn.getresponse.side_effect = [TimeoutError(), response(encode(expected)), response(encode(expected))]
        client = sdk.ReplayClient()
        self.assertEqual(client.instruments(token=token), expected)
        self.assertEqual(client.instruments(), expected)
        self.assertEqual(connection.call_count, 3)
        for call in connection.call_args_list:
            self.assertEqual(call.args, ("127.0.0.1", 8767))
            self.assertEqual(call.kwargs, dict(timeout=3))
        first, retry, last = conn.request.call_args_list
        self.assertEqual(first.args, ("GET", "/api/v1/instruments"))
        self.assertEqual(first.kwargs["headers"]["Authorization"], "Bearer " + token)
        self.assertEqual(first, retry)
        self.assertNotIn("Authorization", last.kwargs["headers"])
        self.assertNotIn(token, repr(vars(client)))
        self.assertEqual(conn.close.call_count, 3)
        for bad in ("", token[7:], token[:-1], token+"0", token[:-1]+"A", token+"\r\nOther: value", 1):
            with self.assertRaisesRegex(sdk.ReplayError, "invalid_token"):
                client.instruments(token=bad)
        self.assertEqual(connection.call_count, 3)

    @patch.object(sdk.http, "HTTPConnection")
    def test_http_refusals_are_terminal_and_sanitized(self, connection):
        denied = encode(dict(source="SIM", label="SYNTHETIC_REFERENCE", error="local_get_required"))
        token = ephemeral_token()
        raw = encode(self.api.get("/api/v1/instruments"))
        for reply in (response(denied, 403), response(raw, 302), response(b"{}"*140000),
                      response(raw, headers=b"Content-Length: 2\r\n"), response(raw[:-1]+b',"source":"SIM"}'),
                      response(raw.replace(b'"lot_size":10', b'"lot_size":1e1')), response(b"<private>")):
            self.addCleanup(reply.close)
            connection.reset_mock()
            connection.return_value.getresponse.return_value = reply
            with self.assertRaises(sdk.ReplayError) as err:
                sdk.ReplayClient().instruments(token=token)
            self.assertNotIn(token, str(err.exception))
            self.assertNotIn("private", str(err.exception))
            connection.assert_called_once()
        connection.reset_mock()
        connection.return_value.request.side_effect = TimeoutError(token)
        with self.assertRaises(sdk.TransportError) as err:
            sdk.ReplayClient().instruments()
        self.assertEqual((connection.call_count, str(err.exception)), (2, "unavailable"))
