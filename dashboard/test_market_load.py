"""Exercise the real SIM projection with a fixed local backlog and snapshot resumes."""
import os
import unittest
from unittest.mock import patch

if __package__:
    from . import bench_market_stream as bench
else:
    import bench_market_stream as bench


class MarketLoad(unittest.TestCase):
    @patch.dict(os.environ, ONEMARKET_ENV="SIM")
    def test_bursts_and_exact_prefix_recovery(self):
        report = bench.run()
        samples = report["samples"]
        self.assertEqual([s["resume_at"] for s in samples], [1, 239, 240, 241, 360, 600, 719, 720] * 8)
        self.assertEqual((report["offered"], report["completed"]), (46080, 46080))
        self.assertEqual(report["ticks_sha256"], "0a26802ee1f159b171c47ca1bd781b5a9d9f4f9245b748301f593e5d6eea3c76")
        self.assertEqual(report["final_snapshot_sha256"],
                         "69868798ad9608fd18c623a4089eebf16aa41c54b49982aec65dce719ca35a77")
        elapsed = sum(s["ticks_ns"] for s in samples)
        self.assertEqual(report["elapsed_ticks_ns"], elapsed)
        self.assertEqual(report["ticks_per_s"], 46080 * 1_000_000_000 // elapsed)
        self.assertTrue(all(s["snapshot_ns"] >= 0 and s["ticks_ns"] > 0 for s in samples))

    def test_bound_work_before_starting_controller(self):
        with patch.object(bench.market, "build_market") as build:
            for env, count in (("SIM", True), ("SIM", 0), ("SIM", 129), ("DEV", 1), ("PROD", 1)):
                with patch.dict(os.environ, ONEMARKET_ENV=env), self.assertRaises(ValueError):
                    bench.run(count)
            build.assert_not_called()
