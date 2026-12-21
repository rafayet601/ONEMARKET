"""A/B reporting uses the same profiles and balanced execution order."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare_tail as bench


class Comparison(unittest.TestCase):
    def test_schedule_and_artifacts(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / "old", Path(tmp) / "new"
            a.write_bytes(b"A")
            b.write_bytes(b"B")
            order = []

            def observe(profile, rate, seconds, path):
                self.assertEqual((rate, seconds), (200000, 4))
                order.append((profile, path.name))
                sample = {"p50": 1, "p99": 2, "p99.9": len(order) + 2}
                return dict(achieved_per_s=rate, response_ns=sample, wave_lag_ns=sample, from_wave_start_ns=sample)

            with patch.object(bench, "host", return_value={}), patch.object(bench, "measure", side_effect=observe):
                report = bench.compare(a, b, 4, 2, 200000)
                self.assertEqual(order, [(p, k) for p in ("hot", "broad", "steady") for k in ("old", "new", "new", "old")])
                self.assertEqual(len(report["trials"]), 12)
                self.assertEqual(report["median_of_run_percentiles_ns"]["hot"]["baseline"]["response_ns"]["p99.9"], 4.5)
                with self.assertRaisesRegex(ValueError, "identical binaries"):
                    bench.compare(a, a, 4, 2, 200000)
