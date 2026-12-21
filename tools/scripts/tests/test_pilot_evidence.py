"""Offline verification of pilot collection. No binds, browsers or builds."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pilot_evidence as pilot


def unit_log(module, cls, qualified=True):
    tests = re.findall(r"^    (?:async )?def (test_\w+)\(", Path(f"dashboard/{module}.py").read_text(), re.M)
    cases = "".join(f"{name} (dashboard.{module}.{cls}{'.'+name if qualified else ''}) ... ok\n"
                    for name in sorted(tests))
    return cases + f"\n{'-'*70}\nRan {len(tests)} tests in 0.040s\n\nOK\n"


def practice_log():
    names = re.findall(r"^test\('([^']+)'", Path("dashboard/test_app.js").read_text(), re.M)
    cases = ""
    for i, name in enumerate(names, 1):
        cases += (f"# Subtest: {name}\nok {i} - {name}\n  ---\n"
                  "  duration_ms: 177.535667\n  type: 'test'\n  ...\n")
        if name == pilot.CONNECTED:
            cases += pilot.LOOPBACK + "\n"
    n = len(names)
    return (f"TAP version 13\n{cases}1..{n}\n# tests {n}\n# suites 0\n# pass {n}\n"
            "# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n# duration_ms 1.234\n")


def trial_log():
    # Replay historical reports entirely in memory to exercise the Linux parser.
    lines = ["SYNTHETIC_REFERENCE Linux process recovery on ext4 in build/receipts/linux.fake"]
    for marker, sample, settled in [(256, "restart", 0), (768, "partial", 255)]:
        report = pilot.read(pilot.recovery.BASELINE.with_name(f"receipts-512-{sample}.json"))
        # As in test_linux_recovery, the early signal can arrive after the requested marker.
        report["restart"]["requested_after"] = marker
        report["settled_at_interruption"] = settled
        report["host"]["os"] = "Linux"
        report["filesystem"] = "ext4"
        lines.extend([json.dumps(report),
                      f"Verified build/receipts/linux.fake/{marker} {report['restart']['visible_revisions']} "
                      f"revisions, {report['settled_at_interruption']} trades settled before restart, "
                      f"recovered {report['receipt_head']}"])
    return "\n".join(lines) + "\n"


class PilotEvidence(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.pages = [self.root / f"{i}.html" for i in range(3)]
        for page in self.pages:
            page.write_text("sample")
        for setup in (patch.object(pilot, "BASE", self.root / "runs"), patch.object(pilot, "PAGES", self.pages),
                      patch.object(sys, "platform", "linux"),
                      patch.dict(os.environ, ONEMARKET_ENV="SIM", ONEMARKET_TEST_LOOPBACK="1",
                                 MARKETS_PYTHON="/python markets")):
            setup.start()
            self.addCleanup(setup.stop)
        self.logs = [unit_log("api_listener_test", "ReaderListener", False), practice_log(),
                     "\n".join(pilot.BROWSER), unit_log("markets_server_test", "MarketsTransport"),
                     pilot.RESUME, trial_log()]

    def run_collector(self, responses):
        stream = StringIO()
        with patch.object(subprocess, "run", side_effect=responses) as run, redirect_stdout(stream):
            status = pilot.main()
        self.assertEqual(run.call_count, 6)
        path = Path(stream.getvalue().splitlines()[-1])
        report = pilot.read(path)
        self.assertEqual(status, 0 if report["complete"] else 1)
        self.assertFalse(report["release_authorized"])
        return path.parent, report

    def test_non_sim_or_missing_opt_in_stops_before_collection(self):
        for env, loopback in [("LIVE", "1"), ("SIM", "0")]:
            with patch.dict(os.environ, ONEMARKET_ENV=env, ONEMARKET_TEST_LOOPBACK=loopback), \
                    patch.object(subprocess, "run") as run, self.assertRaises(ValueError):
                pilot.main()
            run.assert_not_called()
            self.assertFalse(pilot.BASE.exists())

    def test_complete_run_uses_one_command_per_stage_and_private_fresh_logs(self):
        folders = set()
        for _ in range(2):
            logs = iter(self.logs)

            def success(cmd, stdout, **kwargs):
                self.assertNotIn("FORCE_COLOR", kwargs["env"])
                self.assertEqual(kwargs["env"]["NO_COLOR"], "1")
                stdout.write(next(logs).encode())
                return subprocess.CompletedProcess(cmd, 0)

            with patch.dict(os.environ, FORCE_COLOR="1"):
                folder, report = self.run_collector(success)
            folders.add(folder)
            self.assertTrue(report["complete"], report["stages"])
            self.assertEqual(folder.stat().st_mode & 0o077, 0)
            for result in report["stages"]:
                self.assertEqual(result["sha256"], pilot.digest(folder.joinpath(result["log"]).read_bytes()))
                self.assertNotIn("make", result["command"])
                if result["name"].startswith("test-markets"):
                    self.assertEqual(result["command"][0], "/python markets")
        self.assertEqual(len(folders), 2)

    def test_failures_continue_and_exit_zero_alone_never_passes(self):
        events = iter([FileNotFoundError(), subprocess.TimeoutExpired("node", 600), 2, 0, 0, 0])

        def failure(cmd, stdout, **kwargs):
            code = next(events)
            if isinstance(code, Exception):
                raise code
            stdout.write(self.logs[2].encode())
            return subprocess.CompletedProcess(cmd, code)

        _, report = self.run_collector(failure)
        self.assertFalse(report["complete"])
        self.assertTrue(all(not r["verified"] and "error" in r for r in report["stages"]))

    def test_nonzero_exit_overrides_complete_output_and_later_checks_continue(self):
        logs = iter(self.logs)

        def failure(cmd, stdout, **kwargs):
            stdout.write(next(logs).encode())
            code = 1 if cmd[-1] == "dashboard.markets_browser_reconnect" else 0
            return subprocess.CompletedProcess(cmd, code)

        _, report = self.run_collector(failure)
        self.assertFalse(report["complete"])
        self.assertEqual([r["verified"] for r in report["stages"]], [True, True, True, True, False, True])
        self.assertEqual(report["stages"][4]["exit_code"], 1)

    def test_mixed_results_never_verify_even_with_zero_exit_codes(self):
        api, tap, browser, markets, resume, linux = self.logs
        logs = iter(["FAILED (errors=1)\n" + api, tap + "# fail 1\n",
                     "INCOMPLETE Tab hidden\n" + browser, markets.replace("... ok", "... skipped", 1) + markets,
                     resume + "\nINCOMPLETE Tab hidden", linux + "INCOMPLETE\n"])

        def mixed(cmd, stdout, **kwargs):
            stdout.write(next(logs).encode())
            return subprocess.CompletedProcess(cmd, 0)

        _, report = self.run_collector(mixed)
        self.assertFalse(report["complete"])
        self.assertTrue(all(r["exit_code"] == 0 and not r["verified"] and "error" in r for r in report["stages"]))

    def test_verbose_unittest_accepts_real_runner_and_both_id_formats(self):
        # Exercise the installed reporter without importing the listener or opening a socket.
        module = "api_listener_test"
        methods = re.findall(r"^    def (test_\w+)\(", Path(f"dashboard/{module}.py").read_text(), re.M)
        case = type("ReaderListener", (unittest.TestCase,), dict.fromkeys(methods, lambda self: None))
        case.__module__ = f"dashboard.{module}"
        stream = StringIO()
        with patch.dict(os.environ, NO_COLOR="1", PYTHON_COLORS="0"):
            suite = unittest.defaultTestLoader.loadTestsFromTestCase(case)
            unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
        check = pilot.stages()[0][2]
        check(stream.getvalue())
        check(unit_log(module, "ReaderListener", qualified=False))
        check(unit_log(module, "ReaderListener", qualified=True))

    def test_unittest_rejects_spliced_skips_wrong_ids_and_invalid_summaries(self):
        api, _, _, markets, _, _ = self.logs
        first = api.splitlines()[0]
        failed = first.replace("... ok", "... skipped 'requires explicit TCP loopback opt-in'")
        for log in (failed + "\n" + api, first + "\n" + api, api.replace("ReaderListener", "Other"),
                    api.replace("0.040s", "..s"), re.sub("Ran [0-9]+", "Ran 0", api),
                    api.replace("-" * 70, ""), "Ran 1 test in 0.001s\n\nOK (skipped=1)\n" + api,
                    api.replace("... ok", "... ERROR", 1), api + "OK\n"):
            with self.subTest(log=log), self.assertRaises(ValueError):
                pilot.stages()[0][2](log)
        with self.assertRaises(ValueError):
            pilot.stages()[3][2](markets.replace(".test_real_loopback)", ".test_other)"))

    def test_tap_formats_and_strict_case_and_summary_validation(self):
        tap = self.logs[1]
        legacy = tap.replace("  type: 'test'\n", "")
        for log in (tap, legacy, legacy.replace("# suites 0\n", "")):
            pilot.check_practice(log)
        moved = tap.replace(pilot.LOOPBACK + "\n", "").replace("  ...\n", f"  ...\n{pilot.LOOPBACK}\n", 1)
        for log in (moved, tap.replace("TAP version 13\n", ""), tap.replace("ok 1 -", "ok 01 -"),
                    tap.replace("# Subtest:", "# Subtest: other", 1), tap.replace("  ...\n", "", 1),
                    tap.replace("\n  ---", " # SKIP no listener\n  ---", 1),
                    tap.replace("\n  ---", " # TODO pending\n  ---", 1),
                    tap.replace("# Subtest:", "    not ok 1 - nested\n# Subtest:", 1),
                    tap.replace("# Subtest:", "Bail out! failed\n# Subtest:", 1),
                    tap.replace("1..", "1..0 # SKIP\n1..", 1), tap.replace("# tests", "# fail 1\n# tests", 1),
                    tap.replace("# cancelled 0", "# cancelled 1"), tap.replace("# suites 0", "# suites 1"),
                    tap.replace("# duration_ms 1.234\n", ""), tap.replace("# duration_ms 1.234", "# duration_ms ."),
                    tap + "1..0\n", tap + "not ok\n"):
            with self.subTest(log=log), self.assertRaises(ValueError):
                pilot.check_practice(log)

    def test_browser_verdicts_are_exact_even_with_chrome_diagnostics(self):
        diagnostic = ("[101:202:1220/010203.123456:ERROR:dbus/bus.cc:407] Failed to connect to the bus\n"
                      "Created TensorFlow Lite XNNPACK delegate for CPU.\n")
        pilot.check_browser(diagnostic + pilot.RESUME + "\n", [pilot.RESUME])
        for index in (2, 4):
            for line in ("INCOMPLETE Tab hidden", " SKIP unavailable", "error", "not ok 1", "PASS", "FAIL"):
                with self.subTest(index=index, line=line), self.assertRaises(ValueError):
                    pilot.stages()[index][2](line + "\n" + self.logs[index])

    def test_linux_reports_reject_duplicate_fields_and_invalid_numbers(self):
        linux = self.logs[5]
        for key, value in (("original_reply_bytes", "false"), ("settled_at_interruption", "false"),
                           ("requested_after", "256.0"), ("trades", "NaN"), ("schema", '"unexpected"')):
            invalid = re.sub(f'"{key}": [^,}}]+', f'"{key}": {value}', linux, count=1)
            with self.subTest(key=key), self.assertRaises(ValueError):
                pilot.check_recovery(invalid)
        with self.assertRaises(ValueError):
            pilot.check_recovery(linux.replace('"signal":', '"signal": "SIGTERM", "signal":', 1))

    def test_changed_page_or_log_invalidates_successful_run(self):
        logs = iter(self.logs)

        def mutate(cmd, stdout, **kwargs):
            if cmd[-1].endswith("check_linux_recovery.py"):
                self.pages[0].unlink()
                (Path(stdout.name).parent / "test-api-loopback.log").write_text("modified")
            stdout.write(next(logs).encode())
            return subprocess.CompletedProcess(cmd, 0)

        _, report = self.run_collector(mutate)
        self.assertFalse(report["complete"] or report["pages_unchanged"] or report["logs_unchanged"])
        self.assertTrue(all(r["verified"] for r in report["stages"]))

    def test_incomplete_success_markers_are_rejected(self):
        api, tap, browser, markets, resume, linux = self.logs
        for index, log in [(1, tap.replace(pilot.LOOPBACK, "")), (1, tap + pilot.LOOPBACK + "\n"),
                           (0, api.replace("OK", "OK (skipped=1)")), (0, api.replace("... ok", "... skipped")),
                           (1, tap.replace("# skipped 0", "# skipped 1")), (1, tap.replace("# todo 0", "# todo 1")),
                           (1, tap.replace(pilot.CONNECTED, "other")), (1, tap.replace("ok 1 -", "ok 2 -")),
                           (2, browser.splitlines()[0]), (3, markets.replace("test_real_loopback", "test_other")),
                           (4, resume.replace("242", "243")), (4, resume + "\nSKIP"), (5, "\n".join(linux.splitlines()[:3])),
                           (5, linux.replace("SIGKILL", "SIGTERM")), (5, linux.replace("Linux", "Darwin")),
                           (5, linux.replace("Verified", "Attempted"))]:
            with self.subTest(index=index), self.assertRaises(ValueError):
                pilot.stages()[index][2](log)

    def test_linux_report_cannot_substitute_for_current_host(self):
        with patch.object(sys, "platform", "darwin"), self.assertRaises(ValueError):
            pilot.check_recovery(self.logs[-1])
