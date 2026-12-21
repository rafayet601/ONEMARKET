"""Restart the public SIM watchlist client against verified controller fills."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from sdk.python.onemarket import APIError, ReplayClient, ReplayError

if __package__:
    from . import developer_api, market, market_stream, watchlist
else:
    import developer_api
    import market
    import market_stream
    import watchlist


class WatchlistRecovery(TestCase):
    @classmethod
    def setUpClass(cls):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        cls.addClassCleanup(env.stop)
        source = market.build_market()
        cls.items = {s["symbol"]: s for s in source["instruments"]}
        cls.tape = market_stream.project(source)
        cls.api = developer_api.Replay(cls.tape)

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / "reader"
        self.pointer = self.root / "watchlist.json"
        self.symbols = ["NEXA", "AXIS", "FLUX", "VELA", "ORBT"]

    def read(self, after, until, *, send=None):
        # Each invocation starts without any previous client state.
        client = ReplayClient(self.api.respond if send is None else send)
        return watchlist.resume(client, self.tape, self.root, self.symbols, after, until)

    def check_view(self, view, n):
        expected = self.api.get(f"/v1/quotes?symbols={','.join(self.symbols)}&at={n}")
        self.assertEqual(view["snapshot"], expected)
        self.assertEqual(set(view["candles"]), set(self.symbols))
        for quote, symbol in zip(view["snapshot"]["quotes"], self.symbols):
            source = self.items[symbol]
            prints = source["tape"][:n]
            self.assertEqual(quote, dict(
                symbol=symbol, previous_minor=source["previous"], last_minor=prints[-1]["price"],
                volume=sum(t["qty"] for t in prints),
                turnover_minor=sum(t["price"] * t["qty"] for t in prints)))
            # Group the original fills independently of the SDK and API bars.
            bars = []
            for i in range(0, n, 4):
                window = prints[i:i+4]
                prices = [t["price"] for t in window]
                hour, minute = divmod(window[0]["minute"], 60)
                bars.append(dict(start=f"{market.DATE}T{hour:02d}:{minute:02d}:00+06:00",
                                 open_minor=prices[0], high_minor=max(prices), low_minor=min(prices),
                                 close_minor=prices[-1], volume=sum(t["qty"] for t in window),
                                 partial=len(window) != 4))
            self.assertEqual(view["candles"][symbol], bars)

    def test_rebuild_partial_bars_and_retry_even_after_the_last_print(self):
        after = 0
        for target in (1, 255, 256, 257, 719, 720):
            self.check_view(self.read(after, target), target)
            stored = self.pointer.read_bytes()
            replay = Mock(side_effect=self.api.respond)
            self.check_view(self.read(after, target, send=replay), target)
            paths = [c.args[0] for c in replay.call_args_list]
            self.assertTrue(any("/quotes?" in path for path in paths))
            self.assertEqual(sum("/candles?" in path for path in paths), len(self.symbols))
            self.assertFalse(any("/updates?" in path for path in paths))
            self.assertEqual(self.pointer.read_bytes(), stored)
            after = target
        self.check_view(self.read(720, 720), 720)

    def test_full_replay_fits_the_default_quota_without_per_symbol_page_reads(self):
        send = Mock(side_effect=self.api.respond)
        self.check_view(self.read(0, 720, send=send), 720)
        self.assertLessEqual(send.call_count, 60)
        self.assertEqual(sum("/updates?" in c.args[0] for c in send.call_args_list), 15)

    def test_refusal_preserves_only_whole_pages_and_retries_at_the_last_cursor(self):
        self.symbols = ["ORBT"]
        cursors = []

        def busy(path):
            if "/updates?" in path:
                cursors.append(path)
                if len(cursors) == 2:
                    return 429, dict(label="SYNTHETIC_REFERENCE", source="SIM", error="rate_limited")
            return self.api.respond(path)

        with self.assertRaises(APIError) as held:
            self.read(0, 129, send=busy)
        self.assertEqual(held.exception.status, 429)
        self.assertEqual(len(cursors), 2)
        self.check_view(self.read(51, 51), 51)
        retry = Mock(side_effect=self.api.respond)
        self.check_view(self.read(0, 129, send=retry), 129)
        pages = [c.args[0] for c in retry.call_args_list if "/updates?" in c.args[0]]
        self.assertEqual(pages[0], cursors[-1])

    def test_changed_trades_and_missing_or_duplicate_rows_cannot_commit(self):
        self.read(0, 255)
        frozen = self.pointer.read_bytes()

        def change(path):
            status, body = self.api.respond(path)
            if "updates" in body:
                rows = body["updates"]
                self.assertEqual([r["sequence"] for r in rows], [256, 257, 258, 259, 260])
                if fault == "side":
                    trade = rows[2]["trades"][-1]
                    trade["side"] = "SELL" if trade["side"] == "BUY" else "BUY"
                elif fault == "volume":
                    # Shift one lot within a minute between equal-price trades.
                    # The quote, turnover and every candle are unchanged.
                    first, last = (rows[i]["trades"][0] for i in (1, 4))
                    self.assertEqual(first["price_minor"], last["price_minor"])
                    first["quantity"] += 10
                    last["quantity"] -= 10
                elif fault == "missing":
                    del rows[2]
                elif fault == "duplicate":
                    rows[3] = rows[2]
                elif fault == "session":
                    body["session"] = "0"*24
            return status, body

        for fault in ("side", "volume", "missing", "duplicate", "session"):
            with self.subTest(fault=fault), self.assertRaises((ReplayError, ValueError)):
                self.read(255, 260, send=change)
            self.assertEqual(self.pointer.read_bytes(), frozen)
        self.check_view(self.read(255, 260), 260)

    def test_changed_snapshot_or_chart_at_commit_or_terminal_reopen(self):
        self.read(0, 719)

        def changed(path):
            status, body = self.api.respond(path)
            if body.get("sequence") == 720:
                if fault == "quote" and "quotes" in body:
                    body["quotes"][-1]["turnover_minor"] += 50
                if fault == "chart" and body.get("symbol") == self.symbols[-1]:
                    body["candles"][3]["volume"] += 10
                    body["candles"][4]["volume"] -= 10
            return status, body

        for after in (719, 720):
            frozen = self.pointer.read_bytes()
            for fault in ("quote", "chart"):
                with self.subTest(after=after, fault=fault), self.assertRaises((ReplayError, ValueError)):
                    self.read(after, 720, send=changed)
                self.assertEqual(self.pointer.read_bytes(), frozen)
            self.check_view(self.read(after, 720), 720)

    def test_revalidate_the_saved_snapshot_and_each_intermediate_page(self):
        self.read(0, 255)
        frozen = self.pointer.read_bytes()

        def divergent(path):
            if "/updates?" in path:
                pages.append(path)
                if fault == "short":
                    # A valid cursor and contiguous rows cover only 49 of 50.
                    return self.api.respond(path.partition("&limit=")[0] + "&limit=49")
            status, body = self.api.respond(path)
            if "quotes" in body and body["sequence"] == fault:
                body["quotes"][0]["previous_minor"] += 5
            return status, body

        for fault in (255, 305, "short"):
            pages = []
            with self.subTest(fault=fault), self.assertRaises(ValueError):
                self.read(255, 355, send=divergent)
            self.assertEqual(len(pages), 0 if fault == 255 else 1)
            self.assertEqual(self.pointer.read_bytes(), frozen)
        self.check_view(self.read(255, 355), 355)

    def test_changed_scope_rollback_and_rewind_are_refused(self):
        self.symbols = ["VELA", "NEXA"]
        with self.assertRaises(ValueError):
            self.read(1, 255)
        self.assertFalse(self.pointer.exists())
        self.read(0, 255)
        old = self.pointer.read_bytes()
        for symbols in (["NEXA"], ["NEXA", "VELA"], ["VELA", "ORBT"]):
            with patch.object(self, "symbols", symbols), self.assertRaises(ValueError):
                self.read(255, 257)
            self.assertEqual(self.pointer.read_bytes(), old)
        with self.assertRaises(ValueError):
            self.read(0, 254)
        self.assertEqual(self.pointer.read_bytes(), old)
        self.check_view(self.read(255, 257), 257)
        self.pointer.write_bytes(old)
        with self.assertRaises(ValueError):
            self.read(257, 260)
        self.assertEqual(self.pointer.read_bytes(), old)

    def test_reject_modified_or_noncanonical_checkpoint_without_overwriting_it(self):
        view = self.read(0, 1)
        original = self.pointer.read_bytes()
        saved = json.loads(original)
        self.assertEqual(set(saved), {"schema", "tape_sha256", "snapshot", "candles_sha256"})
        self.assertEqual(saved["snapshot"], view["snapshot"])
        bad = [original[:-1], original + b" ", b'{"schema":"unused",' + original[1:]]
        for key in ("tape_sha256", "candles_sha256"):
            bad.append(developer_api.encode(dict(saved, **{key: "f"*64})))
        for field, value in (("sequence", True), ("cursor", "1." + "a"*32)):
            bad.append(developer_api.encode(dict(saved, snapshot=dict(saved["snapshot"], **{field: value}))))
        forged = deepcopy(saved)
        forged["snapshot"]["quotes"][0]["previous_minor"] += 5
        bad.append(developer_api.encode(forged))
        for i, raw in enumerate(bad):
            self.pointer.write_bytes(raw)
            with self.subTest(case=i), self.assertRaises(ValueError):
                self.read(1, 2)
            self.assertEqual(self.pointer.read_bytes(), raw)

    def test_invalid_input_or_unverified_recording_never_reaches_transport(self):
        send = Mock()
        for after, until in ((-1, 255), (True, 2), (0, False), (0, 0), (2, 1), (0, 721)):
            with self.subTest(after=after, until=until), self.assertRaises((ReplayError, ValueError)):
                self.read(after, until, send=send)
        for symbols in ([], ["NEXA", "NEXA"], ["UNKNOWN"], ["NEXA", None], "NEXA"):
            with patch.object(self, "symbols", symbols), self.assertRaises((ReplayError, ValueError)):
                self.read(0, 255, send=send)
        altered = deepcopy(self.tape)
        altered["frames"][-1][1][0] += 5
        with patch.object(self, "tape", altered), self.assertRaises(ValueError):
            self.read(0, 255, send=send)
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaises((ReplayError, ValueError)):
            self.read(0, 255, send=send)
        send.assert_not_called()
        self.assertFalse(self.pointer.exists())
