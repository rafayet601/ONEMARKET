"""The durable client must account for every offer, including time spent waiting."""
import copy
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import bench_stream as bench


def committed(due, admit, dispatch, reply, release, pending=0):
    return dict(due=due, admission=admit, dispatch=dispatch, reply=reply, release=release,
                pending=pending, outcome="committed", timing_ns={k: 10 for k in bench.PHASES})


class StreamMetrics(unittest.TestCase):
    def setUp(self):
        self.rows = [committed(0, 5, 10, 9000, 9300),
                     dict(due=8000, admission=9100, pending=1, outcome="refused"),
                     committed(16000, 16001, 16015, 31500, 32000)]

    def test_full_accounting(self):
        report = bench.summarize(self.rows, 3, 8, 1000000, 1, 1)
        self.assertEqual((report["offered"], report["completed"], report["refused"]), (24, 16, 8))
        self.assertEqual((report["after_window"], report["drain_ns"]), (8, 8000))
        self.assertEqual(report["achieved_per_s"], 500000)
        self.assertEqual(report["response_ns"]["p99.9"], 15500)
        self.assertEqual(report["queue_ns"]["max"], 14)
        self.assertEqual(report["client_decode_ns"]["max"], 500)
        self.assertEqual(report["refusal_ns"]["max"], 1100)

    def test_malformed_or_missing_sample(self):
        for i, change in [(0, {"due": 1}), (0, {"outcome": "refused"}), (1, {"reply": 9300}),
                          (1, {"admission": 9400}), (0, {"timing_ns": {"submit": 3}}),
                          (2, {"release": 31499}), (2, {"dispatch": 16000}),
                          (2, {"timing_ns": {k: 3000 for k in bench.PHASES}})]:
            with self.subTest(i=i, change=change):
                rows = copy.deepcopy(self.rows)
                rows[i].update(change)
                with self.assertRaises(ValueError):
                    bench.summarize(rows, 3, 8, 1000000, 1, 1)
        with self.assertRaises(ValueError):
            bench.summarize(self.rows[:-1], 3, 8, 1000000, 1, 1)

    def test_no_capacity_before_release(self):
        for admit in [8500, 9100]:
            rows = [self.rows[0], committed(8000, admit, 9400, 10700, 10800)]
            with self.assertRaises(ValueError):
                bench.summarize(rows, 2, 8, 1000000, 1, 1)

    def test_atomic_burst(self):
        rows = [self.rows[0], committed(0, 5, 9300, 10000, 10100, 1)]
        report = bench.summarize(rows, 2, 8, 1000000, 2, 2)
        self.assertIsNone(report["refusal_ns"])
        self.assertEqual(report["peak_outstanding"], 2)
        rows[1]["admission"] += 1
        with self.assertRaises(ValueError):
            bench.summarize(rows, 2, 8, 1000000, 2, 2)

    def test_keep_room_for_closure_and_reject_invalid_schedules(self):
        for args in [(128, 512, 3200, 1, 4), (10, 32, 3200, 3, 1), (5, 8, 0, 1, 1),
                     (9, 8, 3200, 1, 0), (1024, 8, 3200, 1, 1), (48, 8, 1, 1, 1)]:
            with self.assertRaises(ValueError):
                bench.schedule(*args)
