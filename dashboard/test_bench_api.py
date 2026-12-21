"""Check SIM query timing coverage, reply drift and refusal before startup."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import bench_api as bench
else:
    import bench_api as bench


@patch.dict(os.environ, ONEMARKET_ENV="SIM")
class QueryBenchmark(unittest.TestCase):
    def test_only_verified_inputs_before_controller_start(self):
        with patch.object(bench.market, "build_market") as build, tempfile.TemporaryDirectory() as tmp:
            for pairs in (True, 0, 2, 13):
                with self.assertRaises(ValueError):
                    bench.run(pairs)
            with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaises(ValueError):
                bench.run()
            source = Path(tmp) / "other.py"
            source.write_text('raise AssertionError("must not execute")')
            with self.assertRaisesRegex(ValueError, "e524d64"):
                bench.run(reference=source)
            link = Path(tmp) / "link.py"
            link.symlink_to(source)
            with self.assertRaisesRegex(ValueError, "regular reference"):
                bench.run(reference=link)
            build.assert_not_called()

    def test_warmed_queries_cover_the_complete_recording(self):
        with patch.object(bench.market, "build_market", wraps=bench.market.build_market) as build:
            report = bench.run(1)
            build.assert_called_once_with()
        self.assertEqual(report["environment"], "SIM")
        self.assertNotIn(str(bench.market.ROOT), json.dumps(report))
        self.assertEqual(len(report["starts"]), 1)
        self.assertGreater(report["starts"][0]["constructor_ns"], 0)
        self.assertEqual(set(report["cases"]),
                         {"quotes5", "candles_1m", "candles_5m", "candles_15m", "updates5_limit1"})
        for name, paths in bench._queries():
            with self.subTest(name=name):
                positions = [int(p.split("cursor=")[1].split(".")[0]) if "cursor=" in p
                             else int(p.split("&at=")[1]) for p in paths]
                self.assertEqual(sorted(positions), list(range(1, 721)))
                case = report["cases"][name]
                self.assertEqual(case["responses_sha256"], bench.EXPECTED[name])
                row = case["summary"]["current"]
                self.assertEqual((row["offered"], row["completed"]), (720, 720))
                self.assertEqual(row["achieved_per_s"], 720 * bench.NS // row["elapsed_ns"][0])
                self.assertEqual(row["response_ns"]["max"], row["elapsed_ns"][0])
                for key in ("p50", "p99", "p99.9", "max"):
                    self.assertGreaterEqual(row["response_ns"][key], row["service_ns"][key])

    def test_no_report_when_responses_change(self):
        # Different replies with the same concatenation must remain distinct.
        expected = bench._batch_hash([b"ab", b"c"])
        with self.assertRaisesRegex(ValueError, "encoded replies"):
            bench._batch({"first": "a", "last": "bc"}, str.encode, ["first", "last"], expected)
