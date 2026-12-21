"""Independent v1 checks from the original SIM controller and HTTP byte streams."""
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from http.client import HTTPResponse
from io import StringIO
import json
import os
import socket
import subprocess
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import developer_api as api, market, market_stream
else:
    import developer_api as api
    import market
    import market_stream


class Developer(TestCase):
    @classmethod
    def setUpClass(cls):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        cls.addClassCleanup(env.stop)
        cls.source = market.build_market()
        cls.tape = market_stream.project(cls.source)
        cls.api = api.Replay(cls.tape)

    def test_starts_only_with_the_verified_tape_and_in_sim(self):
        edit = deepcopy(self.tape)
        edit["frames"][0][1][0] += market.TICK
        with self.assertRaisesRegex(ValueError, "Unverified"):
            api.Replay(edit)
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"), patch.object(market, "build_market") as build:
            with self.assertRaisesRegex(ValueError, "requires"):
                api.Replay.build()
            build.assert_not_called()
            with self.assertRaises(ValueError):
                api.serve(self.api)
            self.assertEqual(self.api.respond("/v1/instruments")[0], 403)
            with self.assertRaises(ValueError):
                api.explorer(self.api)
        for port in (80, True, 65536, "8767"):
            with self.assertRaisesRegex(ValueError, "port"):
                api.serve(self.api, port)

    def test_prices_and_every_minute_match_original_receipts(self):
        catalog = self.api.get("/v1/instruments")
        self.assertEqual((catalog["source"], catalog["label"], catalog["price_scale"], catalog["currency"]),
                         ("SIM", "SYNTHETIC_REFERENCE", 100, "BDT"))
        source = self.source["instruments"]
        self.assertEqual([s["symbol"] for s in catalog["instruments"]], [s["symbol"] for s in source])
        self.assertEqual(self.api.get("/v1/quotes?symbols=NEXA")["sequence"], 240)
        for item in source:
            symbol = item["symbol"]
            for n in (1, 239, 240, 255, 257, 719, 720):
                response = self.api.get(f"/v1/quotes?symbols={symbol}&at={n}")
                prints = item["tape"][:n]
                self.assertEqual(response["quotes"], [dict(symbol=symbol,
                    last_minor=prints[-1]["price"], previous_minor=item["previous"],
                    volume=sum(t["qty"] for t in prints), turnover_minor=sum(t["qty"]*t["price"] for t in prints))])
                self.assertIsNone(response["received_at"])
                self.assertEqual(response["health"], "UNKNOWN")
                last = prints[-1]
                hour, minute = divmod(last["minute"], 60)
                self.assertEqual(response["event_time"],
                                 f"{market.DATE}T{hour:02d}:{minute:02d}:{last['second']:02d}+06:00")
            bars = self.api.get(f"/v1/candles?symbol={symbol}&interval=1m&at=720")["candles"]
            self.assertEqual(len(bars), len(item["bars"]))
            self.assertTrue(all(not b["partial"] for b in bars))
            fields = ("open_minor", "high_minor", "low_minor", "close_minor", "volume")
            self.assertEqual([[b[key] for key in fields] for b in bars], [row[1:] for row in item["bars"]])

    def test_stops_at_requested_sequence_even_inside_aggregate_intervals(self):
        for minutes in (1, 5, 15):
            for n in (1, 239, 240, 241, 255, 257, 720):
                result = self.api.get(f"/v1/candles?interval={minutes}m&symbol=NEXA&at={n}")
                last = result["candles"][-1]
                width = 4 * minutes
                trades = self.source["instruments"][0]["tape"][((n-1)//width)*width:n]
                prices = [t["price"] for t in trades]
                self.assertEqual(last["partial"], n % width != 0)
                self.assertEqual((last["open_minor"], last["high_minor"], last["low_minor"], last["close_minor"]),
                                 (prices[0], max(prices), min(prices), prices[-1]))
                self.assertEqual(last["volume"], sum(t["qty"] for t in trades))

    def test_reject_unknown_paths_invalid_queries_and_ambiguous_inputs(self):
        for target in ("/api/order", "/v1/trade", "/v1/stream", "/v2/quotes", "//v1/instruments", "/"):
            self.assertEqual(self.api.respond(target)[0], 404)
        for path in ("quotes", "instruments?", "instruments?at=1", "quotes?symbols=GP", "quotes?symbols=",
                     "quotes?symbols=NEXA,NEXA", "quotes?symbols=ORBT&at=0", "quotes?symbols=NEXA&at=721",
                     "quotes?symbols=NEXA&at=001", "quotes?symbols=NEXA&at=5&at=6", "quotes?symbols=NEXA%00",
                     "quotes?symbols=NEXA&symbols=ORBT", "quotes?symbols=NEXA&at=1.1", "quotes?symbols=%FF",
                     "quotes?symbols=NEXA&at=1&foo=a", "quotes?symbols=NEXA&at=1#bad", "candles?symbol=NEXA",
                     "candles?symbol=AXIS&interval=60", "candles?symbol=NEXA,ORBT&interval=5m",
                     "updates?symbols=NEXA", "updates?symbols=NEXA&cursor=x&at=1"):
            with self.subTest(path=path):
                self.assertEqual(self.api.respond("/v1/"+path)[0], 400)

    def test_exhaustion_and_stream_agree_without_future_ticks(self):
        path = "/v1/quotes?symbols=ORBT%2CNEXA&at=668"
        snap = self.api.get(path)
        query = "?symbols=ORBT,NEXA&cursor=" + snap["cursor"]
        for bad in ("0", "51", "-1", "1.2"):
            self.assertEqual(self.api.respond("/v1/updates" + query + "&limit=" + bad)[0], 400)
        for bad in (query+"a", query.replace("668.", "667."), query.replace("ORBT,NEXA", "NEXA,ORBT")):
            status, reply = self.api.respond("/v1/updates" + bad)
            self.assertEqual((status, reply["error"]), (409, "snapshot_required"))
        first = self.api.get("/v1/updates" + query)
        self.assertFalse(first["complete"])
        self.assertEqual(len(first["updates"]), 50)
        second = self.api.get("/v1/updates?symbols=ORBT,NEXA&cursor=" + first["cursor"])
        self.assertTrue(second["complete"])
        self.assertEqual(len(second["updates"]), 2)
        pages = list(self.api.stream("/v1/stream" + query))
        self.assertEqual([p["updates"][0] for p in pages], first["updates"] + second["updates"])
        self.assertEqual([p["updates"][0]["sequence"] for p in pages], list(range(669, 721)))
        self.assertEqual([t["symbol"] for t in pages[0]["updates"][0]["trades"]], ["ORBT", "NEXA"])
        self.assertEqual(self.api.get("/v1/updates?symbols=ORBT,NEXA&cursor=" + second["cursor"])["updates"], [])
        first["updates"][0]["trades"].clear()
        self.assertTrue(self.api.get("/v1/updates" + query)["updates"][0]["trades"])

    def http(self, path, *, method="GET", extra="", host="127.0.0.1:8767", client=api.HOST, access=None):
        # Exercise Python's real request parsing and response framing without a TCP listener.
        writer, peer = socket.socketpair()
        with writer, peer:
            writer.settimeout(5)
            writer.sendall(f"{method} {path} HTTP/1.1\r\nHost: {host}\r\n{extra}\r\n".encode())
            writer.shutdown(socket.SHUT_WR)
            api.handler(self.api, access)(peer, (client, 12346), SimpleNamespace(server_port=8767))
            with HTTPResponse(writer) as response:
                response.begin()
                self.assertEqual(response.getheader("Cache-Control"), "no-store")
                self.assertIsNone(response.getheader("Access-Control-Allow-Origin"))
                challenge = 'Bearer realm="OneMarket SIM"' if response.status == 401 else None
                self.assertEqual(response.getheader("WWW-Authenticate"), challenge)
                self.assertEqual(response.getheader("Retry-After"), "60" if response.status == 429 else None)
                return response.status, json.loads(response.read())

    def test_http_methods_hosts_origins_and_no_account_access(self):
        path = "/v1/quotes?symbols=NEXA,ORBT&at=255"
        self.assertEqual(self.http(path), self.api.respond(path))
        self.assertEqual(self.http("/api"+path), self.api.respond(path))
        self.assertEqual(self.http("/api/api"+path)[0], 404)
        self.assertEqual(self.http(path, extra="Sec-Fetch-Site: none\r\n")[0], 200)
        self.assertEqual(self.http(path, extra="Origin: http://127.0.0.1:8767\r\nSec-Fetch-Site: same-origin\r\n")[0], 200)
        self.assertEqual(self.http(path, method="POST")[0], 405)
        self.assertEqual(self.http("/api/session")[0], 404)
        self.assertEqual(self.http("/v1/"+"x"*512)[0], 414)
        self.assertEqual(self.http(path, client="192.0.2.1")[0], 403)
        self.assertEqual(self.http(path, host="localhost:8767")[0], 403)
        for extra in ("Origin: null", "Origin: http://127.0.0.1:8765", "Host: 127.0.0.1:8767",
                      "Cookie: demo", "Content-Length: 0", "Transfer-Encoding: chunked", "Upgrade: websocket",
                      "Authorization: demo", "Sec-Fetch-Site: cross-site", "Sec-Fetch-Site: same-site",
                      "Sec-Fetch-Site: same-origin\r\nSec-Fetch-Site: none"):
            self.assertEqual(self.http(path, extra=extra+"\r\n")[0], 403)

    def test_keyed_http_checks_request_then_key_then_quota(self):
        path = "/api/v1/instruments"
        now = 0
        access = api.sandbox_access.Access(limit=1, monotonic_ns=lambda: now)
        auth = "Authorization: Bearer " + access.issue() + "\r\n"
        invalid = (401, api.RequestError(401, "invalid_key").body)
        for extra in ("", "Authorization: Bearer unknown\r\n", auth * 2, auth + "authorization: second\r\n"):
            self.assertEqual(self.http(path, extra=extra, access=access), invalid)
        for header in ("Origin: null", "Cookie: demo", "Proxy-Authorization: demo", "Sec-Fetch-Site: cross-site",
                       "Malformed header\r\nAuthorization: second"):
            self.assertEqual(self.http(path, extra=auth + header + "\r\n", access=access)[0], 403)
        self.assertEqual(self.http(path, extra=auth)[0], 403)
        self.assertEqual(self.http(path, extra=auth, access=access), self.api.respond(path))
        self.assertEqual(self.http(path, extra=auth, access=access),
                         (429, api.RequestError(429, "rate_limited").body))
        self.assertEqual(self.http(path, access=access), invalid)
        now = 60_000_000_000
        self.assertEqual(self.http(path, extra=auth, access=access)[0], 200)
        now = 3_600_000_000_000
        self.assertEqual(self.http(path, extra=auth, access=access), invalid)

    def test_keyed_serve_only_displays_once_after_bind_and_revokes_on_exit(self):
        with patch.object(api, "HTTPServer") as server, patch.object(api.sandbox_access, "Access") as gate:
            with redirect_stderr(StringIO()), self.assertRaisesRegex(ValueError, "interactive"):
                api.serve(self.api, keyed=True)
            server.assert_not_called()
            gate.assert_not_called()
            gate.return_value.issue.return_value = "test-only"
            terminal = StringIO()
            terminal.isatty = lambda: True
            with redirect_stderr(terminal), redirect_stdout(StringIO()) as out:
                server.side_effect = OSError("in use")
                with self.assertRaises(OSError):
                    api.serve(self.api, keyed=True)
                gate.return_value.issue.assert_not_called()
                server.side_effect = None
                server.return_value.__enter__.return_value.serve_forever.side_effect = KeyboardInterrupt()
                with patch("sys.argv", ["developer_api", "--keyed"]), patch.object(api.Replay, "build", return_value=self.api):
                    self.assertEqual(api.main(), 130)
                gate.return_value.issue.assert_called_once_with()
                gate.return_value.revoke.assert_called_once_with()
                self.assertEqual(terminal.getvalue().count("test-only"), 1)
                self.assertNotIn("test-only", out.getvalue())

    def test_cli_defaults_to_no_listener_and_handles_build_failures(self):
        with patch.object(api.Replay, "build", return_value=self.api), patch.object(api, "HTTPServer") as server:
            with patch("sys.argv", ["developer_api", "/v1/instruments"]), redirect_stdout(StringIO()) as output:
                self.assertEqual(api.main(), 0)
                self.assertEqual(json.loads(output.getvalue()), self.api.get("/v1/instruments"))
            with patch("sys.argv", ["developer_api", "/invalid"]), redirect_stdout(StringIO()):
                self.assertEqual(api.main(), 1)
            server.assert_not_called()
        with patch.object(api.Replay, "build", side_effect=subprocess.TimeoutExpired("test", 2)), \
                patch("sys.argv", ["developer_api", "/v1/instruments"]), redirect_stderr(StringIO()) as err:
            with self.assertRaises(SystemExit):
                api.main()
            self.assertNotIn("Traceback", err.getvalue())

    def test_explorer_examples_are_real_requests(self):
        content = api.explorer(self.api)
        self.assertEqual(api.explorer(self.api), content)
        self.assertIn(b"connect-src 'none'", content)
        self.assertNotIn(b"__API_", content)
        raw = content.split(b'id="api-data" type="application/json">')[1].split(b"</script>")[0]
        examples = json.loads(raw)
        self.assertEqual(len(examples), 31)
        for path, example in examples.items():
            self.assertEqual(example, self.api.get(path))
            self.assertEqual(example, self.api.get("/api" + path))
            self.assertEqual(example["source"], "SIM")
            self.assertNotIn("account", example)

    def test_explorer_watchlist_recovery_crosses_one_minute(self):
        content = api.explorer(self.api)
        raw = content.split(b'id="api-data" type="application/json">')[1].split(b"</script>")[0]
        examples = json.loads(raw)
        expected = {
            "NEXA,ORBT": [(719_850, 7_652_007_800), (722_570, 7_680_207_400)],
            "FLUX,VELA,AXIS": [(1_047_250, 11_089_610_650), (1_053_890, 11_160_616_650)],
        }
        for symbols, totals in expected.items():
            with self.subTest(symbols=symbols):
                snapshots = [examples[f"/v1/quotes?symbols={symbols}&at={n}"] for n in (255, 257)]
                before, after = snapshots
                self.assertEqual([(sum(q["volume"] for q in s["quotes"]),
                                   sum(q["turnover_minor"] for q in s["quotes"])) for s in snapshots], totals)
                page = examples[f"/v1/updates?symbols={symbols}&cursor={before['cursor']}&limit=2"]
                self.assertEqual(page["cursor"], after["cursor"])
                self.assertFalse(page["complete"])
                self.assertEqual([u["sequence"] for u in page["updates"]], [256, 257])
                for i, symbol in enumerate(symbols.split(",")):
                    a, b = [u["trades"][i] for u in page["updates"]]
                    self.assertEqual((a["symbol"], b["symbol"]), (symbol, symbol))
                    old, new = [s["quotes"][i] for s in snapshots]
                    self.assertEqual(new["volume"] - old["volume"], a["quantity"] + b["quantity"])
                    self.assertEqual(new["turnover_minor"] - old["turnover_minor"],
                                     sum(t["price_minor"] * t["quantity"] for t in (a, b)))
                    query = f"/v1/candles?symbol={symbol}&interval=1m&at="
                    prior, current = [examples[query + str(n)]["candles"] for n in (255, 257)]
                    self.assertEqual(prior[:-1], current[:-2])
                    self.assertTrue(prior[-1]["partial"])
                    self.assertFalse(current[-2]["partial"])
                    self.assertEqual(current[-2]["volume"], prior[-1]["volume"] + a["quantity"])
                    self.assertTrue(current[-1]["partial"])
                    self.assertEqual(current[-1]["volume"], b["quantity"])
                    self.assertEqual(current[-1]["close_minor"], new["last_minor"])
