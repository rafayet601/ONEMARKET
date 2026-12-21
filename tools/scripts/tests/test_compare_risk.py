"""Offline tests of paired OMS schedules, worker provenance and evidence."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import compare_risk as bench


def trace(service):
    lines = ["=== RUN   TestOpenLoopRisk"]
    for name, (rate, burst, routed) in bench.CASES.items():
        setup = 777 if name == "oms_warm" else 0
        rows = []
        for i in range(2000):
            due = i // burst * burst * 1_000_000_000 // rate
            start = due + 7 + i % burst * service
            rows.append([due, start, start + service])
        lines.append(f"SAMPLES {name} {rate} {burst} {routed} {setup} " + json.dumps(rows))
    return ("\n".join([*lines, "--- PASS: TestOpenLoopRisk (0.50s)", "PASS", ""])).encode()


class RiskComparison(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve()
        self.old, self.new = self.folder / "old", self.folder / "new"
        self.worker = self.folder / "cpp/risk_gateway/risk-gateway"
        self.batch = self.folder / "sim/batch.json"
        for path in (self.old, self.new, self.worker, self.batch):
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(path.name.encode())
        for mock in (patch.dict(os.environ, ONEMARKET_ENV="SIM"),
                     patch.multiple(bench, CPP=self.folder / "cpp", FIX=self.folder),
                     patch.object(bench, "host", return_value={})):
            mock.start()
            self.addCleanup(mock.stop)

    def compare(self, pairs=6):
        with patch.object(bench, "machine_info", return_value={"cpu": "synthetic"}):
            return bench.compare(self.old, self.new, pairs, self.folder)

    def test_balanced_pairs_and_raw_timestamps(self):
        old, new = trace(100), trace(90)
        with patch.object(bench.subprocess, "check_output", side_effect=[old, new, new, old] * 3) as run:
            result = self.compare()
        self.assertEqual([c.args[0][0] for c in run.call_args_list], [self.old, self.new, self.new, self.old] * 3)
        for call, trial in zip(run.call_args_list, result["trials"]):
            self.assertEqual(call.kwargs["cwd"], "go/oms")
            self.assertEqual(call.args[0][1:], ["-test.v", "-test.run", "^TestOpenLoopRisk$"])
            self.assertEqual(call.kwargs["env"]["ONEMARKET_PROBE"], "samples")
            self.assertEqual(call.kwargs["env"]["ONEMARKET_ENV"], "SIM")
            self.assertEqual(bench.digest(self.folder.joinpath(trial["log"]).read_bytes()), trial["sha256"])
            profiles = trial["profiles"]
            self.assertEqual(profiles["oms_warm"]["warmup_ns"], 777)
            self.assertEqual(profiles["reconnect_retry"]["duplicate_replies"], 1999)
            self.assertEqual(profiles["risk_outage"]["refused"], 2000)
            self.assertEqual(profiles["risk_reject"]["achieved_per_s"], 100000)
            self.assertEqual(profiles["oms_risk"]["wait_ns"]["p99.9"], 7)
        paired = result["paired_p99_ns"]["opening_burst"]
        self.assertEqual(paired["service_ns"], dict(baseline_median=100, candidate_median=90,
                                                   median_paired_delta=-10, candidate_lower_pairs=6))
        self.assertEqual(paired["response_ns"]["baseline_median"], 5007)
        self.assertEqual(paired["response_ns"]["median_paired_delta"], -500)
        self.assertEqual(bench.median([-3, -1, -2, -5, 1, 7]), -2)

    def test_queue_delay_and_the_only_routed_retry_are_accounted_separately(self):
        lines = trace(100).decode().splitlines()
        for name in ("oms_warm", "reconnect_retry"):
            i = 1 + list(bench.CASES).index(name)
            header, bracket, data = lines[i].partition("[")
            rows = json.loads(bracket + data)
            if name == "oms_warm":
                # Exactly on target, then one nanosecond over. Service is unchanged.
                for row, delay in zip(rows[-2:], (250000, 250001)):
                    row[1:] = [row[0] + delay - 100, row[0] + delay]
            else:
                rows[0][2] = rows[0][1] + 8000
            lines[i] = header + json.dumps(rows)
        profiles = bench.parse("\n".join(lines).encode())
        self.assertEqual(profiles["oms_warm"]["responses_over_objective"], 1)
        self.assertFalse(profiles["oms_warm"]["above_objective"])
        retry = profiles["reconnect_retry"]
        self.assertEqual(retry["first_route_service_ns"], 8000)
        self.assertEqual(retry["duplicate_service_ns"]["max"], 100)
        self.assertEqual(retry["service_ns"]["max"], 8000)
        self.assertNotIn("responses_over_objective", retry)

    def test_changed_earlier_trial_prevents_report(self):
        raw = trace(100)
        first = self.folder / "001-baseline.log"

        def change_prior_log(*args, **kwargs):
            if first.exists():
                first.write_bytes(b"changed")
            return raw

        with patch.object(bench.subprocess, "check_output", side_effect=change_prior_log), \
                self.assertRaisesRegex(ValueError, "risk log changed"):
            self.compare()

    def test_invalid_profile_schedule_and_missing_success(self):
        raw = trace(100)
        for old, new in ((b"PASS\n", b"FAIL\n"), (b"--- PASS:", b"--- SKIP:"),
                         (b"oms_warm", b"oms_risk"), (b"20000 50", b"20000 1"),
                         (b"100000 1 1", b"100000 1 0"), (b"777 [", b"0 ["),
                         (b"[0, 7, 107]", b"[true, 7, 107]"), (b"[0, 7, 107]", b"[1, 7, 107]"),
                         (b"[0, 7, 107]", b"[0, 7, 6]"), (b"[0, 7, 107], ", b"")):
            with self.subTest(old=old, new=new), self.assertRaises(ValueError):
                bench.parse(raw.replace(old, new, 1))
        for bad in (raw + b"PASS\n", raw.split(b"\n", 2)[2], raw.splitlines()[1]):
            with self.assertRaises(ValueError):
                bench.parse(bad)

    def test_sim_distinct_binaries_and_stable_inputs(self):
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaisesRegex(ValueError, "SIM"):
            self.compare()
        for pairs in (4, 7, 102):
            with self.assertRaisesRegex(ValueError, "even number"):
                self.compare(pairs)
        for path in (self.old, self.new, self.worker, self.batch):
            def changed(*args, **kwargs):
                path.write_bytes(path.read_bytes() + b"!")
                return b""
            with patch.object(bench.subprocess, "check_output", side_effect=changed), \
                    self.assertRaisesRegex(ValueError, "changed during"):
                self.compare()
        self.new.write_bytes(self.old.read_bytes())
        with self.assertRaisesRegex(ValueError, "identical"):
            self.compare()

    def test_metadata_requires_matching_oms_builds(self):
        (self.folder / "compile_commands.json").write_text(
            '[{"file":"/risk_gateway/main.cpp","command":"c++ -O3 risk"}]')
        binaries = {"baseline": self.old, "candidate": self.new}
        info = "old: go1.27\n\tpath\tonemarket/go/oms.test\n\tbuild\tGOOS=darwin\n"
        with patch.object(bench.subprocess, "check_output", return_value=info):
            machine = bench.machine_info(binaries)
            self.assertEqual(machine["compile_command"], "c++ -O3 risk")
            self.assertEqual(machine["go"]["version"], "go1.27")
        for other in ("", info.replace("oms", "another"), info.replace("1.27", "1.26"),
                      info + "\tbuild\t-race=true\n"):
            with patch.object(bench.subprocess, "check_output", side_effect=[info, other]), \
                    self.assertRaises(ValueError):
                bench.machine_info(binaries)
