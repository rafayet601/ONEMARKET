"""Recheck explicitly selected SIM reports without a listener, browser or build."""
from contextlib import ExitStack, redirect_stdout
from hashlib import sha256
from io import StringIO
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch

if __package__:
    from . import test_pilot_evidence as fixtures
else:
    import test_pilot_evidence as fixtures

import pilot_checkpoint as checkpoint


class PilotCheckpoint(unittest.TestCase):
    def setUp(self):
        # Exercise the real collector with synthetic output, without inheriting
        # its tests or writing a summary to the calling CI job.
        self.fx = fixtures.PilotEvidence()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        logs = iter(self.fx.logs)

        def success(command, stdout, **kwargs):
            stdout.write(next(logs).encode())
            return subprocess.CompletedProcess(command, 0)

        with patch.dict(os.environ, PILOT_STEP_SUMMARY="0"):
            self.folder, self.report = self.fx.run_collector(success)
        self.path = self.folder / "report.json"
        self.rows = self.report["stages"]
        self.output = StringIO()
        guards = ExitStack()
        self.addCleanup(guards.close)
        guards.enter_context(patch.dict(os.environ, PILOT_RUN=str(self.folder)))
        guards.enter_context(patch.object(subprocess, "Popen", side_effect=AssertionError("executed a command")))
        guards.enter_context(redirect_stdout(self.output))

    def reject(self, report):
        self.path.write_text(json.dumps(report))
        with self.assertRaises(ValueError):
            checkpoint.main()

    def test_recheck_is_read_only_and_reports_the_selected_digest(self):
        original = {p.name: p.read_bytes() for p in self.folder.iterdir()}
        checkpoint.main()
        self.assertEqual(original, {p.name: p.read_bytes() for p in self.folder.iterdir()})
        self.assertIn(sha256(original["report.json"]).hexdigest(), self.output.getvalue())
        self.assertIn("6/6", self.output.getvalue())

    def test_only_an_explicit_run_in_sim_can_be_selected(self):
        with patch.dict(os.environ, ONEMARKET_ENV="DEV"), self.assertRaises(ValueError):
            checkpoint.main()
        del os.environ["PILOT_RUN"]
        with self.assertRaises(ValueError):
            checkpoint.main()
        alias = self.folder.parent / "run.alias"
        alias.symlink_to(self.folder)
        for candidate in (self.folder.parent, self.folder.parent / "run.missing", alias, self.path):
            with self.subTest(candidate=candidate), patch.dict(os.environ, PILOT_RUN=str(candidate)), \
                    self.assertRaises(ValueError):
                checkpoint.main()

    def test_rechecks_host_and_interpreter_recipe(self):
        with patch.object(sys, "platform", "darwin"), self.assertRaises(ValueError):
            checkpoint.main()
        with patch.dict(os.environ, MARKETS_PYTHON="/another/python"), self.assertRaises(ValueError):
            checkpoint.main()
        self.rows[0]["command"] = ["unrelated-program"]
        self.reject(self.report)

    def test_incomplete_results_never_pass_even_with_valid_log_bytes(self):
        for fields in (dict(complete=False), dict(logs_unchanged=False), dict(pages_unchanged=False),
                       dict(platform="darwin"), dict(release_authorized=True), dict(environment="DEV"),
                       dict(stages=self.rows[:-1]), dict(stages=self.rows[::-1])):
            with self.subTest(field=next(iter(fields))):
                self.reject(dict(self.report, **fields))
        for fields in (dict(verified=False), dict(exit_code=1), dict(exit_code=False),
                       dict(error="TimeoutExpired"), dict(log="../test-api-loopback.log")):
            with self.subTest(fields=fields):
                rows = [dict(self.rows[0], **fields), *self.rows[1:]]
                self.reject(dict(self.report, stages=rows))

    def test_duplicate_verdict_fails_even_if_the_last_value_passes(self):
        self.path.write_text('{"complete": false, ' + self.path.read_text()[1:])
        with self.assertRaises(ValueError):
            checkpoint.main()

    def test_individual_successes_cannot_mask_a_failed_integrity_check(self):
        self.reject(dict(self.report, logs_unchanged=False))
        self.assertIn("INCOMPLETE (6/6", self.output.getvalue())

    def test_reject_redirected_dashboard_even_with_identical_bytes(self):
        alias = self.fx.root / "dashboard"
        alias.symlink_to(self.fx.root, target_is_directory=True)
        pages = [alias.joinpath(p.name) for p in self.fx.pages]
        hashes = {str(p): sha256(p.read_bytes()).hexdigest() for p in pages}
        with patch.object(checkpoint.pilot, "PAGES", pages):
            self.assertFalse(checkpoint.pilot.unchanged(pages[0], hashes[str(pages[0])]))
            self.reject(dict(self.report, pages=hashes))

    def test_changed_log_rejected_with_and_without_refreshing_its_digest(self):
        row = self.rows[4]
        path = self.folder.joinpath(row["log"])
        path.write_text(path.read_text().replace("242", "243"))
        self.reject(self.report)
        row["sha256"] = sha256(path.read_bytes()).hexdigest()
        self.reject(self.report)

    def test_rejects_missing_and_redirected_files_even_with_matching_bytes(self):
        for path in (self.path, self.folder.joinpath(self.rows[0]["log"]), self.fx.pages[-1]):
            with self.subTest(path=path):
                saved = path.rename(path.with_suffix(".saved"))
                with self.assertRaises(ValueError):
                    checkpoint.main()
                path.symlink_to(saved)
                with self.assertRaises(ValueError):
                    checkpoint.main()
                saved.replace(path)

    def test_current_dashboard_must_match_all_recorded_pages(self):
        self.reject(dict(self.report, pages={}))
        self.fx.pages[-1].write_text("new build")
        self.reject(self.report)
