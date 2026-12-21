"""Keep time, saturation and book invariants independent of host performance."""
import copy
import os
import subprocess
from decimal import Decimal
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench_local as bench


class LoadResults(unittest.TestCase):
    def setUp(self):
        self.ids = [100, 101, 102, 103]
        self.rows = [
            [4000, 1000000000, 2000000000, 124, 1240, 0, 0],
            [2480, 10000, 50000, 150001, 1000000000], [1520, 1, 2, 3, 4],
            [20, 1, 2, 3, 4], [2480, 10, 100, 1000, 2000],
            [100, 1520, 1280, 10000, 50000, 150001, 1000000000],
            *[[i, 0, 400, 1, 2, 3, 4] for i in self.ids[1:]],
        ]

    def test_drain_and_explicit_overload(self):
        report = bench.summarize(self.rows, self.ids, "overload", 4000, 1)
        self.assertEqual(report["achieved_per_s"], 1240)
        self.assertEqual(report["drain_ns"], 1000000000)
        self.assertEqual(report["refusal_ns"]["count"], 1520)
        self.assertEqual(report["above_objective"], ["p99.9"])

    def test_missing_fills_silent_drops_starvation_and_bad_clock(self):
        for i, j in [(0, 4), (1, 0), (2, 0), (3, 0), (4, 0), (5, 1), (6, 2), (7, 0), (0, 1)]:
            rows = copy.deepcopy(self.rows)
            rows[i][j] -= 1
            with self.assertRaises(ValueError):
                bench.summarize(rows, self.ids, "overload", 4000, 1)
        with self.assertRaises(ValueError):
            bench.latency([2, 10, 5, 10, 10])

    def test_invalid_env_limits_stop_before_launch(self):
        for key, val in (("BENCH_JOURNAL_RUNS", "100000"), ("BENCH_SECONDS", "301"),
                         ("BENCH_RATE", "1"), ("ONEMARKET_ENV", "PROD")):
            env = dict(os.environ, ONEMARKET_ENV="SIM")
            env[key] = val
            result = subprocess.run([sys.executable, bench.__file__], env=env, capture_output=True, timeout=3)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(result.stdout)

    def test_committed_exponential_gap_table(self):
        expected = [round(-(Decimal(1) - Decimal(2*i + 1) / 2048).ln() * 1000000)
                    for i in range(1024)]
        self.assertEqual(bench.read(bench.GAPS), expected)
