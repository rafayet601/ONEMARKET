"""Portable checks against the two independently retained M4 results."""
from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import check_linux_recovery as drill


class LinuxRecovery(unittest.TestCase):
    def setUp(self):
        self.first = drill.read(drill.BASELINE)
        self.late = drill.read(drill.BASELINE.with_name("receipts-512-partial.json"))

    def test_observed_count_controls_prefix_even_when_signal_arrives_late(self):
        # The archived run had exactly 512 visible files. Simulate a trigger
        # set earlier without changing the observed prefix or reply.
        early = deepcopy(self.first)
        early["restart"]["requested_after"] = 256
        self.assertEqual(drill.verify(early, self.first, 256), 0)
        self.assertEqual(drill.verify(self.late, self.first, 768), 255)
        self.late["restart"]["requested_after"] = 256
        with self.assertRaisesRegex(ValueError, "posting phase"):
            drill.verify(self.late, self.first, 256)

    def test_the_two_trials_cannot_be_reordered_or_repeated(self):
        early = deepcopy(self.first)
        early["restart"]["requested_after"] = 256
        for report, marker in ((self.late, 256), (early, 768)):
            with self.subTest(marker=marker), self.assertRaisesRegex(ValueError, "interruption"):
                drill.verify(report, self.first, marker)

    def test_received_and_expected_heads_cannot_drift_together(self):
        for key in ("portfolio_head", "receipt_head", "settlement_hash"):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "retained"):
                changed = deepcopy(self.late)
                changed[key] = "a" * 64
                if key == "receipt_head":
                    changed["restart"]["recovered_head"] = changed[key]
                drill.verify(changed, self.first, 768)

    def test_historical_reply_must_use_the_head_at_the_observed_revision(self):
        # A correct 768 projection paired with the head from revision 512
        # still has a self-consistent reply digest.
        trial = self.late["restart"]
        trial["prefix_head"] = self.first["restart"]["prefix_head"]
        batches, obligations = drill.bench.schedule(self.first["portfolio_head"], 512, revisions=1024)
        partial = batches[:768]
        scenario = {k: partial[-1][k] for k in ("label", "head", "as_of", "settlement_rule_set_id")}
        rows = {(r["trade_id"], r["leg"]): r for b in partial for r in b["receipts"]}
        scenario["receipts"] = [rows[k] for k in sorted(rows)]
        projection = drill.bench.project(drill.read(drill.OPENING), obligations, scenario)
        reply = dict(sequence=768, head=trial["prefix_head"], projection=projection)
        trial["historical_reply_sha256"] = drill.digest(drill.canonical(reply) + b"\n")
        with self.assertRaisesRegex(ValueError, "prefix"):
            drill.verify(self.late, self.first, 768)

    def test_incomplete_group_cannot_claim_a_successful_restart_trial(self):
        self.late["summary"]["grouped"]["completed"] = 1023
        with self.assertRaisesRegex(ValueError, "grouped"):
            drill.verify(self.late, self.first, 768)

    def test_false_is_not_zero_output_bytes(self):
        self.late["restart"]["original_reply_bytes"] = False
        with self.assertRaises(ValueError):
            drill.verify(self.late, self.first, 768)

    def test_missing_or_changed_interruption_evidence(self):
        for key, value in (("original_reply_bytes", 1), ("signal", "SIGTERM"), ("resumed_revisions", 0),
                           ("visible_revisions", 767), ("prefix_head", "0"*64), ("recovered_head", "1"*64),
                           ("historical_reply_sha256", "2"*64), ("final_reply_sha256", "3"*64)):
            changed = deepcopy(self.late)
            changed["restart"][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                drill.verify(changed, self.first, 768)

    def test_wrong_platform_or_environment_refused_before_creating_directory(self):
        for env, platform in (("DEV", "linux"), ("SIM", "darwin")):
            with patch.dict(drill.os.environ, ONEMARKET_ENV=env), patch.object(sys, "platform", platform), \
                    patch.object(Path, "mkdir") as mkdir, self.assertRaises(ValueError):
                drill.main()
            mkdir.assert_not_called()

    def test_each_trial_retains_its_own_report(self):
        early = deepcopy(self.first)
        early["restart"]["requested_after"] = 256
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(StringIO()), \
                patch.object(drill.bench, "run", side_effect=[early, self.late]) as run:
            drill.run_trials(Path(tmp), "ext2/ext3")
            self.assertEqual(len(run.call_args_list), 2)
            for call, marker, settled in zip(run.call_args_list, (256, 768), (0, 255)):
                self.assertEqual(call.kwargs, dict(pairs=1, trades=512, revisions=1024, grouped_only=True,
                                                   interrupt_after=marker))
                report = drill.read(Path(tmp) / str(marker) / "report.json")
                self.assertEqual(report["settled_at_interruption"], settled)
                self.assertEqual(report["filesystem"], "ext2/ext3")
