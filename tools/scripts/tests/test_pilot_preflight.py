"""SIM host probes with no actual listeners, browsers, builds or dependencies."""
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
import os
from pathlib import Path
import socket
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pilot_preflight as preflight


class PilotPreflight(unittest.TestCase):
    def setUp(self):
        def start(patcher):
            self.addCleanup(patcher.stop)
            return patcher.start()

        start(patch.dict(os.environ, ONEMARKET_ENV="SIM", ONEMARKET_TEST_LOOPBACK="1",
                         MARKETS_PYTHON="private path/python"))
        start(patch.object(sys, "platform", "linux"))
        self.machine = start(patch.object(preflight.platform, "machine", return_value="x86_64"))
        self.which = start(patch.object(preflight.shutil, "which", return_value="/bin/chromium"))
        self.socket = start(patch.object(socket, "socket"))
        self.listener = self.socket.return_value.__enter__.return_value
        self.run = start(patch.object(subprocess, "run"))
        self.history = preflight.pin("tools/replayctl/requirements.txt", "chdb-core")
        self.markets = preflight.pin("dashboard/requirements-markets.txt", "websockets")
        self.dom = "<html><head></head><body>SIM 42</body></html>"
        self.tap = "TAP version 13\n# Subtest: preflight\nok 1 - preflight\n# pass 1\n"

    def results(self, *values):
        self.run.side_effect = [
            subprocess.CompletedProcess([], 0, value) if isinstance(value, str) else value
            for value in values
        ]
        output = StringIO()
        with redirect_stdout(output), redirect_stderr(output):
            status = preflight.main()
        return status, output.getvalue()

    def test_requires_sim_and_loopback_opt_in_before_any_probe(self):
        for env, opt in [("DEV", "1"), ("", "1"), ("SIM", "0"), ("SIM", "")]:
            with self.subTest(env=env, opt=opt), patch.dict(os.environ, ONEMARKET_ENV=env,
                                                            ONEMARKET_TEST_LOOPBACK=opt):
                self.assertEqual(self.results()[0], 2)
        self.run.assert_not_called()
        self.socket.assert_not_called()
        self.which.assert_not_called()

    def test_local_checks_use_selected_interpreter_and_ephemeral_loopback_only(self):
        status, log = self.results("ext4", self.history, self.markets, self.dom, self.tap)
        self.assertEqual(status, 0, log)
        self.assertIn("prerequisites only", log)
        self.assertEqual(log.count("OK "), 6)
        stat, history, markets, browser, node = self.run.call_args_list
        self.assertEqual(stat.args[0], ["stat", "-f", "-c", "%T", "."])
        self.assertEqual(history.kwargs["env"]["PYTHONPATH"], str(Path("build/md-python").absolute()))
        self.assertEqual(markets.args[0][:3], ["private path/python", "-B", "-c"])
        self.assertIn("_serve()", markets.args[0][-1])
        self.assertIn("--dump-dom", browser.args[0])
        self.assertIn("--test-reporter=tap", node.args[0])
        self.socket.assert_called_once_with(socket.AF_INET, socket.SOCK_STREAM)
        self.listener.bind.assert_called_once_with(("127.0.0.1", 0))
        self.listener.listen.assert_called_once_with(1)
        self.socket.return_value.__exit__.assert_called_once()

    def test_linux_with_incompatible_wheel_architecture_still_checks_other_prerequisites(self):
        self.machine.return_value = "aarch64"
        status, log = self.results(self.history, self.markets, self.dom, self.tap)
        self.assertEqual(status, 1)
        self.assertIn("chdb-core wheel requires x86-64, found aarch64", log)
        self.assertEqual(log.count("OK "), 5)

    def test_headless_browser_uses_a_private_local_page_and_profile(self):
        def launch(args, **options):
            self.assertEqual(options["timeout"], 10)
            self.assertTrue(options["check"])
            self.assertEqual(args[:5], ["/bin/chromium", "--headless", "--disable-background-networking",
                                        "--no-first-run", "--disable-extensions"])
            profile = Path(args[5].removeprefix("--user-data-dir="))
            self.assertEqual(profile.name, "profile")
            self.assertEqual(profile.parent.stat().st_mode & 0o077, 0)
            page = profile.parent / "probe.html"
            self.assertEqual(args[6:], ["--dump-dom", page.as_uri()])
            self.assertIn("document.body.textContent", page.read_text())
            self.assertNotIn("SIM 42", page.read_text())
            return subprocess.CompletedProcess(args, 0, self.dom)

        self.run.side_effect = launch
        preflight.browser()
        profile = Path(self.run.call_args.args[0][5].removeprefix("--user-data-dir="))
        self.assertFalse(profile.parent.exists())

    def test_browser_failure_timeout_and_missing_javascript_do_not_pass(self):
        for response, reason in ((subprocess.CalledProcessError(-6, ["chrome"]), "browser failed (-6)"),
                                 (subprocess.TimeoutExpired(["chrome"], 10), "TimeoutExpired"),
                                 ("<html><body></body></html>", "JavaScript marker")):
            with self.subTest(reason=reason):
                status, log = self.results("ext4", self.history, self.markets, response, self.tap)
                self.assertEqual(status, 1)
                self.assertIn(reason, log)
                self.assertEqual(log.count("OK "), 5)
                command = self.run.call_args_list[-2].args[0]
                self.assertFalse(Path(command[5].removeprefix("--user-data-dir=")).parent.exists())

    def test_reports_all_blockers_after_command_failures(self):
        self.which.return_value = None
        self.listener.bind.side_effect = PermissionError("bind denied")
        status, log = self.results(FileNotFoundError(), "unmatched pin",
                                   subprocess.CalledProcessError(11, ["python"]),
                                   subprocess.TimeoutExpired(["node"], 10))
        self.assertEqual(status, 1)
        self.assertEqual(log.count("BLOCKED "), 6, log)
        for reason in ("chdb-core==", "Python is too old", "chromium executable", "TimeoutExpired", "bind denied"):
            self.assertIn(reason, log)
        self.listener.listen.assert_not_called()
        self.socket.return_value.__exit__.assert_called_once()

    def test_wrong_platform_missing_dependency_and_non_tap_output(self):
        with patch.object(sys, "platform", "darwin"):
            status, log = self.results(self.history, subprocess.CalledProcessError(1, ["python"]), self.dom, "ok")
        self.assertEqual(status, 1)
        self.assertEqual(log.count("BLOCKED "), 3, log)
        for reason in ("Linux required", f"websockets=={self.markets}", "TAP 13"):
            self.assertIn(reason, log)

    def test_wrong_markets_version_and_listen_failure(self):
        self.listener.listen.side_effect = PermissionError("listen denied")
        status, log = self.results("ext4", self.history, "0.0", self.dom, self.tap)
        self.assertEqual(status, 1)
        self.assertIn(f"expected websockets=={self.markets}", log)
        self.assertIn("listen denied", log)
        self.assertEqual(log.count("BLOCKED "), 2)
