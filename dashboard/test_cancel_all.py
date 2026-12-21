"""Exercise receipt-scoped cancellation against both real controller paths."""
import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

if __package__:
    from . import practice
    from .test_practice import market, ticket
else:
    import practice
    from test_practice import market, ticket


class CancelAll(TestCase):
    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def exercise(self, streaming):
        with practice.Practice(market(), streaming=streaming) as client:
            start = client.reset()
            # Both instruments assign order 17. The buy consumes a level, leaving
            # 10 shares resting. The other order reserves shares, not cash.
            buy = client.order(ticket(start, "buy", price_ticks=1005, qty_units=360))
            mid = client.order(ticket(buy, "sell", instrument_id=123457, action="SELL", qty_units=40))
            before = client.order(ticket(mid, "more", instrument_id=123458, qty_units=30))
            self.assertEqual([o["order_id"] for o in before["orders"]], [17]*3)
            self.assertEqual(before["account"]["held_minor"], 40050)
            self.assertEqual(before["account"]["reserved"][1], 40)
            batch = dict(head=before["head"], action="CANCEL_ALL")
            with self.assertRaisesRegex(practice.PracticeError, "Stale"):
                client.order(dict(batch, head=mid["head"]))
            after = client.order(batch)
            self.assertEqual(after["decision"], dict(status="CANCELED", count=3, retry=False))
            self.assertEqual(after["account"], dict(before["account"], held_minor=0, reserved=[0]*5))
            self.assertEqual(after["trades"], buy["trades"])
            self.assertEqual(after["depth"][1:], start["depth"][1:])
            self.assertEqual(after["depth"][0]["bids"], start["depth"][0]["bids"])
            self.assertEqual(after["depth"][0]["asks"], start["depth"][0]["asks"][1:])
            self.assertEqual([o["status"] for o in after["orders"]], ["CANCELED"]*3)
            self.assertEqual(after["orders"][-1]["filled_units"], 350)
            self.assertEqual(client.order(batch), after)
            records = sorted((Path(client._temp.name)/"archive").glob("*.json"))
            self.assertEqual(len(records), 5)
            last = practice._decode(records[-1].read_bytes())
            self.assertEqual(last["previous"], before["head"])
            self.assertEqual(len(last["wave"]["requests"]), 3)
            self.assertTrue(all(q["account"] == "TRADER" and q["action"] == "CANCEL"
                                for q in last["wave"]["requests"]))
            return after

    def test_release_in_one_wave_and_exact_redelivery(self):
        self.assertEqual(self.exercise(False), self.exercise(True))

    def test_empty_or_expanded_scope_cannot_submit(self):
        with practice.Practice(market()) as client:
            batch = dict(action="CANCEL_ALL", head=client.reset()["head"])
            with patch.object(client, "_run") as submit:
                for request in [batch, dict(batch, account="MAKER"), dict(batch, target_order=1),
                                dict(batch, head=1), dict(batch, instrument_id=123456)]:
                    with self.subTest(request=request), self.assertRaises(practice.PracticeError):
                        client.order(request)
                submit.assert_not_called()

    def test_ambiguous_batch_must_be_retried_as_one_request(self):
        with practice.Practice(market(), streaming=True) as client:
            a = client.order(ticket(client.reset(), "buy"))
            b = client.order(ticket(a, "sell", instrument_id=123457, action="SELL"))
            batch = dict(action="CANCEL_ALL", head=b["head"])
            run = client._run

            def lose_reply(*args):
                run(*args)
                raise TimeoutError("lost reply")

            with patch.object(client, "_run", side_effect=lose_reply):
                with self.assertRaisesRegex(practice.PracticeError, "Receipt unavailable"):
                    client.order(batch)
            self.assertEqual(client.current()["pending"], batch)
            with self.assertRaisesRegex(practice.PracticeError, "pending ticket"):
                client.order(ticket(b, "different"))
            recovered = client.order(batch)
            self.assertEqual(recovered["decision"]["count"], 2)
            self.assertEqual(len(client._records), 4)
            self.assertEqual(recovered["account"]["held_minor"], 0)
            self.assertEqual(recovered["account"]["reserved"], [0]*5)
