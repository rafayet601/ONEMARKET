"""Post-clearance service contracts. Docker is always mocked in this suite."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests/integration"))
import isolated
import postgres_roundtrip as smoke


class PostgresSmoke(unittest.TestCase):
    def setUp(self):
        self.approved = isolated.image_scan.targets(False, True)
        self.calls = []
        self.fail = self.project = self.record = None
        for ctx in (patch.dict(os.environ, ONEMARKET_ENV="SIM", DOCKER_HOST="unix:///fake"),
                    patch.object(isolated.image_scan, "clearance", return_value=self.approved),
                    patch.object(isolated.image_scan, "disk"),
                    patch.object(subprocess, "run", side_effect=self.docker),
                    redirect_stdout(StringIO())):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def docker(self, command, *, input, timeout, capture_output, check, env):
        self.assertTrue(check and capture_output and 0 < timeout <= 180)
        self.assertFalse(any(key.startswith("COMPOSE_") for key in env))
        action = command[1]
        output = b""
        if action == "context":
            output = b"unix:///fake\n"
        elif action == "compose":
            self.project = self.project or command[3]
            self.assertRegex(self.project, r"^onemarket-pg-check-[a-f0-9]{32}$")
            self.assertEqual(self.project, command[3])
            cfg = json.loads(Path(command[5]).read_bytes())
            self.assertEqual(list(cfg["services"]), ["postgres"])
            self.assertTrue(cfg["networks"]["default"]["internal"])
            self.assertNotIn("volumes", cfg)
            pg = cfg["services"]["postgres"]
            self.assertEqual(pg["volumes"], ["/var/lib/postgresql/data"])
            self.assertEqual(pg["user"], "1001:1001")
            self.assertEqual(pg["image"], self.approved["postgres-amd64"][0])
            self.assertNotIn("ports", pg)
            self.assertNotIn(pg["environment"]["POSTGRES_PASSWORD"], " ".join(command))
            action = command[6]
            if action == "ps" and self.fail == "collision":
                output = b"already running"
            if action == "up":
                for flag in ("--no-recreate", "--no-build", "--wait"):
                    self.assertIn(flag, command)
            if action == "exec":
                self.assertIn("ON_ERROR_STOP=1", command[-1])
                if b"server_version_num" in input:
                    action = "version"
                    output = b"160000\n" if self.fail == "version-drift" else b"170012\n"
                elif b"INSERT" in input:
                    action = "write"
                    self.assertIn(b"COMMIT;", input)
                    self.record = input.split(b"'")[1]
                else:
                    action = "read"
                    output = b"" if self.fail == "loss" else self.record + b"\n"
            if action == "down":
                self.assertIn("--volumes", command)
                self.assertNotIn("--remove-orphans", command)
        self.calls.append(action)
        if action == self.fail:
            raise subprocess.TimeoutExpired(command, timeout)
        return subprocess.CompletedProcess(command, 0, stdout=output)

    def test_restart_and_cleanup(self):
        smoke.roundtrip()
        self.assertEqual(self.calls, ["context", "info", "ps", "up", "version", "write",
                                      "stop", "up", "read", "down"])

    def test_no_docker_before_clearance(self):
        isolated.image_scan.clearance.side_effect = ValueError("STOP-LINE")
        with self.assertRaisesRegex(ValueError, "STOP-LINE"):
            smoke.roundtrip()
        self.assertFalse(self.calls)

    def test_reject_pin_drift_and_project_reuse(self):
        with self.assertRaisesRegex(ValueError, "changed after clearance"):
            smoke.isolated_service({k: ("wrong", *v[1:]) for k, v in self.approved.items() if v})
        self.fail = "collision"
        with self.assertRaisesRegex(ValueError, "existing project"):
            smoke.roundtrip()
        self.assertEqual(self.calls, ["context", "info", "ps"])

    def test_failure_paths(self):
        for self.fail in ("version-drift", "write", "stop", "up", "loss", "down"):
            self.calls.clear()
            self.project = self.record = None
            with self.subTest(stage=self.fail), self.assertRaises((ValueError, subprocess.TimeoutExpired)):
                smoke.roundtrip()
            self.assertEqual(self.calls[-1], "down")

    def test_replacement_volume_isolation(self):
        services = isolated.lint_pins.load(isolated.ROOT, "deploy/docker-compose.yml")["services"]
        for name, mount in (("kafka", "kafka43-qw-data:/var/lib/kafka"),
                            ("postgres", "postgres17-qw-data:/var/lib/postgresql/data")):
            self.assertEqual(services[name]["volumes"], [mount])
            self.assertEqual(services[name]["user"], "1001:1001")
            self.assertEqual(services[name]["cap_drop"], ["ALL"])
            self.assertTrue(all(port.startswith("127.0.0.1:") for port in services[name]["ports"]))
