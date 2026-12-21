"""V1 SIM reply consistency at snapshot, page and restart boundaries."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import os
from threading import Barrier
from unittest import TestCase
from unittest.mock import Mock, patch

from sdk.python.onemarket import APIError, ProtocolError, ReplayClient, ReplayError

if __package__:
    from .developer_api import Replay
else:
    from developer_api import Replay


class SDKIntegrity(TestCase):
    symbols = ("ORBT", "NEXA")

    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.api = Replay.build()

    def setUp(self):
        self.real = ReplayClient(self.api.respond)
        self.snapshot = self.real.quotes(self.symbols, at=255)
        self.page = self.real.updates(self.symbols, self.snapshot["cursor"], limit=2)

    def test_all_positions_and_bar_boundaries(self):
        symbols = tuple(q["symbol"] for q in self.real.instruments()["instruments"])
        for n in range(1, 721):
            snapshot = self.real.quotes(symbols, at=n)
            tail = self.real.updates(symbols, snapshot["cursor"], limit=1)
            self.assertEqual(len(tail["updates"]), int(n != 720))
        for interval in ("1m", "5m", "15m"):
            for n in (1, 2, 3, 4, 5, 19, 20, 21, 59, 60, 61, 719, 720):
                self.assertTrue(self.real.candles("NEXA", interval, at=n)["candles"])

    def test_response_binding_and_input_scope_even_without_a_pinned_session(self):
        other = self.symbols[::-1]
        for symbols in (other, other[:1]):
            before = self.real.quotes(symbols, at=255)["cursor"]
            after = self.real.quotes(symbols, at=257)["cursor"]
            bad = dict(self.snapshot, cursor=before)
            with self.assertRaises(ProtocolError):
                ReplayClient(lambda path: (200, bad)).quotes(self.symbols, at=255)
            with self.assertRaises(ProtocolError):
                ReplayClient(lambda path: (200, self.page)).updates(self.symbols, before)
            bad = dict(self.page, cursor=after)
            with self.assertRaises(ProtocolError):
                next(ReplayClient(lambda path: (200, bad)).iter_updates(self.snapshot))
            with self.assertRaises(APIError) as refusal:
                self.real.updates(self.symbols, before)
            self.assertEqual((refusal.exception.status, refusal.exception.code), (409, "snapshot_required"))

    def test_session_substitution_and_mutated_request_cannot_rebind_a_reply(self):
        changed = dict(self.snapshot, session="0"*24)
        send = Mock(side_effect=[(200, changed), (200, self.snapshot)])
        client = ReplayClient(send)
        with self.assertRaises(ProtocolError):
            client.quotes(self.symbols, at=255)
        self.assertEqual(client.quotes(self.symbols, at=255), self.snapshot)
        requested = list(reversed(self.symbols))

        def substitute(path):
            requested.reverse()
            return 200, self.snapshot

        with self.assertRaises(ProtocolError):
            ReplayClient(substitute).quotes(requested, at=255)

    def test_concurrent_first_replies_cannot_pin_different_sessions(self):
        catalog = self.real.instruments()
        other = dict(catalog, session="0" * 24)
        send = Mock(side_effect=[(200, catalog), (200, other)])
        client = ReplayClient(send)
        accept = client._accept
        ready = Barrier(2, timeout=5)

        def after_validation(data):
            ready.wait()
            return accept(data)

        def request():
            try:
                return client.instruments()["session"]
            except ProtocolError as error:
                return error.code

        with patch.object(client, "_accept", after_validation), ThreadPoolExecutor(2) as pool:
            futures = [pool.submit(request) for _ in range(2)]
            results = [f.result(timeout=10) for f in futures]
        self.assertEqual(results.count("session_changed"), 1)
        send.side_effect = [(200, catalog), (200, other)]
        for response in (catalog, other):
            session = response["session"]
            self.assertEqual(request(), session if session in results else "session_changed")

    def test_terminal_snapshot_validates_and_pins_without_another_request(self):
        final = self.real.quotes(self.symbols, at=720)
        wrong = self.real.quotes(self.symbols[::-1], at=720)
        send = Mock()
        client = ReplayClient(send)
        for bad in (dict(final, cursor=wrong["cursor"]), dict(final, session="0"*24),
                    dict(final, cursor="720." + "0"*32), dict(final, quotes=final["quotes"][::-1])):
            with self.assertRaises(ProtocolError):
                list(client.iter_updates(bad))
        self.assertEqual(list(client.iter_updates(final)), [])
        send.assert_not_called()
        send.return_value = 200, dict(self.real.instruments(), session="0"*24)
        with self.assertRaisesRegex(ProtocolError, "session_changed"):
            client.instruments()

    def test_quote_requires_possible_frame_volume_and_turnover(self):
        def check(at, quantity, value, valid=False):
            snapshot = self.real.quotes(["NEXA"], at=at)
            snapshot["quotes"][0].update(last_minor=10000, volume=quantity, turnover_minor=value)
            client = ReplayClient(lambda path: (200, snapshot))
            if valid:
                self.assertEqual(client.quotes(["NEXA"], at), snapshot)
            else:
                with self.assertRaises(ProtocolError):
                    client.quotes(["NEXA"], at)

        check(1, 10, 100000, True)
        check(1, 10, 100050)
        check(1, 100010, 1000100000)
        check(2, 10, 100000)
        check(2, 20, 200001)
        check(2, 20, 100950)
        check(2, 20, 101000, True)
        check(2, 20, 300000, True)
        check(2, 20, 300050)
        # Below the value of two final lots the first trade must be 20
        # shares. 102.5 is off tick, but both adjacent ticks are valid.
        check(2, 30, 102000, True)
        check(2, 30, 102050)
        check(2, 30, 102100, True)
        check(2, 30, 202050, True)  # Can use a 10-share first trade.
        # Two full-size executions force the final price onto 100,000 shares.
        check(2, 200000, 1010000000, True)
        check(2, 200000, 1009999950)
        check(2, 200000, 1010000050)
        check(2, 200000, 1010500000, True)
        check(2, 200000, 3000000000, True)
        check(2, 200000, 3000000050)

    def test_partial_bars_cannot_claim_extra_prices_or_volume(self):
        for at, changes in ((5, dict(volume=100010)), (5, dict(high_minor=20000)),
                            (6, dict(low_minor=100)), (7, dict(low_minor=100, high_minor=20000)),
                            (8, dict(volume=30))):
            bars = self.real.candles("ORBT", at=at)
            bars["candles"][-1].update(changes)
            with self.subTest(at=at, changes=changes), self.assertRaises(ProtocolError):
                ReplayClient(lambda path: (200, bars)).candles("ORBT", at=at)

    def test_malformed_nested_values_cannot_escape_or_publish_a_partial_page(self):
        for field in ("quantity", "side", "symbol", "price_minor"):
            for value in (True, None, [], {}, "invalid"):
                page = deepcopy(self.page)
                page["updates"][-1]["trades"][-1][field] = value
                client = ReplayClient(lambda path: (200, page))
                with self.subTest(field=field, value=value), self.assertRaises(ProtocolError):
                    next(client.iter_updates(self.snapshot))
        for bad in (dict(self.snapshot, session=[]), dict(self.snapshot, quotes=[None]),
                    dict(self.snapshot, quotes=[{}]), dict(self.snapshot, cursor={})):
            with self.assertRaises(ReplayError):
                next(self.real.iter_updates(bad))
