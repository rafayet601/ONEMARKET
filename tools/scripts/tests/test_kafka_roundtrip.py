"""Local Docker CLI simulation. No daemon, network, or container required."""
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
import kafka_roundtrip as smoke


class KafkaSmoke(unittest.TestCase):
    def setUp(self):
        self.calls, self.fail, self.message = [], None, None
        self.project, self.topic = None, None
        self.approved = smoke.image_scan.targets(False, True)
        for ctx in (patch.dict(os.environ, {"ONEMARKET_ENV": "SIM", "DOCKER_HOST": "unix:///fake"}),
                    patch.object(smoke.image_scan, "clearance", return_value=self.approved),
                    patch.object(smoke.image_scan, "disk"),
                    patch.object(subprocess, "run", side_effect=self.fake_docker),
                    redirect_stdout(StringIO())):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def fake_docker(self, args, *, timeout, input, check, capture_output, env):
        self.assertEqual(args[0], "docker")
        self.assertTrue(check and capture_output and 0 < timeout <= 240)
        self.assertFalse(any(k.startswith("COMPOSE_") for k in env))
        output = b""
        action = args[1]
        if action == "context":
            output = b"unix:///fake\n"
        elif action == "compose":
            self.assertEqual(args[2], "-p")
            self.project = self.project or args[3]
            self.assertEqual(args[3], self.project)
            self.assertRegex(self.project, "^onemarket-check-[a-f0-9]{32}$")
            config = json.loads(Path(args[5]).read_bytes())
            self.assertEqual(list(config["services"]), ["kafka"])
            self.assertTrue(config["networks"]["default"]["internal"])
            self.assertNotIn("volumes", config)
            broker = config["services"]["kafka"]
            for field in ("volumes", "ports", "build", "container_name"):
                self.assertNotIn(field, broker)
            self.assertEqual(broker["image"], self.approved["kafka-amd64"][0])
            action = args[6]
            if action == "ps" and self.fail == "collision":
                output = b"existing"
            if action == "up":
                self.assertIn("--wait", args)
                self.assertIn("--no-build", args)
            if action == "exec":
                tool = next(arg for arg in args if arg.startswith("/opt/kafka/bin/"))
                action = Path(tool).stem.removeprefix("kafka-")
                if action == "topics":
                    action = "create" if "--create" in args else "delete"
                if action != "broker-api-versions":
                    topic = args[args.index("--topic") + 1]
                    self.topic = self.topic or topic
                    self.assertEqual(self.topic, topic)
                if action == "create":
                    self.assertEqual(args[args.index("--partitions")+1], "1")
                    self.assertEqual(args[args.index("--replication-factor")+1], "1")
                if action == "console-producer":
                    self.assertIn("--sync", args)
                    self.assertIn("acks=all", args)
                    self.assertEqual(json.loads(input)["label"], "SYNTHETIC_REFERENCE")
                    self.message = input
                if action == "console-consumer":
                    self.assertEqual(args[args.index("--max-messages")+1], "1")
                    output = b"different" if self.fail == "wrong" else self.message
            if action == "down":
                self.assertIn("--volumes", args)
                self.assertNotIn("--remove-orphans", args)
        self.calls.append(action)
        if action == self.fail:
            raise subprocess.TimeoutExpired(args, timeout)
        return subprocess.CompletedProcess(args, 0, stdout=output)

    def test_roundtrip(self):
        smoke.roundtrip()
        self.assertEqual(self.calls, ["context", "info", "ps", "up", "broker-api-versions", "create",
                                      "console-producer", "console-consumer", "delete", "down"])

    def test_failed_launch_or_create_does_not_delete_topic(self):
        for self.fail in ("up", "broker-api-versions", "create"):
            with self.subTest(stage=self.fail), self.assertRaises(subprocess.TimeoutExpired):
                self.calls, self.project = [], None
                smoke.roundtrip()
            self.assertNotIn("delete", self.calls)
            self.assertEqual(self.calls[-1], "down")

    def test_failed_record_or_cleanup_never_passes(self):
        for self.fail in ("wrong", "console-producer", "console-consumer", "delete", "down"):
            with self.subTest(stage=self.fail), self.assertRaises(
                    ValueError if self.fail == "wrong" else subprocess.TimeoutExpired):
                self.calls, self.project, self.topic = [], None, None
                smoke.roundtrip()
            self.assertEqual(self.calls[-2:], ["delete", "down"])

    def test_existing_project_untouched(self):
        self.fail = "collision"
        with self.assertRaisesRegex(ValueError, "existing project"):
            smoke.roundtrip()
        self.assertEqual(self.calls, ["context", "info", "ps"])

    def test_stop_line_checked_before_docker(self):
        smoke.image_scan.clearance.side_effect = ValueError("STOP-LINE")
        with self.assertRaisesRegex(ValueError, "STOP-LINE"):
            smoke.roundtrip()
        self.assertEqual(self.calls, [])

    def test_unreachable_engine_skips_without_launch(self):
        self.fail = "info"
        output = StringIO()
        with redirect_stdout(output):
            smoke.roundtrip()
        self.assertIn("SKIPPED", output.getvalue())
        self.assertEqual(self.calls, ["context", "info"])
