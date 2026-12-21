"""Exercise inventory and live ledger checks without changing human-owned files."""
from copy import deepcopy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import gen_backlog as backlog
from inventory import check_ledger, check_register, read_yaml, unique

ROOT = SCRIPTS.parents[1]


class Inventory(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.program = read_yaml(ROOT / "manifests/program.yaml")
        cls.gates = read_yaml(ROOT / "manifests/unknowns.yaml")["unknowns"]
        cls.tasks = backlog.generate(cls.program, cls.gates)

    def test_live_ledger_and_interfaces(self):
        check_register(ROOT, self.program, self.gates, backlog.PLAN)
        live = json.loads((ROOT / "manifests/status.json").read_text(), object_pairs_hook=unique)
        check_ledger(ROOT, self.tasks, live, backlog.ledger(self.program, self.tasks, live))

    def test_blocked_defaults_and_preservation(self):
        initial = backlog.ledger(self.program, self.tasks, {"tasks": {}})
        for task in self.tasks:
            if task["unknowns"]:
                self.assertEqual(initial["tasks"][task["task_id"]]["status"], "BLOCKED-STAKEHOLDER")
        self.assertEqual(initial["tasks"]["P05-E05-T01"]["status"], "BLOCKED-STAKEHOLDER")
        initial["tasks"]["P00-E03-T02"] = dict(status="STOP-LINE", notes="hold", evidence=["Makefile"])
        self.assertEqual(backlog.ledger(self.program, self.tasks, initial), initial)
        with self.assertRaisesRegex(ValueError, "discard"):
            backlog.ledger(self.program, self.tasks[:-1], initial)

    def test_received_is_not_cleared_and_clearance_does_not_approve(self):
        for status, held in (("OPEN", True), ("RECEIVED", True), ("CLEARED", False)):
            gates = [dict(g, status=status) if g["id"] == "U-010" else g for g in self.gates]
            task = next(t for t in backlog.generate(self.program, gates) if t["task_id"] == "P05-E05-T01")
            self.assertEqual(task["unknowns"], ["U-010"] if held else [])
            self.assertEqual(task["status"], "BLOCKED-STAKEHOLDER" if held else "BACKLOG")

    def test_incomplete_or_inconsistent_gate(self):
        invalid = [self.gates[:-1], self.gates + self.gates[:1]]
        for change in (dict(owner=" "), dict(status="APPROVED"), dict(blocks=["P99-E00"]),
                       dict(blocks=["P00-E02"]), dict(default_behavior=None)):
            invalid.append([dict(self.gates[0], **change), *self.gates[1:]])
        for bad in invalid:
            with self.subTest(gate=bad[0]), self.assertRaises(ValueError):
                check_register(ROOT, self.program, bad, backlog.PLAN)

    def test_missing_evidence_and_unauthorized_state(self):
        fresh = backlog.ledger(self.program, self.tasks, {"tasks": {}})
        for task, status, evidence in (
            ("P05-E05-T01", "REVIEW", ["Makefile"]),
            ("P00-E01-T01", "INVALID", []),
            ("P00-E01-T01", "REVIEW", []),
            ("P00-E01-T01", "REVIEW", ["docs/missing.evidence"]),
            ("P00-E01-T01", "REVIEW", ["../"]),
            ("P00-E01-T01", "REVIEW", [str(ROOT / "README.md")]),
        ):
            live = deepcopy(fresh)
            live["tasks"][task].update(status=status, evidence=evidence)
            with self.subTest(task=task, evidence=evidence), self.assertRaises(ValueError):
                check_ledger(ROOT, self.tasks, live, live)
        with self.assertRaisesRegex(ValueError, "missing tasks"):
            check_ledger(ROOT, self.tasks, dict(fresh, tasks={}), fresh)

    def test_duplicate_register_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sample.yaml"
            path.write_text("gates:\n  - status: OPEN\n    status: CLEARED\n")
            with self.assertRaisesRegex(ValueError, "duplicate key"):
                read_yaml(path)
            with self.assertRaisesRegex(ValueError, "duplicate key"):
                json.loads('{"tasks": {}, "tasks": {}}', object_pairs_hook=unique)

    def test_read_only_check_refuses_drift(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for path in ("tools/scripts/inventory.py", "tools/scripts/gen_backlog.py", "manifests/program.yaml",
                         "manifests/unknowns.yaml", "docs/architecture/context-map.md",
                         "docs/architecture/baseline-inventory.md"):
                root.joinpath(path).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(ROOT.joinpath(path), root.joinpath(path))
            cmd = [sys.executable, "tools/scripts/gen_backlog.py"]
            subprocess.run(cmd, cwd=root, check=True, capture_output=True)
            subprocess.run([*cmd, "--check"], cwd=root, check=True, capture_output=True)
            for name, old, new, message in (
                ("docs/architecture/baseline-inventory.md", "EXT-02", "EXT-20", "context map disagree"),
                ("docs/architecture/context-map.md", "GAP-1 | BHOMS", "GAP-9 | BHOMS", "unknown interface"),
                ("manifests/backlog.yaml", "production_access: false", "production_access: true", "outdated backlog"),
            ):
                path = root.joinpath(name)
                original = path.read_text()
                modified = original.replace(old, new, 1)
                self.assertNotEqual(original, modified)
                path.write_text(modified)
                proc = subprocess.run([*cmd, "--check"], cwd=root, capture_output=True, text=True)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(message, proc.stderr)
                self.assertEqual(path.read_text(), modified)
                path.write_text(original)
