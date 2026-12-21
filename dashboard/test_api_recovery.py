"""Black-box replay, interruption and cursor scope checks without a listener."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import os
import unittest
from unittest.mock import patch

if __package__:
    from .api_recovery import Watchlist, demo
    from .developer_api import Replay, RequestError
else:
    from api_recovery import Watchlist, demo
    from developer_api import Replay, RequestError


class Recovery(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.api = Replay.build()

    def test_recovered_tape_and_closing_figures(self):
        out = StringIO()
        with redirect_stdout(out):
            book = demo(self.api)
        self.assertIn("1,710 shares", out.getvalue())
        self.assertIn("frozen at 255", out.getvalue())
        self.assertEqual([q["last_minor"] for q in book.quotes], [12840, 8645, 16745, 5435, 10245])
        for q in book.quotes:
            bars = book.bars[q["symbol"]]
            self.assertEqual(len(bars), 180)
            self.assertFalse(any(bar["partial"] for bar in bars))
            self.assertEqual(sum(bar["volume"] for bar in bars), q["volume"])

    def interrupt(self):
        book = Watchlist(self.api)
        book.advance(self.api, 255)
        missing = book.read(self.api)
        early = book.read(self.api, missing["cursor"])
        self.assertEqual([p["updates"][0]["sequence"] for p in (missing, early)], [256, 257])
        self.assertFalse(book.accept(early))
        return book, missing, early

    def test_late_update_cannot_clear_gap_or_double_count(self):
        book, missing, early = self.interrupt()
        frozen = deepcopy(vars(book))
        for delivery in (early, missing, early):
            self.assertFalse(book.accept(delivery))
            self.assertEqual(vars(book), frozen)
        actual = book.recover(self.api)
        clean = Watchlist(self.api)
        clean.advance(self.api, 257)
        self.assertEqual(vars(actual), vars(clean))
        self.assertFalse(actual.accept(early))
        self.assertEqual(vars(actual), vars(clean))
        self.assertFalse(actual.bars["NEXA"][-2]["partial"])
        self.assertTrue(actual.bars["NEXA"][-1]["partial"])

    def test_conflicting_repeat_and_failed_recovery_preserve_original(self):
        book, missing, early = self.interrupt()
        frozen = deepcopy(vars(book))
        early["updates"][0]["trades"][0]["quantity"] += 10
        with self.assertRaisesRegex(ValueError, "conflicting repeat"):
            book.accept(early)
        # The second catch-up read contradicts the original out-of-order print.
        with patch.object(self.api, "get", side_effect=[missing, early]):
            with self.assertRaisesRegex(ValueError, "disagrees"):
                book.recover(self.api)
        self.assertEqual(vars(book), frozen)
        self.assertEqual(book.recover(self.api).sequence, 257)

    def test_old_cursor_requires_snapshot_on_scope_change(self):
        book, _, _ = self.interrupt()

        def conflict(symbols):
            with self.assertRaises(RequestError) as failure:
                self.api.get(f"/v1/updates?symbols={symbols}&cursor={book.cursor}")
            self.assertEqual(failure.exception.status, 409)
            self.assertEqual(failure.exception.body["error"], "snapshot_required")

        conflict("NEXA")
        conflict(",".join(reversed(book.symbols.split(","))))
        with patch.object(self.api, "_session", "a"*24):
            conflict(book.symbols)
            with self.assertRaises(RequestError):
                book.recover(self.api)
            fresh = Watchlist(self.api)
            fresh.advance(self.api, 256)
            with self.assertRaisesRegex(ValueError, "session changed"):
                book.accept(fresh.last)
        self.assertEqual(book.sequence, 255)
        book.reconcile(self.api)
