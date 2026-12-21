import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from assess_scale import quantiles, summarize


class MeasurementTests(unittest.TestCase):
    def test_nearest_rank(self):
        self.assertEqual(quantiles(range(1, 1001)),
                         {"p50": 500, "p99": 990, "p99.9": 999, "max": 1000})

    def test_include_backlog_and_drain(self):
        samples = [(0, 0, 3500), (0, 3500, 4000), (2000, 4000, 5000), (2000, 5000, 8000)]
        report = summarize([samples], 4, 1_000_000, 2)
        self.assertEqual(report["achieved_per_s"], 500_000)
        self.assertEqual(report["after_window"], 2)
        self.assertEqual(report["drain_ns"], 4000)
        self.assertEqual(report["response_ns"]["max"], 6000)
        self.assertEqual(report["service_ns"]["max"], 3500)
        self.assertEqual(report["wait_ns"]["max"], 3500)

    def test_count_schedule_and_clock_are_checked(self):
        for bad in ([], [(1, 1, 2)], [(0, 2, 1)], [(0, 1, 1), (0, 1, 1)]):
            with self.assertRaises(ValueError):
                summarize([bad], 1, 1_000_000, 1)
