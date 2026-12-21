"""Exercise actual synthetic orders and replay with the built SIM workers."""
import json
import os
import subprocess
import unittest
from unittest.mock import patch

if __package__:
    from . import market
else:
    import market


class Market(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Capture real receipts to exercise corrupt or incomplete responses
        # without launching the controller again for each negative case.
        cls.outputs = []
        run = subprocess.check_output

        def capture(*args, **kwargs):
            raw = run(*args, **kwargs)
            cls.outputs.append(raw)
            return raw

        with patch.dict(os.environ, ONEMARKET_ENV="SIM"), patch.object(subprocess, "check_output", capture):
            cls.data = market.build_market()

    def test_reproducible_checked_session(self):
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"):
            self.assertEqual(self.data, market.build_market())
        self.assertEqual(self.data["label"], "SYNTHETIC_REFERENCE")
        self.assertEqual(self.data["source"], "sessionctl")
        self.assertEqual(self.outputs[-2], self.outputs[-1])
        self.assertEqual(self.data["head"], json.loads(self.outputs[-1])["head"])
        self.assertEqual(self.data, json.loads(json.dumps(self.data)))

    def test_each_bar_reduces_real_executions(self):
        executions = {}
        for raw in self.outputs[0].splitlines():
            for trade in json.loads(raw)["record"]["trades"]:
                executions[trade["id"]] = (trade["instrument_id"], trade["price_ticks"], trade["qty_units"])
        self.assertEqual(len(executions), 3600)
        items = self.data["instruments"]
        self.assertEqual([i["symbol"] for i in items], ["NEXA", "ORBT", "FLUX", "VELA", "AXIS"])
        self.assertEqual((items[0]["previous"], items[0]["last"]), (12525, 12840))
        for item in items:
            self.assertEqual(item["head"], self.data["head"])
            self.assertEqual(len(item["bars"]), 180)
            self.assertEqual(len(item["tape"]), 720)
            self.assertEqual(item["last"], item["bars"][-1][4])
            self.assertEqual(item["open"], item["bars"][0][1])
            self.assertEqual(item["volume"], sum(f["qty"] for f in item["tape"]))
            for i, bar in enumerate(item["bars"]):
                fills = item["tape"][4*i:4*i+4]
                prices = []
                for fill in fills:
                    self.assertEqual(fill["minute"], 600+i)
                    self.assertIn(fill["side"], ("BUY", "SELL"))
                    self.assertIs(type(fill["price"]), int)
                    self.assertIs(type(fill["qty"]), int)
                    self.assertEqual(fill["price"] % 5, 0)
                    self.assertEqual(fill["qty"] % 10, 0)
                    self.assertEqual(executions.pop(fill["id"]), (item["id"], fill["price"], fill["qty"]))
                    prices.append(fill["price"])
                self.assertEqual(bar, [600+i, prices[0], max(prices), min(prices), prices[-1],
                                       sum(f["qty"] for f in fills)])
        self.assertFalse(executions)

    def test_practice_uses_only_verified_resting_depth(self):
        config, seed = market.practice(self.data)
        self.assertEqual([a["account"] for a in config["accounts"]], ["MAKER", "TRADER"])
        trader = config["accounts"][1]
        self.assertEqual(trader["cash_minor"], 2_500_000)
        self.assertEqual(trader["shares"], [100] * 5)
        actual = json.loads(self.outputs[-1])["record"]
        self.assertEqual(seed, actual["wave"])
        self.assertEqual(actual["live_orders"], 80)
        self.assertFalse(actual["trades"])
        for item in self.data["instruments"]:
            for side, sign, field in (("BUY", -1, "bids"), ("SELL", 1, "asks")):
                levels = [[q["price_ticks"], q["qty_units"]] for q in seed["requests"]
                          if q["instrument_id"] == item["id"] and q["action"] == side]
                self.assertEqual(item[field], levels)
                self.assertEqual(len(levels), 8)
                for level, (price, qty) in enumerate(levels, 1):
                    self.assertEqual(price, item["last"] + sign * 5 * level)
                    if item["symbol"] == "NEXA" and field == "asks" and level <= 2:
                        self.assertEqual(qty, [80, 60][level-1])
                    else:
                        self.assertGreaterEqual(qty, 300)
                    self.assertEqual(qty % 10, 0)

    def test_no_data_on_invalid_receipt_or_divergent_replay(self):
        history, depth, replay = self.outputs
        for bad in ([b""], [history, replay, b"{}"], [history, depth.replace(b'"ROUTED"', b'"DENIED"', 1)]):
            with patch.dict(os.environ, ONEMARKET_ENV="SIM"), \
                    patch.object(subprocess, "check_output", side_effect=bad), self.assertRaises(ValueError):
                market.build_market()
        record = json.loads(depth)["record"]
        record["wave"]["requests"][0]["price_ticks"] += 5
        with self.assertRaisesRegex(ValueError, "depth"):
            market._verify_depth(record)

    def test_environment_precedes_every_command(self):
        for env in ("", "sim", "PROD"):
            with patch.dict(os.environ, ONEMARKET_ENV=env), patch.object(subprocess, "check_output") as cli:
                with self.assertRaisesRegex(ValueError, "DEV or SIM"):
                    market.build_market()
                cli.assert_not_called()


if __name__ == "__main__":
    unittest.main()
