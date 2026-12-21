"""Compare every public SIM update with a freshly verified private controller tape."""
from copy import deepcopy
from hashlib import sha256
import json
import os
import unittest
from unittest.mock import patch

if __package__:
    from . import market, market_stream as stream
else:
    import market
    import market_stream as stream


class MarketStream(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sim = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        sim.start()
        cls.addClassCleanup(sim.stop)
        cls.source = market.build_market()
        cls.tape = stream.project(cls.source)

    def test_all_executions_in_exact_sequence(self):
        source, tape = self.source, self.tape
        items = source["instruments"]
        self.assertEqual(tape.keys(), {"schema", "label", "head", "date", "symbols", "frames", "depth"})
        self.assertEqual(tape["schema"], "onemarket.sim.markets.v1")
        self.assertEqual((tape["label"], tape["date"]), ("SYNTHETIC_REFERENCE", "2026-12-12"))
        self.assertEqual(tape["head"], source["head"])
        self.assertEqual(tape["symbols"], [{k: s[k] for k in ("symbol", "name", "previous")} for s in items])
        self.assertEqual(tape["depth"], [dict(bids=s["bids"], asks=s["asks"]) for s in items])
        raw = json.dumps(tape, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        self.assertEqual(json.loads(raw), tape)
        self.assertEqual(sha256(raw).hexdigest(), "95f15b6a083fe041fe83e296a8bfec0531d634fb289b1c71e4b1ba000ea5f4f4")
        self.assertEqual(len(tape["frames"]), 720)
        ids = set()
        for n, frame in enumerate(tape["frames"], 1):
            fills = [item["tape"][n-1] for item in items]
            ids.update(t["id"] for t in fills)
            self.assertEqual({t["minute"] * 60 + t["second"] for t in fills}, {frame[0]})
            self.assertEqual(frame[1:], [[t["price"], t["qty"], t["side"]] for t in fills])
            depth = tape["depth"] if n == 720 else None
            self.assertEqual(stream.tick(tape, n), dict(kind="tick", head=source["head"], sequence=n,
                                                        frame=frame, depth=depth))
        self.assertEqual(len(ids), 3600)

    def test_prefix_and_restart_with_no_future_book(self):
        tape = self.tape
        for n in (1, 4, 5, 360, 719, 720):
            before = stream.snapshot(tape, n)
            self.assertEqual(before, dict(tape, kind="snapshot", sequence=n, frames=tape["frames"][:n],
                                          depth=tape["depth"] if n == 720 else None))
            if n < 720:
                update = stream.tick(tape, n+1)
                before["frames"].append(update["frame"])
                before.update(sequence=n+1, depth=update["depth"])
                self.assertEqual(before, stream.snapshot(tape, n+1))

    def test_no_mutation_or_shared_output(self):
        source = deepcopy(self.source)
        tape = stream.project(source)
        self.assertEqual(source, self.source)
        for read in (stream.snapshot, stream.tick):
            reply = read(tape, 720)
            reply["depth"][0]["asks"][0][0] = 0
            if read == stream.snapshot:
                reply["symbols"][0]["name"] = "changed"
                reply["frames"][0][1][0] = 0
            else:
                reply["frame"][1][0] = 0
            self.assertEqual(tape, self.tape)
        tape["depth"][0]["bids"][0][0] = 0
        tape["frames"][0][1][1] = 0
        self.assertEqual(source, self.source)

    def test_sim_and_one_based_bounds(self):
        for n in (None, False, True, "2", -1, 0, 721):
            for read in (stream.snapshot, stream.tick):
                with self.subTest(n=n, read=read), self.assertRaises(ValueError):
                    read(self.tape, n)
        for env in ("", "sim", "DEV", "PROD"):
            with patch.dict(os.environ, ONEMARKET_ENV=env):
                with self.assertRaisesRegex(ValueError, "requires SIM"):
                    stream.project(self.source)
                for read in (stream.snapshot, stream.tick):
                    with self.assertRaisesRegex(ValueError, "requires SIM"):
                        read(self.tape, 720)

    def test_refuse_wrong_scope_and_incomplete_rows(self):
        for keys in (dict(source="other"), dict(label="UNKNOWN"), dict(date="2026-12-13"),
                     dict(head="A"*64), dict(head="a"*63), dict(instruments=self.source["instruments"][:4]),
                     dict(limits=dict(self.source["limits"], tick=1)), dict(extra=1)):
            with self.assertRaises(ValueError):
                stream.project(dict(self.source, **keys))
        first = self.source["instruments"][0]
        for key, value in (("id", 123457), ("previous", 12530), ("symbol", "ORBT"), ("name", "other"),
                           ("head", "f"*64), ("bars", first["bars"][:-1]), ("tape", first["tape"][:-1]),
                           ("asks", first["asks"][:-1]), ("bids", None)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                items = [dict(first, **{key: value}), *self.source["instruments"][1:]]
                stream.project(dict(self.source, instruments=items))

    def test_refuse_wrong_execution_clock_or_units(self):
        for field, value in (("id", "C-123456-4-1"), ("id", "C-123457-2-1"), ("second", True),
                             ("second", 2), ("minute", 601), ("price", 12516), ("price", 20005),
                             ("qty", 0), ("qty", 11), ("qty", 100010), ("side", "BID"), ("extra", None)):
            source = deepcopy(self.source)
            source["instruments"][0]["tape"][0][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                stream.project(source)

    def test_refuse_inconsistent_bars_and_session_totals(self):
        for i in range(6):
            source = deepcopy(self.source)
            source["instruments"][-1]["bars"][-1][i] += 10
            with self.subTest(column=i), self.assertRaisesRegex(ValueError, "figures"):
                stream.project(source)
        for key in ("open", "high", "low", "last", "volume"):
            source = deepcopy(self.source)
            source["instruments"][0][key] += 10
            with self.subTest(field=key), self.assertRaisesRegex(ValueError, "figures"):
                stream.project(source)

    def test_refuse_crossed_reordered_and_mispriced_depth(self):
        for side, i, row in (("bids", 0, [12845, 100]), ("bids", 1, [12835, 100]),
                             ("asks", 1, [12840, 100]), ("asks", 0, [12845, 11]), ("asks", 0, [12845])):
            source = deepcopy(self.source)
            source["instruments"][0][side][i] = row
            with self.subTest(side=side, row=row), self.assertRaises(ValueError):
                stream.project(source)

    def test_refuse_consistent_rewrites(self):
        source = deepcopy(self.source)
        first = source["instruments"][0]
        first["tape"][0]["qty"] += 10
        first["bars"][0][5] += 10
        first["volume"] += 10
        with self.assertRaisesRegex(ValueError, "digest"):
            stream.project(source)
        source = deepcopy(self.source)
        source["head"] = "a"*64
        for item in source["instruments"]:
            item["head"] = source["head"]
        with self.assertRaisesRegex(ValueError, "digest"):
            stream.project(source)


if __name__ == "__main__":
    unittest.main()
