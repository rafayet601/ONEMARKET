"""Trader order history from the real local SIM receipts."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import halt, practice
    from .test_practice import market, ticket
else:
    import halt
    import practice
    from test_practice import market, ticket


def event(kind, sequence, order=17, symbol=123456, **fields):
    return dict(kind=kind, instrument_id=symbol, order_id=order, sequence=sequence, **fields)


class OrderHistory(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def test_partial_amend_sweep_cancel_and_retained_replay(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve() / "desk"
        with practice.Store(root) as store, practice.Practice(market(), streaming=True, store=store) as desk:
            start = desk.start()
            self.assertEqual(start["order_events"], [])
            bid = ticket(start, "partial", price_ticks=1005, qty_units=360)
            partial = desk.order(bid)
            change = ticket(partial, "increase", action="AMEND", side="BUY", target_order=17,
                            price_ticks=1015, qty_units=710)
            swept = desk.order(change)
            cancel = ticket(swept, "stop", action="CANCEL", target_order=19, price_ticks=0, qty_units=0)
            end = desk.order(cancel)
            expected = [event("OPEN", 2), event("FILL", 2, execution_id="C-123456-17-1"),
                        event("AMEND", 3, 19, replaces=17),
                        event("FILL", 3, 19, execution_id="C-123456-19-1"),
                        event("FILL", 3, 19, execution_id="C-123456-19-2"),
                        event("CANCEL", 4, 19)]
            self.assertEqual(partial["order_events"], expected[:2])
            self.assertEqual(swept["order_events"], expected[:-1])
            self.assertEqual(end["order_events"], expected)
            self.assertEqual(end["orders"], [
                dict(instrument_id=123456, key="increase", order_id=19, side="BUY", price_ticks=1015,
                     qty_units=710, filled_units=700, remaining=0, status="CANCELED", replaces=17),
                dict(instrument_id=123456, key="partial", order_id=17, side="BUY", price_ticks=1005,
                     qty_units=360, filled_units=350, remaining=0, status="REPLACED", replaced_by=19)])
            self.assertEqual(end["trades"], [
                dict(instrument_id=123456, id=expected[index]["execution_id"], side="BUY", price_ticks=price,
                     qty_units=350) for index, price in ((4, 1015), (3, 1010), (1, 1005))])
        with practice.Store(root) as store, practice.Practice(market(), store=store) as desk:
            self.assertEqual(desk.start(), end)
            self.assertEqual(desk.order(cancel), end)
            late = desk.submit_http(change)
            self.assertEqual(late.pop("prior_receipt")["sequence"], 3)
            self.assertEqual(late, end)
            self.assertEqual(desk.reset_at(dict(head=end["head"]))["order_events"], [])

    def test_symbol_scoped_ids_retries_refusals_and_terminal_controls(self):
        for control in ("CANCEL_ALL", "HALT"):
            with self.subTest(control=control), practice.Practice(market(), streaming=True) as desk:
                first = desk.order(ticket(desk.start()))
                retry = desk.order(ticket(first))
                self.assertTrue(retry["decision"]["retry"])
                denied = desk.order(ticket(retry, "large", qty_units=100000))
                self.assertEqual(denied["decision"]["status"], "INSUFFICIENT_CASH")
                refused = desk.order(ticket(denied, "invalid", action="CANCEL", target_order=1,
                                            price_ticks=0, qty_units=0))
                self.assertEqual(refused["decision"]["status"], "NOT_OPEN")
                self.assertEqual(refused["order_events"], [event("OPEN", 2)])
                both = desk.order(ticket(refused, "other", action="SELL", instrument_id=123457))
                before = halt.before(desk, desk._records, both["head"])
                stop = dict(head=both["head"], action=control)
                after = desk.order(stop)
                self.assertEqual(after["order_events"], [
                    event("OPEN", 2), event("OPEN", 6, symbol=123457),
                    event("CANCEL", 7), event("CANCEL", 7, symbol=123457)])
                self.assertEqual(desk.order(stop), after)
                if control == "HALT":
                    with self.assertRaisesRegex(ValueError, "halt snapshot"):
                        halt.verify(before, desk._records[-1], dict(after, order_events=after["order_events"][:-1]))
                else:
                    empty = desk.order(dict(action="HALT", head=after["head"]))
                    self.assertEqual(empty["order_events"], after["order_events"])

    def test_resting_trader_and_opaque_execution_identity(self):
        with practice.Practice(market()) as desk:
            bid = desk.order(ticket(desk.start(), qty_units=40))
            # Maker 18 hits trader 17. The execution ID names the incoming
            # order even though the trader owns the resting side.
            sale = practice._instruction(ticket(bid, "maker", action="SELL", qty_units=20), desk.instruments)
            wave = dict(requests=[dict(sale, account="MAKER")], kill=False, close=False)
            ack = desk._file_submit(desk._folder, bid["head"], wave)
            records = desk._records + [ack["record"]]
            snap = practice._snapshot(desk.instruments, records, ack["head"])
            self.assertEqual(snap["order_events"], [
                event("OPEN", 2), event("FILL", 3, execution_id="C-123456-18-1")])
            self.assertEqual(snap["orders"][0]["remaining"], 20)
            records[-1]["trades"][0]["id"] = "opaque"
            snap = practice._snapshot(desk.instruments, records, ack["head"])
            self.assertEqual(snap["order_events"][-1], event("FILL", 3, execution_id="opaque"))

    def test_pending_is_not_an_order_and_sell_uses_sell_reference(self):
        with practice.Practice(market()) as desk:
            sale = ticket(desk.start(), action="SELL", price_ticks=995)
            with patch.object(desk, "_run", side_effect=TimeoutError), self.assertRaises(practice.PracticeError):
                desk.order(sale)
            self.assertEqual(desk.current()["order_events"], [])
            fresh = desk.order(sale)
            self.assertEqual(fresh["order_events"], [event("OPEN", 2), event("FILL", 2, execution_id="C-123456-17-1")])
            self.assertEqual(fresh["trades"][0]["side"], "SELL")

    def test_fill_precedes_cancel_in_one_committed_wave(self):
        with practice.Practice(market()) as desk:
            start = desk.start()
            buy = ticket(start, "partial", price_ticks=1005, qty_units=360)
            stop = ticket(start, "cancel", action="CANCEL", target_order=17, price_ticks=0, qty_units=0)
            wave = dict(requests=[practice._instruction(t, desk.instruments) for t in (buy, stop)],
                        kill=False, close=False)
            batch = desk._file_submit(desk._folder, start["head"], wave)
            other = ticket(batch, "sell", action="SELL", instrument_id=123457, price_ticks=995)
            final = desk._file_submit(desk._folder, batch["head"], desk._wave(other, desk._records + [batch["record"]]))
            records = desk._records + [batch["record"], final["record"]]
            snap = practice._snapshot(desk.instruments, records, final["head"])
            self.assertEqual(snap["order_events"], [
                event("OPEN", 2), event("FILL", 2, execution_id="C-123456-17-1"), event("CANCEL", 2),
                event("OPEN", 3, symbol=123457), event("FILL", 3, symbol=123457, execution_id="C-123457-17-1")])
            self.assertEqual(snap["orders"][1]["filled_units"], 350)
            self.assertEqual(snap["orders"][1]["status"], "CANCELED")

    def test_broken_references_duplicate_ids_and_sequence_are_rejected(self):
        with practice.Practice(market()) as desk:
            first = desk.order(ticket(desk.start(), price_ticks=1010, qty_units=710))
            result = desk.order(ticket(first, "amend", action="AMEND", side="BUY", target_order=17,
                                       price_ticks=1015, qty_units=360))
            for path, value in [
                    ((2, "sequence"), 2),
                    ((2, "trades", 0, "id"), first["trades"][0]["id"]),
                    ((1, "trades", 0, "id"), ""),
                    ((1, "trades", 0, "sell_order_id"), 999),
                    ((1, "trades", 0, "buy_order_id"), 1),
                    ((1, "trades", 0, "instrument_id"), 123457),
                    ((1, "decisions", 0, "retry"), True),
                    ((2, "decisions", 0, "order_id"), 17),
                    ((2, "wave", "requests", 0, "replaces"), 1)]:
                altered = deepcopy(desk._records)
                target = altered
                for key in path[:-1]:
                    target = target[key]
                target[path[-1]] = value
                with self.subTest(path=path), self.assertRaises(ValueError):
                    practice._snapshot(desk.instruments, altered, result["head"])
