"""Exercise the connected order-change lifecycle through the real SIM workers."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import practice, amendment
    from .test_practice import market, ticket
else:
    import practice
    import amendment
    from test_practice import market, ticket


def change(state, key="change", **terms):
    return dict(ticket(state, key, action="AMEND", side="BUY", target_order=17, qty_units=20), **terms)


class Amendments(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def test_same_id_other_lane_reopen_and_late_delivery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "saved"
            with practice.Store(root) as store, practice.Practice(market(), streaming=True, store=store) as desk:
                buy = desk.order(ticket(desk.start(), "buy", price_ticks=1005, qty_units=360))
                both = desk.order(ticket(buy, "sell", action="SELL", instrument_id=123457, qty_units=90))
                modify = change(both, "more", price_ticks=1010, qty_units=380)
                swept = desk.submit_http(modify)
                self.assertEqual([o["order_id"] for o in swept["orders"]], [19, 17, 17])
                self.assertEqual(swept["orders"][-1], dict(buy["orders"][0], status="REPLACED",
                                                          remaining=0, replaced_by=19))
                self.assertEqual(swept["orders"][1], both["orders"][0])
                self.assertEqual([t["qty_units"] for t in swept["trades"]], [350, 350])
                self.assertEqual(swept["account"], dict(cash_minor=1794750, held_minor=30300,
                                                        shares=[800, 100, 100, 100, 100], reserved=[0, 90, 0, 0, 0]))
                sell = change(swept, "sell-change", side="SELL", instrument_id=123457, qty_units=100)
                end = desk.submit_http(sell)
                self.assertEqual(end["account"]["reserved"], [0, 100, 0, 0, 0])
                self.assertEqual(end["account"]["held_minor"], 30300)
            with practice.Store(root) as store, practice.Practice(market(), streaming=True, store=store) as desk:
                self.assertEqual(desk.start(), end)
                late = desk.submit_http(modify)
                self.assertEqual(late.pop("prior_receipt"), dict(sequence=4, head=swept["head"],
                                                               decision=swept["decision"]))
                self.assertEqual(late, end)
                stopped = desk.order(dict(action="HALT", head=end["head"]))
                self.assertEqual(stopped["trades"], swept["trades"])
                self.assertEqual(stopped["account"], dict(end["account"], held_minor=0, reserved=[0]*5))
                self.assertEqual(stopped["decision"]["count"], 2)
                self.assertEqual(desk.submit_http(sell)["head"], stopped["head"])

    def test_denial_preserves_queue_and_cannot_be_rebound(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve() / "saved"
            with practice.Store(root) as store, practice.Practice(market(), store=store) as desk:
                old = desk.order(ticket(desk.start()))
                rejected = change(old, qty_units=100000)
                result = desk.order(rejected)
                self.assertEqual(result["decision"]["status"], "INSUFFICIENT_CASH")
                for k in ("depth", "orders", "account", "trades"):
                    self.assertEqual(result[k], old[k])
                self.assertEqual(desk.order(rejected), result)
                pointer = (root / "session.json").read_bytes()
                for submit in (desk.order, desk.submit_http):
                    for qty in (100000, 20):
                        with self.assertRaises(practice.PracticeError) as error:
                            submit(change(result, qty_units=qty))
                        self.assertEqual(error.exception.status, 409)
                self.assertEqual((root / "session.json").read_bytes(), pointer)
            with practice.Store(root) as store, practice.Practice(market(), store=store) as desk:
                self.assertEqual(desk.start(), result)
                self.assertEqual(desk.order(change(result, "fresh"))["account"]["held_minor"], 20000)

    def test_self_trade_and_released_sell_hold(self):
        with practice.Practice(market(), streaming=True) as desk:
            sell = desk.order(ticket(desk.start(), action="SELL", price_ticks=1005, qty_units=70))
            buy = desk.order(ticket(sell, "buy"))
            amend = change(buy, "cross", side="SELL", qty_units=100)
            rejected = desk.order(amend)
            self.assertEqual(rejected["decision"]["status"], "SELF_TRADE")
            self.assertEqual(rejected["orders"], buy["orders"])
            self.assertEqual(rejected["account"], buy["account"])
            denied = desk.order(change(rejected, "short", side="SELL", price_ticks=1010, qty_units=110))
            self.assertEqual(denied["decision"]["status"], "INSUFFICIENT_SHARES")
            new = desk.order(change(denied, "resize", side="SELL", price_ticks=1010, qty_units=100))
            self.assertEqual(new["account"]["reserved"][0], 100)
            self.assertEqual(new["account"]["held_minor"], 10000)
            updated = desk.order(change(new, "again", side="SELL", target_order=20, price_ticks=1015))
            self.assertEqual(updated["orders"][0]["replaces"], 20)
            canceled = desk.order(dict(head=updated["head"], action="CANCEL_ALL"))
            self.assertEqual(canceled["account"]["held_minor"], 0)
            self.assertEqual(canceled["account"]["reserved"], [0]*5)

    def test_bad_terms_target_and_stale_head_never_go_to_worker(self):
        with practice.Practice(market()) as desk:
            opening = desk.reset()
            placed = desk.order(ticket(opening))
            request = change(placed)
            with patch.object(desk, "_run") as worker:
                for terms in (dict(side="SELL"), dict(side=""), dict(head=opening["head"]),
                              dict(target_order=True), dict(target_order=0), dict(target_order=1),
                              dict(target_order=18), dict(instrument_id=123457), dict(qty_units=10),
                              dict(qty_units=0), dict(price_ticks=False), dict(qty_units=1.5),
                              dict(action="BUY"), dict(automated=True), dict(replaces=17)):
                    with self.subTest(terms=terms), self.assertRaises(practice.PracticeError):
                        desk.order(dict(request, **terms))
                with self.assertRaises(practice.PracticeError):
                    desk.order({k: v for k, v in request.items() if k != "side"})
                worker.assert_not_called()
            self.assertEqual(desk.current(), placed)

    def test_corrupt_amendment_projection_refused(self):
        with practice.Practice(market()) as desk:
            before = desk.order(ticket(desk.reset(), price_ticks=1005, qty_units=360))
            request = change(before, price_ticks=1015, qty_units=710)
            after = desk.order(request)
            self.assertEqual([t["price_ticks"] for t in after["trades"]], [1015, 1010, 1005])
            for path in (("orders", 0, "remaining"), ("orders", 0, "replaces"), ("orders", 1, "replaced_by"),
                         ("orders", 1, "filled_units"), ("trades", 1, "price_ticks"),
                         ("account", "cash_minor"), ("account", "held_minor"), ("account", "shares", 0),
                         ("depth", 0, "bids", 0, 1)):
                corrupt = deepcopy(after)
                value = corrupt
                for key in path[:-1]:
                    value = value[key]
                value[path[-1]] += 1
                with self.subTest(path=path), self.assertRaisesRegex(ValueError, "amendment"):
                    amendment.verify(desk.instruments, before, request, desk._records[-1], corrupt)
