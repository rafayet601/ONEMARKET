"""The local desk exercise uses real sessionctl replay and gross settlement."""
from copy import deepcopy
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import patch

if __package__:
    from . import market, scenario
    from .practice import PracticeError
else:
    import market
    import scenario
    from practice import PracticeError


def canonical(doc):
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


class DeskScenario(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            cls.market = market.build_market()
            cls.result = scenario.build_scenario(cls.market)

    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def test_fresh_replay_matches_without_modifying_market(self):
        original = canonical(self.market)
        again = scenario.build_scenario(self.market)
        self.assertEqual(canonical(again), canonical(self.result))
        self.assertEqual(original, canonical(self.market))
        self.assertEqual(again["market_head"], self.market["head"])
        self.assertNotEqual(again["head"], again["market_head"])
        self.assertEqual(again["head"], again["steps"][-1]["snapshot"]["head"])
        self.assertEqual(len({step["snapshot"]["head"] for step in again["steps"]}), 7)

    def test_ticket_lifecycle(self):
        steps = self.result["steps"]
        self.assertEqual([s["action"] for s in steps], ["OPEN", "BUY", "PARTIAL", "CANCEL", "SELL", "REJECT", "CLOSE"])
        self.assertEqual([s["qty"] for s in steps], [0, 100, 60, 40, 30, 200, 0])
        self.assertEqual([s["price"] for s in steps], [0, 12840, 12840, 12840, 12835, 12845, 0])
        self.assertEqual([s["actor"] for s in steps],
                         ["MAKER", "TRADER", "MAKER", "TRADER", "TRADER", "TRADER", "MAKER"])
        snapshots = [s["snapshot"] for s in steps]
        start, bid, partial, cancel, sale, reject, close = snapshots
        stock = self.market["instruments"][0]
        self.assertEqual(start["depth"], [dict(asks=stock["asks"], bids=stock["bids"])])
        self.assertEqual([s["account"]["held_minor"] for s in snapshots], [0, 1284000, 513600, 0, 0, 0, 0])
        self.assertEqual([s["account"]["cash_minor"] for s in snapshots],
                         [2500000, 2500000, 1729600, 1729600, 2114650, 2114650, 2114650])
        self.assertEqual([s["account"]["shares"][0] for s in snapshots], [100, 100, 160, 160, 130, 130, 130])
        self.assertEqual(bid["depth"][0]["bids"][0], [12840, 100])
        self.assertEqual(partial["depth"][0]["bids"][0], [12840, 40])
        self.assertEqual(partial["orders"][0]["status"], "PARTIAL")
        self.assertEqual(partial["orders"][0]["filled_units"], 60)
        self.assertEqual(partial["trades"][0]["side"], "BUY")
        self.assertEqual(cancel["depth"], start["depth"])
        self.assertEqual(cancel["orders"][0], dict(partial["orders"][0], remaining=0, status="CANCELED"))
        self.assertEqual(sale["orders"][0]["status"], "FILLED")
        self.assertEqual(sale["depth"][0]["bids"][0], [12835, stock["bids"][0][1] - 30])
        self.assertEqual(reject["decision"]["status"], "INSUFFICIENT_CASH")
        for key in ("account", "orders", "trades", "depth"):
            self.assertEqual(reject[key], sale[key])
        self.assertEqual(close["depth"], [dict(asks=[], bids=[])])
        self.assertEqual(close["account"], sale["account"])

    def test_trade_by_trade_settlement(self):
        settled = self.result["settlement"]
        state = settled["state"]
        self.assertEqual(settled["state_hash"], sha256(canonical(state)).hexdigest())
        self.assertEqual(state["head"], self.result["head"])
        self.assertEqual(state["as_of"], "2026-12-15")
        ledger = state["ledger"]
        self.assertEqual((ledger["settled"], ledger["pending"], ledger["exceptions"]), (2, 0, []))
        self.assertIs(ledger["reconciled"], True)
        tape = self.result["steps"][-1]["snapshot"]["trades"][::-1]
        self.assertEqual([o["cash_minor"] for o in ledger["obligations"]], [770400, 385050])
        for trade, obligation in zip(tape, ledger["obligations"]):
            self.assertEqual(obligation["trade"]["trade_id"], trade["id"])
            self.assertEqual(obligation["buyer"], "TRADER" if trade["side"] == "BUY" else "MAKER")
            self.assertEqual(obligation["cash_minor"], trade["price_ticks"] * trade["qty_units"])
            self.assertEqual(obligation["status"], "SETTLED")
            self.assertEqual((obligation["bank_stub"], obligation["depository_stub"]), ("READY", "READY"))
        maker, trader = ledger["positions"]
        self.assertEqual(trader["settled_cash_minor"], 2114650)
        self.assertEqual(trader["holdings"][0]["settled_qty_units"], 130)
        self.assertEqual(maker["settled_cash_minor"] + trader["settled_cash_minor"], 100002500000)
        self.assertEqual(sum(x["holdings"][0]["settled_qty_units"] for x in (maker, trader)), 1000100)

    def test_divergent_replay_and_rehashed_settlement_fail(self):
        real = scenario._run

        def tamper(*args):
            raw = real(*args)
            if fault == "replay" and args[0] == market.CLI and len(args) == 4:
                return b"{}\n"
            if fault == "settlement" and args[0].name == "settleportfolio":
                report = json.loads(raw)
                report["state"]["ledger"]["positions"][1]["settled_cash_minor"] += 1
                report["state_hash"] = sha256(canonical(report["state"])).hexdigest()
                return canonical(report)
            return raw

        for fault in ("replay", "settlement"):
            with self.subTest(fault=fault), patch.object(scenario, "_run", tamper), self.assertRaisesRegex(ValueError, fault):
                scenario.build_scenario(self.market)

    def test_tape_mismatch_fails(self):
        real = scenario._snapshot

        def wrong_trade(*args):
            snap = real(*args)
            if snap["trades"]:
                snap["trades"][0]["qty_units"] -= 10
            return snap

        with patch.object(scenario, "_snapshot", wrong_trade), self.assertRaisesRegex(ValueError, "tape"):
            scenario.build_scenario(self.market)

    def test_refuse_incompatible_market_and_non_sim_environment_before_start(self):
        bad = deepcopy(self.market)
        bad["instruments"][0]["bids"][0][0] -= 5
        with patch.object(scenario, "_run") as run:
            with self.assertRaisesRegex(ValueError, "depth"):
                scenario.build_scenario(bad)
            for env in ("DEV", "PROD", ""):
                with patch.dict(os.environ, ONEMARKET_ENV=env), self.assertRaises(PracticeError):
                    scenario.build_scenario(self.market)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
