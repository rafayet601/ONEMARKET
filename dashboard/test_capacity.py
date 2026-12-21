"""Cross-check the recorded capacity exercises and the paired replay measurements."""
import json
from pathlib import Path
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
REPORTS = ROOT / "docs/certification/load"


def report(name):
    return json.loads((REPORTS / f"amend-{name}.json").read_bytes())


class CapacityRecords(TestCase):
    def test_same_receipts_and_workers_across_controller_versions(self):
        before, after = report("single"), report("grouped")
        for key in ("schema", "informational", "label", "market", "result"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(before["label"], "SYNTHETIC_REFERENCE")
        self.assertIs(after["informational"], True)
        self.assertEqual(before["schema"], "onemarket.sim.desk-capacity.v1")
        self.assertNotEqual(before["binaries"]["sessionctl"], after["binaries"]["sessionctl"])
        for program in ("continuous-book", "risk-gateway"):
            self.assertEqual(before["binaries"][program], after["binaries"][program])
        expected = dict(posted=512, denied=1, changed=508, canceled=512, refused=2,
                        receipts=1023, working_hold_minor=2329400, released_minor=2329400)
        self.assertEqual({k: after["result"][k] for k in expected}, expected)
        for data in (before, after):
            self.assertEqual(len(data["runs_ns"]), 2)
            for run in data["runs_ns"]:
                self.assertEqual(set(run), {"post_512", "replace_508", "halt_512", "restart_working", "restart_halted"})
                self.assertTrue(all(type(v) is int and v > 0 for v in run.values()))

    def test_pairs_cover_both_heads_and_execution_orders(self):
        checked, other, measurements = report("grouped"), report("single"), report("replay-pairs")
        self.assertEqual(measurements["label"], "SYNTHETIC_REFERENCE")
        self.assertIs(measurements["informational"], True)
        self.assertEqual(measurements["binaries"], dict(
            per_wave=other["binaries"]["sessionctl"], grouped=checked["binaries"]["sessionctl"]))
        self.assertEqual(len(measurements["pairs"]), 4)
        for state, count in (("working", 1022), ("halted", 1023)):
            first, repeat = [r for r in measurements["pairs"] if r["mode"] == state]
            self.assertEqual(first["order"], ["per_wave", "grouped"])
            self.assertEqual(repeat["order"], list(reversed(first["order"])))
            self.assertEqual(first["response_sha256"], repeat["response_sha256"])
            for row in (first, repeat):
                self.assertRegex(row["response_sha256"], "^[0-9a-f]{64}$")
                self.assertEqual(row["head"], checked["result"][state+"_head"])
                self.assertEqual(row["records"], count)
                self.assertEqual(set(row["elapsed_ns"]), set(measurements["binaries"]))
                self.assertTrue(all(type(v) is int and v > 0 for v in row["elapsed_ns"].values()))
                # Elapsed time varies by host. Never assert a speedup here.
