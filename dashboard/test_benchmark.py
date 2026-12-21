"""Paired dashboard timing and correctness checks on existing SIM workers."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

if __package__:
    from . import benchmark
else:
    import benchmark


class Benchmark(unittest.TestCase):
    def setUp(self):
        environment = patch.dict(os.environ, ONEMARKET_ENV="SIM")
        environment.start()
        self.addCleanup(environment.stop)

    def test_recorded_pair_totals_match_the_raw_schedule(self):
        for name, modes in (("practice", ("file", "stream")), ("retained", ("stream", "retained"))):
            with self.subTest(name=name):
                self.check_recording(name, modes)

    def check_recording(self, name, modes):
        report = json.loads((benchmark.market.ROOT / f"docs/certification/load/{name}.json").read_bytes())
        self.assertEqual(report["environment"], "SIM")
        self.assertTrue(report["informational"])
        self.assertEqual(report["pairs"], 8)
        self.assertEqual(report["tickets"], [benchmark._ticket(t) for t in benchmark.TICKETS])
        self.assertEqual(report["snapshots_sha256"], "a45a1cfcf6061f0bd08871aee32823dff0d781212d1c06543c4a1a8925fc1641")
        order = [(i, mode) for i in range(1, 9) for mode in (modes if i % 2 else reversed(modes))]
        self.assertEqual([(s["pair"], s["mode"]) for s in report["samples"]], order)
        for mode in modes:
            samples = [s for s in report["samples"] if s["mode"] == mode]
            self.assertEqual(benchmark._summary(samples, 100), report["summary"][mode])

    def test_real_pair_and_recovery(self):
        report = benchmark.run(pairs=1, rate=100)
        self.assertTrue(report["informational"])
        self.assertEqual(report["label"], "SYNTHETIC_REFERENCE")
        self.assertEqual(report["head"], "ffae75bbfd60d8ffa9730763a2e68600ee4601d522473ef85450b882d8c10603")
        self.assertEqual(report["snapshots_sha256"], "a45a1cfcf6061f0bd08871aee32823dff0d781212d1c06543c4a1a8925fc1641")
        self.assertEqual(report["snapshots_with_history_sha256"],
                         "4a34cf687745e753a6ced1edc77d90b1ab52d3e11b08aa48cb4eaa87e8846956")
        self.assertEqual(set(report["binary_hashes"]), set(benchmark.BINARIES))
        self.assertEqual([s["mode"] for s in report["samples"]], ["file", "stream"])
        for sample in report["samples"]:
            summary = report["summary"][sample["mode"]]
            self.assertEqual(summary["offered"], 5)
            self.assertEqual(summary["completed"], 5)
            self.assertEqual(summary["business_rejections"], 1)
            self.assertEqual(summary["window_ns"], 50_000_000)
            self.assertEqual(summary["achieved_per_s"], 5_000_000_000 // summary["elapsed_ns"])
            for metric in ("service_ns", "response_ns", "reset_ns", "retry_ns", "resume_ns", "replay_ns"):
                self.assertGreater(summary[metric]["p50"], 0)
                self.assertGreaterEqual(summary[metric]["p99.9"], summary[metric]["p50"])
        self.assertEqual(report, json.loads(json.dumps(report)))

    def test_retained_cli_reopens_the_same_desk_outside_the_schedule(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "retained.json"
            args = ["benchmark", "--retained", "--pairs", "2", "--rate", "100", "--output", str(output)]
            with patch.object(sys, "argv", args):
                benchmark.main()
            report = json.loads(output.read_text())
        self.assertEqual(report["schema"], "onemarket.sim.practice-retained.v1")
        self.assertEqual(report["snapshots_sha256"], "a45a1cfcf6061f0bd08871aee32823dff0d781212d1c06543c4a1a8925fc1641")
        self.assertEqual(report["snapshots_with_history_sha256"],
                         "4a34cf687745e753a6ced1edc77d90b1ab52d3e11b08aa48cb4eaa87e8846956")
        self.assertEqual([s["mode"] for s in report["samples"]], ["stream", "retained", "retained", "stream"])
        for mode in ("stream", "retained"):
            samples = [s for s in report["samples"] if s["mode"] == mode]
            summary = report["summary"][mode]
            self.assertEqual(summary, benchmark._summary(samples, 100))
            self.assertEqual((summary["offered"], summary["completed"]), (10, 10))
            self.assertEqual(summary["window_ns"], 100_000_000)
            self.assertEqual(("restart_ns" in summary), mode == "retained")
            for sample in samples:
                self.assertEqual("restart_ns" in sample, mode == "retained")
        self.assertGreater(report["summary"]["retained"]["restart_ns"]["p50"], 0)

    def test_late_dispatch_does_not_hide_wait_or_drain(self):
        rows = [dict(due=i*10_000_000, dispatch=i*20_000_000, reply=(i+1)*20_000_000) for i in range(5)]
        sample = dict(scheduled_ns=rows, reset_ns=1, retry_ns=2, resume_ns=3, replay_ns=4)
        result = benchmark._summary([sample], 100)
        self.assertEqual(result["service_ns"]["max"], 20_000_000)
        self.assertEqual(result["wait_ns"]["max"], 40_000_000)
        self.assertEqual(result["response_ns"]["max"], 60_000_000)
        self.assertEqual(result["drain_ns"], 50_000_000)
        self.assertEqual(result["achieved_per_s"], 50)
        rows[1]["due"] += 1
        with self.assertRaisesRegex(ValueError, "scheduled"):
            benchmark._summary([sample], 100)
        rows.pop()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            benchmark._summary([sample], 100)

    def test_divergent_snapshots_abort_even_with_matching_head(self):
        def change_depth(quotes, mode, pair, rate):
            return [dict(head="same", depth=mode)], {}

        with patch.object(benchmark.market, "build_market", return_value={}), \
                patch.object(benchmark, "_sample", change_depth), self.assertRaisesRegex(ValueError, "diverged"):
            benchmark.run(pairs=1)

    def test_history_drift_alone_invalidates_the_pair(self):
        def changed_events(quotes, mode, pair, rate):
            return [dict(head="same", order_events=[dict(sequence=1 if mode == "file" else 2)])], {}

        with patch.object(benchmark.market, "build_market", return_value={}), \
                patch.object(benchmark, "_sample", changed_events), self.assertRaisesRegex(ValueError, "diverged"):
            benchmark.run(pairs=1)

    def test_invalid_runs_do_not_start_the_simulator(self):
        with patch.object(benchmark.market, "build_market") as build:
            for pairs, rate in [(0, 10), (21, 100), (1, 0), (1, 10001)]:
                with self.assertRaises(ValueError):
                    benchmark.run(pairs, rate)
            with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaises(benchmark.practice.PracticeError):
                benchmark.run()
            build.assert_not_called()

    def test_output_cannot_overwrite_a_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "sample.json"
            with patch.object(sys, "argv", ["benchmark", "--output", str(output)]), \
                    patch.object(benchmark, "run", return_value={"verified": True}) as run:
                benchmark.main()
                with self.assertRaises(SystemExit), redirect_stderr(StringIO()):
                    benchmark.main()
                run.assert_called_once()
                self.assertEqual(json.loads(output.read_text()), {"verified": True})


if __name__ == "__main__":
    unittest.main()
