"""Real SIM paths, checkpoint isolation and rejection of inconsistent projections."""
from copy import deepcopy
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import flow, market
    from .practice import PracticeError
else:
    import flow
    import market
    from practice import PracticeError


class FlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        run = flow._run

        def capture(*args):
            raw = run(*args)
            if args[3] == "GENESIS" and not hasattr(cls, "sample"):
                cls.opening = flow._decode(args[1].read_bytes())
                cls.sample = [flow._decode(line) for line in raw.splitlines()]
                cls.waves = [a["record"]["wave"] for a in cls.sample]
                cls.archive = args[2]
            return raw

        with patch.dict(os.environ, ONEMARKET_ENV="SIM"):
            cls.market = market.build_market()
            cls.before = flow._encode(cls.market)
            with patch.object(flow, "_run", capture):
                cls.data = flow.build_flow(cls.market)

    def setUp(self):
        env = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        env.start()
        self.addCleanup(env.stop)

    def test_isolated_deterministic_rebuild(self):
        self.assertEqual(flow._encode(self.market), self.before)
        self.assertFalse(self.archive.exists())
        self.assertEqual([a["account"] for a in self.opening["accounts"]], ["FLOW", "MAKER", "TRADER"])
        self.assertEqual([a["account"] for a in market.practice(self.market)[0]["accounts"]], ["MAKER", "TRADER"])
        with tempfile.TemporaryDirectory() as tmp:
            again = flow._receipt(Path(tmp) / "repeat", self.opening, self.waves)
        self.assertEqual(again, self.sample)

    def test_common_checkpoint_and_passive_wait(self):
        paths, point = self.data["paths"], self.data["checkpoint"]
        self.assertEqual((self.data["symbol"], self.data["mid"], point, len(paths)), ("NEXA", 12840, 5, 14))
        for side, ahead in (("BUY", 1290), ("SELL", 30)):
            self.assertNotIn(side + "-CROSS-CANCEL", paths)
            self.assertEqual(paths[side + "-CROSS-KEEP"][1]["filled"], 100)
            for style, filled, queue in (("JOIN", 0, ahead), ("IMPROVE", 50, 0)):
                key = f"{side}-{style}-"
                keep, cancel, replace = [paths[key + mode] for mode in ("KEEP", "CANCEL", "REPLACE")]
                for path in (keep, cancel, replace):
                    self.assertEqual(len(path), 18)
                    self.assertEqual(path[:point+1], keep[:point+1])
                at = keep[point]
                self.assertEqual((at["filled"], at["open"], at["ahead"]), (filled, 100-filled, queue))
                self.assertEqual(keep[point+1], dict(at, trades=[]))
                self.assertEqual(keep[-1]["filled"], 100)
                self.assertEqual(keep[-1]["ahead"], 0)
                self.assertNotEqual(replace[point+1]["order"], at["order"])
                self.assertEqual(replace[point+1]["filled"], 100)
                self.assertEqual(cancel[point+1]["open"], 0)
                self.assertEqual(cancel[-1]["filled"], filled)
                sign = 1 if side == "BUY" else -1
                self.assertEqual(cancel[point+1]["cashAvailable"], 2500000 - sign * at["gross"])
                self.assertEqual(cancel[point+1]["sharesAvailable"], 100 + sign * filled)

    def test_reject_foreign_and_changed_depth_before_start(self):
        with patch.object(flow, "_run") as run:
            for env in ("DEV", "PROD", ""):
                with patch.dict(os.environ, ONEMARKET_ENV=env), self.assertRaises(PracticeError):
                    flow.build_flow(self.market)
            bad = deepcopy(self.market)
            stock = bad["instruments"][0]
            for obj, key, value in ((bad, "label", "UNLICENSED"), (bad, "source", "other"),
                                    (stock, "head", "0"*64), (stock, "id", 123457)):
                with self.subTest(field=key), patch.dict(obj, {key: value}), self.assertRaises(ValueError):
                    flow.build_flow(bad)
            stock["asks"][0][1] += 10
            with self.assertRaisesRegex(ValueError, "depth"):
                flow.build_flow(bad)
            run.assert_not_called()

    def test_divergent_replay_or_receipt_aborts(self):
        run = flow._run

        def tamper(*args):
            if len(args) == 4:
                return b"{}\n"
            raw = run(*args)
            if fault == "receipt":
                return raw.replace(self.sample[0]["head"].encode(), b"0"*64, 1)
            return raw

        for fault in ("receipt", "replay"):
            with self.subTest(fault=fault), patch.object(flow, "_run", tamper), tempfile.TemporaryDirectory() as tmp:
                with self.assertRaisesRegex(ValueError, fault):
                    flow._receipt(Path(tmp) / "test", self.opening, self.waves[:2])

    def test_semantic_checks_reject_changed_tape_or_collateral(self):
        record = self.sample[2]["record"]
        cases = ((record["decisions"][0], "retry", True, "decision"),
                 (record["trades"][0], "price_ticks", 12840, "FIFO"),
                 (record["trades"][0], "buy_order_id", 17, "FIFO"),
                 (record["accounts"][-1], "held_minor", 0, "hold"),
                 (record, "open_sha256", "0"*64, "practice record"))
        for obj, key, value, reason in cases:
            with self.subTest(field=key), patch.dict(obj, {key: value}), self.assertRaisesRegex(ValueError, reason):
                flow._frames(self.opening, self.sample[:3])


if __name__ == "__main__":
    unittest.main()
