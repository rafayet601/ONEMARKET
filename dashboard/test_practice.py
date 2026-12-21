"""Loopback protocol checks without sockets, plus real local portfolio replay."""
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

if __package__:
    from . import practice
    from .market import build_market
else:
    import practice
    from market import build_market


def market():
    return dict(label="SYNTHETIC_REFERENCE", instruments=[
        dict(id=i, asks=[[1005 + 5*j, 350] for j in range(8)], bids=[[995 - 5*j, 400] for j in range(8)])
        for i in range(123456, 123461)
    ])


def ticket(state, key="test-1", **override):
    result = dict(head=state["head"], key=key, instrument_id=123456,
                  action="BUY", price_ticks=1000, qty_units=10, target_order=0)
    result.update(override)
    return result


class Session(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        environment.start()
        self.addCleanup(environment.stop)
        self.session = practice.Practice(market())
        self.addCleanup(self.session.__exit__, None, None, None)

    def test_seed_fill_remainder_cancel_and_fresh_private_reset(self):
        start = self.session.reset()
        old = Path(self.session._temp.name)
        self.assertEqual((old / "archive").stat().st_mode & 0o777, 0o700)
        self.assertEqual(start["depth"], [{k: item[k] for k in ("bids", "asks")} for item in market()["instruments"]])
        self.assertEqual(start["account"], dict(cash_minor=2500000, held_minor=0, shares=[100]*5, reserved=[0]*5))
        self.assertEqual((start["orders"], start["trades"]), ([], []))
        buy = self.session.order(ticket(start, price_ticks=1005, qty_units=360))
        self.assertEqual(buy["decision"], dict(status="ROUTED", order_id=17, retry=False))
        self.assertEqual(buy["trades"], [dict(id="C-123456-17-1", instrument_id=123456, side="BUY",
                                               price_ticks=1005, qty_units=350)])
        self.assertEqual(buy["account"]["cash_minor"], 2500000 - 1005 * 350)
        self.assertEqual(buy["account"]["held_minor"], 1005 * 10)
        self.assertEqual(buy["account"]["shares"], [450, 100, 100, 100, 100])
        self.assertEqual(buy["orders"][0]["status"], "PARTIAL")
        self.assertEqual(buy["orders"][0]["remaining"], 10)
        self.assertEqual(buy["depth"][0]["bids"][0], [1005, 10])
        self.assertEqual(buy["depth"][0]["asks"][0], [1010, 350])
        cancel = self.session.order(ticket(buy, "stop", action="CANCEL", target_order=17, price_ticks=0, qty_units=0))
        self.assertEqual(cancel["decision"]["status"], "CANCELED")
        self.assertEqual(cancel["orders"][0]["status"], "CANCELED")
        self.assertEqual(cancel["account"]["held_minor"], 0)
        self.assertEqual(cancel["trades"], buy["trades"])
        self.assertEqual(cancel["depth"][0]["bids"][0], [995, 400])
        self.assertEqual(self.session.reset(), start)
        self.assertFalse(old.exists())

    def test_nexa_two_level_fill_and_canceled_residual(self):
        quotes = build_market()
        nexa = quotes["instruments"][0]
        self.assertEqual(nexa["symbol"], "NEXA")
        with practice.Practice(quotes) as session:
            start = session.reset()
            self.assertEqual(start["depth"][0]["asks"][:2], [[12845, 80], [12850, 60]])
            buy = session.order(ticket(start, instrument_id=nexa["id"], price_ticks=12850, qty_units=150))
            cancel = session.order(ticket(buy, "stop", action="CANCEL", target_order=buy["decision"]["order_id"],
                                          instrument_id=nexa["id"], price_ticks=0, qty_units=0))
        self.assertEqual([(f["price_ticks"], f["qty_units"]) for f in buy["trades"]], [(12850, 60), (12845, 80)])
        self.assertEqual(buy["account"]["cash_minor"], 2500000 - 80 * 12845 - 60 * 12850)
        self.assertEqual(buy["account"]["held_minor"], 10 * 12850)
        self.assertEqual(buy["account"]["shares"][0], 240)
        order, = buy["orders"]
        self.assertEqual((order["status"], order["filled_units"], order["remaining"]), ("PARTIAL", 140, 10))
        self.assertEqual(buy["depth"][0]["bids"][0], [12850, 10])
        self.assertEqual(cancel["orders"], [dict(order, remaining=0, status="CANCELED")])
        self.assertEqual(cancel["account"], dict(buy["account"], held_minor=0))
        self.assertEqual(cancel["depth"][0]["bids"], start["depth"][0]["bids"])
        self.assertEqual(cancel["depth"][0]["asks"], start["depth"][0]["asks"][2:])
        self.assertEqual(cancel["trades"], buy["trades"])
        self.assertEqual(cancel["rejections"], [])

    def test_only_fresh_rejected_orders_appear_in_history(self):
        start = self.session.reset()
        self.assertEqual(start["rejections"], [])
        denied = self.session.order(ticket(start, "large", qty_units=100000))
        retry = self.session.order(ticket(denied, "large", qty_units=100000))
        self.assertTrue(retry["decision"]["retry"])
        self.assertEqual(retry["rejections"], denied["rejections"])
        sale = self.session.order(ticket(retry, "short", action="SELL", instrument_id=123457, qty_units=110))
        cancel = self.session.order(ticket(sale, "stop", action="CANCEL", target_order=1, price_ticks=0, qty_units=0))
        self.assertEqual(cancel["decision"]["status"], "NOT_OPEN")
        self.assertEqual(cancel["rejections"], [
            dict(instrument_id=123457, side="SELL", price_ticks=1000, qty_units=110, status="INSUFFICIENT_SHARES"),
            dict(instrument_id=123456, side="BUY", price_ticks=1000, qty_units=100000, status="INSUFFICIENT_CASH"),
        ])
        self.assertEqual(cancel["orders"], [])
        self.assertEqual(cancel["account"], start["account"])
        self.assertEqual(self.session.reset()["rejections"], [])

    def test_replay_conflict_and_cross_instrument_ownership(self):
        start = self.session.reset()
        first = ticket(start)
        placed = self.session.order(first)
        self.assertEqual(placed["account"]["held_minor"], 10000)
        self.assertEqual(placed["orders"][0]["filled_units"], 0)
        self.assertEqual(self.session.order(first), placed)
        with self.assertRaisesRegex(practice.PracticeError, "Stale"):
            self.session.order(dict(first, key="another"))
        retry = self.session.order(ticket(placed))
        self.assertTrue(retry["decision"]["retry"])
        self.assertEqual(retry["orders"], placed["orders"])
        conflict = self.session.order(ticket(retry, qty_units=20))
        self.assertEqual(conflict["decision"]["status"], "CONFLICT")
        other = self.session.order(ticket(conflict, "other", instrument_id=123457, action="SELL"))
        self.assertEqual([(o["instrument_id"], o["order_id"]) for o in other["orders"]], [(123457, 17), (123456, 17)])
        self.assertEqual(other["account"]["reserved"], [0, 10, 0, 0, 0])
        stp = self.session.order(ticket(other, "cross", action="SELL"))
        self.assertEqual(stp["decision"]["status"], "SELF_TRADE")
        foreign = self.session.order(ticket(stp, "cancel", action="CANCEL", target_order=1, price_ticks=0, qty_units=0))
        self.assertEqual(foreign["decision"]["status"], "NOT_OPEN")
        self.assertEqual(foreign["orders"], other["orders"])
        sale = self.session.order(ticket(foreign, "sale", action="SELL", price_ticks=995, instrument_id=123458))
        self.assertEqual(sale["trades"][0]["side"], "SELL")
        self.assertEqual(sale["orders"][0]["status"], "FILLED")
        self.assertEqual(sale["orders"][0]["filled_units"], 10)
        self.assertEqual(sale["account"]["shares"][2], 90)
        for key, side, qty, reason in (("excess-buy", "BUY", 100000, "INSUFFICIENT_CASH"),
                                       ("excess-sale", "SELL", 110, "INSUFFICIENT_SHARES")):
            denied = self.session.order(ticket(sale, key, action=side, qty_units=qty, instrument_id=123460))
            self.assertEqual(denied["decision"]["status"], reason)
            for field in ("account", "orders", "trades", "depth"):
                self.assertEqual(denied[field], sale[field])
            sale = denied

    def test_invalid_ticket_never_invokes_controller(self):
        with patch.object(practice.subprocess, "run") as run:
            for field, value in (("account", "MAKER"), ("automated", True), ("action", "MARKET"), ("action", "CANCEL"),
                                 ("key", "../path"), ("head", "--stream"), ("instrument_id", 0), ("price_ticks", True),
                                 ("target_order", 5), ("qty_units", "10"), ("qty_units", 2**53), ("qty_units", -1)):
                with self.subTest(field=field, value=value), self.assertRaises(practice.PracticeError) as err:
                    self.session.order(dict(ticket({"head": "a"*64}), **{field: value}))
                self.assertEqual(err.exception.status, 400)
            for env in ("", "DEV"):
                with patch.dict(os.environ, ONEMARKET_ENV=env), self.assertRaises(practice.PracticeError):
                    self.session.reset()
            run.assert_not_called()

    def test_ambiguous_commit_only_accepts_the_same_suffix(self):
        first = ticket(self.session.reset())
        real = subprocess.run

        def lose_reply(*args, **kwargs):
            real(*args, **kwargs)
            raise subprocess.TimeoutExpired("sessionctl", kwargs["timeout"])

        with patch.object(practice.subprocess, "run", side_effect=lose_reply):
            with self.assertRaisesRegex(practice.PracticeError, "Receipt unavailable"):
                self.session.order(first)
        with self.assertRaisesRegex(practice.PracticeError, "pending"):
            self.session.order(dict(first, key="different"))
        state = self.session.order(first)
        self.assertEqual(len(state["orders"]), 1)
        self.assertEqual(state["account"]["held_minor"], 10000)
        archive = Path(self.session._temp.name) / "archive"
        self.assertEqual(len(list(archive.glob("*.json"))), 2)
        (archive / "00000002.json").write_bytes(b"{}")
        with self.assertRaisesRegex(practice.PracticeError, "Receipt unavailable"):
            self.session.order(ticket(state, "next"))

    def test_failed_reset_preserves_prior_session(self):
        before = self.session.reset()
        with patch.object(practice.subprocess, "run", return_value=SimpleNamespace(stdout=b'{"head":"bad"}')):
            with self.assertRaisesRegex(practice.PracticeError, "initialize"):
                self.session.reset()
        self.assertEqual(self.session.order(ticket(before))["orders"][0]["status"], "OPEN")


class Streaming(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        environment.start()
        self.addCleanup(environment.stop)

    def assert_reaped(self, process):
        self.assertIsNotNone(process.returncode)
        self.assertTrue(process.stdin.closed)
        self.assertTrue(process.stdout.closed)

    def test_same_worker_and_same_receipts_as_files(self):
        with practice.Practice(market()) as files, practice.Practice(market(), streaming=True) as live:
            start = files.reset()
            self.assertEqual(start, live.reset())
            worker = live._worker.process
            self.assertEqual(worker.args[-2:], [start["head"], "--stream"])
            state = start
            with patch.object(live, "_file_submit", side_effect=AssertionError("unexpected replay")):
                for fields in (dict(key="buy", qty_units=360, price_ticks=1005),
                               dict(key="buy", qty_units=360, price_ticks=1005),
                               dict(key="short", action="SELL", qty_units=500),
                               dict(key="stop", action="CANCEL", target_order=17, price_ticks=0, qty_units=0),
                               dict(key="sale", action="SELL", price_ticks=995)):
                    request = ticket(state, **fields)
                    state = files.order(request)
                    self.assertEqual(live.order(request), state)
                    self.assertIs(live._worker.process, worker)
            self.assertEqual(live.order(request), state)  # Lost HTTP response.
            self.assert_reaped(worker)
            resumed = live._worker.process
            self.assertEqual(resumed.args[-2], state["head"])
            self.assertEqual(live.reset(), start)
            self.assert_reaped(resumed)
            replacement = live._worker.process
        self.assert_reaped(replacement)

    def test_lost_stream_reply_retries_exact_file_and_resumes_at_verified_head(self):
        with practice.Practice(market(), streaming=True) as live:
            initial = live.reset()
            order = ticket(initial)
            worker = live._worker
            submit = worker.submit
            received = []

            def lose_after_commit(previous, wave):
                received.append(submit(previous, wave))
                raise TimeoutError("simulated lost response")

            with patch.object(worker, "submit", side_effect=lose_after_commit), \
                    patch.object(live, "_file_submit", wraps=live._file_submit) as retry:
                recovered = live.order(order)
            self.assert_reaped(worker.process)
            retry.assert_called_once()
            self.assertEqual(retry.call_args.args[1:], (initial["head"], received[0]["record"]["wave"]))
            self.assertEqual(recovered["head"], received[0]["head"])
            self.assertEqual(recovered["account"]["held_minor"], 10000)
            self.assertEqual(len(recovered["orders"]), 1)
            resumed = live._worker.process
            self.assertEqual(resumed.args[-2], recovered["head"])
            next_order = live.order(ticket(recovered, "next"))
            self.assertIs(live._worker.process, resumed)
            self.assertEqual(next_order["account"]["held_minor"], 20000)
            archive = Path(live._temp.name) / "archive"
            self.assertEqual(len(list(archive.glob("*.json"))), 3)

    def test_idle_exit_and_failed_reconnect_keep_pending_order_locked(self):
        with practice.Practice(market(), streaming=True) as live:
            start = live.reset()
            first = ticket(start)
            expired = live._worker.process
            expired.stdin.close()  # Real EOF, without waiting out the CLI's idle limit.
            expired.wait(timeout=5)
            live._reap_idle()
            self.assert_reaped(expired)
            self.assertIsNone(live._worker)
            with patch.object(practice._Worker, "_read", return_value={"ready": "stale"}):
                with self.assertRaisesRegex(practice.PracticeError, "Receipt unavailable"):
                    live.order(first)
            self.assertIsNone(live._worker)
            with self.assertRaisesRegex(practice.PracticeError, "pending"):
                live.order(dict(first, key="not-the-same"))
            state = live.order(first)
            self.assertEqual(state["account"]["held_minor"], 10000)
            self.assertEqual(len(state["orders"]), 1)
            self.assertEqual(live._worker.process.args[-2], state["head"])

    def test_failed_reset_reaps_candidate_without_disturbing_live_session(self):
        with practice.Practice(market(), streaming=True) as live:
            state = live.reset()
            active = live._worker
            candidate = []
            read = practice._Worker._read

            def wrong_head(worker):
                candidate.append(worker.process)
                read(worker)
                return {"ready": "wrong"}

            with patch.object(practice._Worker, "_read", wrong_head):
                with self.assertRaisesRegex(practice.PracticeError, "initialize"):
                    live.reset()
            self.assert_reaped(candidate[0])
            self.assertFalse(Path(candidate[0].args[1]).exists())
            self.assertIs(live._worker, active)
            self.assertEqual(live.order(ticket(state))["orders"][0]["status"], "OPEN")

    def test_read_deadline_includes_missing_newline(self):
        reader, writer = os.pipe()
        with os.fdopen(reader, "rb", buffering=0) as source, os.fdopen(writer, "wb", buffering=0) as sink:
            sink.write(b'{"ready":"GENESIS"}')
            worker = SimpleNamespace(process=SimpleNamespace(stdout=source))
            # Advance past the original deadline after the fragment. Keep the
            # writer open so EOF cannot stand in for a missing delimiter.
            with patch.object(practice.time, "monotonic", side_effect=[0, 1, practice.CONTROLLER_TIMEOUT+1]):
                with self.assertRaisesRegex(TimeoutError, "response timeout"):
                    practice._Worker._read(worker)


class MemorySocket:
    def __init__(self, raw):
        self.input = BytesIO(raw)
        self.sent = bytearray()

    def settimeout(self, timeout):
        self.timeout = timeout

    def makefile(self, *args):
        return self.input

    def sendall(self, data):
        self.sent.extend(data)


class Protocol(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        environment.start()
        self.addCleanup(environment.stop)
        self.session = practice.Practice(market())
        self.addCleanup(self.session.__exit__, None, None, None)
        self.handler = practice._handler(b"<html>SIM</html>", self.session)

    def exchange(self, target="/api/reset", body=b"{}", method="POST", headers=None, extra="", peer="127.0.0.1"):
        fields = {"Host": "127.0.0.1:8765", "Origin": "http://127.0.0.1:8765",
                  "Content-Type": "application/json", "Content-Length": str(len(body))}
        if self.session.session_id and target != "/api/session":
            fields["X-Practice-Session"] = self.session.session_id
            fields["Idempotency-Key"] = practice._request_key(target, json.loads(body))
        fields.update(headers or {})
        raw = f"{method} {target} HTTP/1.1\r\n"
        raw += "".join(f"{k}: {v}\r\n" for k, v in fields.items() if v is not None)
        socket = MemorySocket((raw + extra + "\r\n").encode() + body)
        self.handler(socket, (peer, 31000), SimpleNamespace(server_port=8765))
        self.assertEqual(socket.timeout, 5)
        header, payload = bytes(socket.sent).split(b"\r\n\r\n", 1)
        self.assertNotIn(b"Access-Control-Allow-Origin", header)
        self.assertIn(b"Content-Security-Policy: default-src 'none'", header)
        self.assertIn(b"Cache-Control: no-store", header)
        return int(header.split()[1]), payload

    def test_only_the_prepared_read_only_markets_page_is_exposed(self):
        self.assertEqual(self.exchange("/Markets.html", b"", "GET")[0], 404)
        self.handler = practice._handler(b"Practice", self.session, b"Market replay")
        with patch.object(self.session, "order", side_effect=AssertionError("unexpected practice call")):
            self.assertEqual(self.exchange("/Markets.html", b"", "GET", {"Origin": None}), (200, b"Market replay"))
            self.assertEqual(self.exchange("/Markets.html", b"", "GET", {"Host": "untrusted.test"})[0], 403)
            self.assertEqual(self.exchange("/Markets.html", b"", "GET", peer="192.0.2.1")[0], 403)
            self.assertEqual(self.exchange("/Markets.html", b"", "GET", {"Origin": "https://untrusted.test"})[0], 403)
            self.assertEqual(self.exchange("/Markets.html?symbol=NEXA", b"", "GET")[0], 404)
            self.assertEqual(self.exchange("/Markets.html")[0], 404)

    def test_http_without_a_socket(self):
        self.assertEqual(self.exchange("/", b"", "GET", {"Origin": None}), (200, b"<html>SIM</html>"))
        self.assertEqual(self.exchange("/../Makefile", b"", "GET")[0], 404)
        status, raw = self.exchange()
        self.assertEqual(status, 200)
        order = ticket(json.loads(raw))
        status, raw = self.exchange("/api/order", json.dumps(order).encode())
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["orders"][0]["status"], "OPEN")
        status, raw = self.exchange("/api/order", json.dumps(dict(order, key="different")).encode())
        self.assertEqual(status, 409)
        self.assertIn("error", json.loads(raw))

    def test_closed_request_surface(self):
        with patch.object(practice.subprocess, "run") as run:
            for request, code in (
                (dict(peer="192.0.2.1"), 403), (dict(headers={"Host": "localhost:8765"}), 403),
                (dict(headers={"Origin": None}), 403), (dict(headers={"Origin": "null"}), 403),
                (dict(headers={"Origin": "http://127.0.0.1:9999"}), 403),
                (dict(extra="Host: 127.0.0.1:8765\r\n"), 403), (dict(extra="Content-Length: 2\r\n"), 400),
                (dict(headers={"Transfer-Encoding": "chunked"}), 400), (dict(headers={"Content-Type": "text/plain"}), 415),
                (dict(headers={"Content-Length": "3"}), 400), (dict(headers={"Content-Length": "2049"}), 413),
                (dict(body=b"null"), 400), (dict(body=b'{"x":1,"x":2}'), 400), (dict(body=b'{"extra":0}'), 400),
                (dict(body=b"\xff"), 400), (dict(target="/api/order?cmd=x"), 404),
            ):
                with self.subTest(request=request):
                    self.assertEqual(self.exchange(**request)[0], code)
            run.assert_not_called()

    def test_refresh_preserves_positions_and_stale_reset_cannot_erase_orders(self):
        _, raw = self.exchange()
        first = json.loads(raw)
        _, receipt = self.exchange("/api/order", json.dumps(ticket(first)).encode())
        current = json.loads(receipt)
        self.assertEqual(self.exchange("/api/session"), (200, receipt))
        self.assertEqual(self.exchange("/api/session", b'{"account":"MAKER"}')[0], 400)
        self.assertEqual(self.exchange("/api/reset")[0], 400)
        self.assertEqual(self.exchange("/api/reset", json.dumps({"head": first["head"]}).encode())[0], 409)
        self.assertEqual(self.exchange("/api/session"), (200, receipt))
        code, response = self.exchange("/api/reset", json.dumps({"head": current["head"]}).encode())
        self.assertEqual(code, 200)
        restored = json.loads(response)
        self.assertNotEqual(restored["session_id"], first["session_id"])
        self.assertEqual(restored, dict(first, session_id=restored["session_id"]))

    def test_prior_run_cannot_trade_or_reset_even_at_the_same_opening_hash(self):
        initial = json.loads(self.exchange()[1])
        reset = json.dumps({"head": initial["head"]}).encode()
        current = json.loads(self.exchange(body=reset)[1])
        self.assertEqual(initial["head"], current["head"])
        self.assertRegex(current["session_id"], "^[0-9a-f]{32}$")
        order = json.dumps(ticket(initial)).encode()
        for target, body in (("/api/reset", reset), ("/api/order", order)):
            for value in (None, initial["session_id"]):
                with self.subTest(target=target, old=value):
                    self.assertEqual(self.exchange(target, body, headers={"X-Practice-Session": value})[0], 409)
            extra = f"X-Practice-Session: {current['session_id']}\r\n"
            self.assertEqual(self.exchange(target, body, extra=extra)[0], 409)
        self.assertEqual(json.loads(self.exchange("/api/session")[1]), current)
        self.assertEqual(self.exchange("/api/order", order)[0], 200)

    def test_runner_binds_only_to_loopback(self):
        with patch.object(practice, "HTTPServer") as listener, patch("builtins.print"):
            practice.serve(b"SIM", market(), 8765)
            self.assertEqual(listener.call_args.args[0], ("127.0.0.1", 8765))
            listener.return_value.__enter__.return_value.serve_forever.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
