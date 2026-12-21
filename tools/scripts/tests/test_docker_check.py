"""Exercise the Docker host check offline, including macOS Desktop recovery."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import docker_check


LOCAL = "unix:///private-marker/docker.sock"
REMOTE = "ssh://private-marker"
STOPPED = subprocess.CalledProcessError(1, "docker", stderr="cannot connect to " + LOCAL)


class DockerCheck(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="checkout with spaces ")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / ".env.example").write_text("ONEMARKET_ENV=SIM\n")
        self.calls = []
        image = "registry.example/private-marker:1@sha256:" + "1" * 64
        self.mount = self.root / "private-marker.xml"
        self.mount.write_text("test")
        self.services = {
            "clickhouse": {
                "image": image,
                "ports": [{"host_ip": "127.0.0.1", "published": "8123"}],
                "volumes": [{"type": "bind", "source": str(self.mount), "read_only": True}],
                "environment": {"CLICKHOUSE_USER": "sim", "CLICKHOUSE_PASSWORD": "private-marker",
                                "CLICKHOUSE_DB": "demo"},
            },
            "object-store": {
                "image": image,
                "ports": [{"host_ip": "127.0.0.1", "published": "9000"}],
                "volumes": [{"type": "volume", "source": "data"}],
                "environment": {"SEAWEED_S3_ACCESS_KEY": "sim", "SEAWEED_S3_SECRET_KEY": "private-marker"},
            },
        }

    def check(self, *flags, platform="darwin", env=None, disk=None, **replies):
        outputs = {"--version": "Docker version 29.0.0, build abc123", "compose": "2.41.0",
                   "context": LOCAL, "info": "29.0.0", "ps": "private-marker",
                   "config": json.dumps({"services": self.services}), "desktop": "private-marker"}
        self.calls.clear()

        def simulate(cmd, **options):
            if cmd[0] == "/usr/sbin/lsof":
                self.assertEqual(platform, "darwin")
                self.assertIn("+L1", cmd)
                self.assertIn("-F0n", cmd)
                self.assertIn(str(os.getuid()), cmd)
                self.assertTrue(options["capture_output"])
                self.assertGreater(options["timeout"], 0)
                if isinstance(disk, Exception):
                    raise disk
                code, out, err = disk or (1, b"", b"")
                return subprocess.CompletedProcess(cmd, code, stdout=out, stderr=err)
            self.assertEqual(cmd[0], "docker")
            self.assertTrue(options["check"])
            self.assertTrue(options["capture_output"])
            self.assertEqual(options["stdin"], subprocess.DEVNULL)
            self.assertGreater(options["timeout"], 0)
            key = "config" if "config" in cmd else cmd[1]
            self.calls.append(key)
            if key == "config":
                self.assertEqual(cmd[1], "compose")
                self.assertEqual(cmd[-3:], ["config", "--format", "json"])
                self.assertIn("observability", cmd)
                self.assertIn(str(self.root / "deploy/docker-compose.yml"), cmd)
                local = self.root / ".env.local"
                self.assertEqual(cmd[cmd.index("--env-file") + 1],
                                 str(local if local.exists() else self.root / ".env.example"))
            elif key == "desktop":
                self.assertEqual(cmd[2], "start")
            elif key == "ps":
                self.assertEqual(cmd[2:], ["--quiet"])
            value = replies[key].pop(0) if replies.get(key) else outputs[key]
            if isinstance(value, Exception):
                raise value
            return subprocess.CompletedProcess(cmd, 0, stdout=value, stderr="private-marker")

        log = StringIO()
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, env or {}, clear=True))
            stack.enter_context(patch.object(sys, "platform", platform))
            stack.enter_context(patch.object(sys, "argv", ["docker_check.py", *flags]))
            stack.enter_context(patch.object(docker_check, "ROOT", self.root))
            stack.enter_context(patch.object(subprocess, "run", side_effect=simulate))
            stack.enter_context(redirect_stdout(log))
            stack.enter_context(redirect_stderr(log))
            status = docker_check.main()
        self.assertNotIn("private-marker", log.getvalue())
        return status, log.getvalue()

    def test_checks_compose_config_and_container_access_without_starting_services(self):
        status, log = self.check("--start-desktop")
        self.assertEqual(status, 0)
        self.assertIn("2 pinned services, 2 loopback ports, 1 read-only file\n", log)
        self.assertCountEqual(self.calls, ["--version", "compose", "context", "info", "ps", "config"])

    def test_conflicting_and_exposed_ports_block_startup(self):
        port = self.services["object-store"]["ports"][0]
        for host, number in (("127.0.0.1", 8123), ("0.0.0.0", "9000"), ("127.0.0.1", "65536")):
            port.update(host_ip=host, published=number)
            status, log = self.check("--start-desktop", info=[STOPPED])
            self.assertEqual(status, 1)
            self.assertNotIn("desktop", self.calls)
            self.assertIn("BLOCKED  Compose configuration", log)

    def test_malformed_config_and_unpinned_images_are_redacted(self):
        for output in ("private-marker", "null", '{"services":{}}'):
            self.assertEqual(self.check(config=[output])[0], 1)
        self.services["clickhouse"]["image"] = "private-marker:latest"
        self.assertEqual(self.check()[0], 1)

    def test_reject_missing_directory_or_writable_bind_source(self):
        volume = self.services["clickhouse"]["volumes"][0]
        volume["read_only"] = False
        self.assertEqual(self.check()[0], 1)
        volume["read_only"] = True
        self.mount.unlink()
        self.assertEqual(self.check()[0], 1)
        self.mount.mkdir()
        self.assertEqual(self.check()[0], 1)

    def test_entrypoint_checks_reject_bad_overrides_before_launch(self):
        for service, key, value in (("clickhouse", "CLICKHOUSE_USER", "default"),
                                    ("clickhouse", "CLICKHOUSE_DB", "private-marker"),
                                    ("clickhouse", "CLICKHOUSE_PASSWORD", ""),
                                    ("object-store", "SEAWEED_S3_ACCESS_KEY", 'private-marker"'),
                                    ("object-store", "SEAWEED_S3_SECRET_KEY", "private-marker\n")):
            with patch.dict(self.services[service]["environment"], {key: value}):
                self.assertEqual(self.check()[0], 1)

    def test_tools_only_skips_config_but_still_checks_compose_and_engine(self):
        self.assertEqual(self.check("--tools-only", compose=[STOPPED])[0], 1)
        self.assertNotIn("config", self.calls)
        self.assertIn("ps", self.calls)

    def test_bootstrap_warns_and_continues_offline(self):
        # Exercise Bash's set -e behavior using only stub toolchain commands.
        bootstrap = Path(docker_check.__file__).with_name("bootstrap.sh")
        script = """
            python3() {
                case "$*" in
                    *docker_check.py*--tools-only) echo probe-failed; return 1 ;;
                    *check_env.py*) return 0 ;;
                    -c*) echo 3.12 ;;
                    *) return 2 ;;
                esac
            }
            cmake() { echo "cmake version 3.30"; }
            ninja() { echo 1.12; }
            fake_cxx() { echo C++; }
            fake_go() { echo go1.26; }
            docker() { echo unexpected-docker-call; return 1; }
            source "$1"
        """
        result = subprocess.run(["bash", "-c", script, "test", str(bootstrap)], timeout=10,
                                env={"CXX": "fake_cxx", "GO": "fake_go", "PATH": "/usr/bin:/bin"},
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("probe-failed", result.stdout)
        self.assertRegex(result.stdout, r"warn\s+docker")
        self.assertIn("bootstrap: ok", result.stdout)
        self.assertNotIn("unexpected-docker-call", result.stdout)

    def test_finder_launcher_preserves_check_status_and_sim_ceiling(self):
        launcher = self.root / "Docker Setup.command"
        launcher.write_text((docker_check.ROOT / "Docker Setup.command").read_text())
        script = """
            python3() { echo "$ONEMARKET_ENV $*"; return "$RESULT"; }
            source "$0"
        """
        for status, env in [(0, {}), (1, {"ONEMARKET_ENV": "DEV"})]:
            with self.subTest(status=status):
                result = subprocess.run(["bash", "-c", script, str(launcher)], timeout=10,
                                        env={"RESULT": str(status), "PATH": "/usr/bin:/bin", **env},
                                        stdin=subprocess.DEVNULL, capture_output=True, text=True)
                self.assertEqual(result.returncode, status, result.stdout + result.stderr)
                self.assertIn(env.get("ONEMARKET_ENV", "SIM") + " -B tools/scripts/docker_check.py --start-desktop",
                              result.stdout)
                self.assertEqual("Docker is reachable" in result.stdout, status == 0)

    def test_reports_only_dotted_version_numbers_and_rejects_invalid_versions(self):
        status, log = self.check(**{"--version": ["Docker version 29.1.2, build private-marker"],
                                    "compose": ["v2.43.1-private-marker"], "info": ["29.1.0-private-marker"]})
        self.assertEqual(status, 0)
        for version in ("29.1.2", "2.43.1", "29.1.0"):
            self.assertIn(version, log)
        for command in ("--version", "compose", "info"):
            with self.subTest(command=command):
                self.assertEqual(self.check(**{command: ["private-marker"]})[0], 1)

    def test_compose_version_and_config_can_each_fail_with_a_healthy_engine(self):
        for command in ("compose", "config"):
            with self.subTest(command=command):
                self.assertEqual(self.check(**{command: [STOPPED]})[0], 1)
                self.assertIn("ps", self.calls)
                self.assertIn("config", self.calls)

    def test_socket_denial_never_requests_desktop_or_hides_compose_result(self):
        for command in ("info", "ps"):
            for message in ("permission denied", "operation not permitted"):
                with self.subTest(command=command, message=message):
                    denied = subprocess.CalledProcessError(1, "docker", stderr=LOCAL + " " + message)
                    status, log = self.check("--start-desktop", **{command: [denied]})
                    self.assertEqual(status, 1)
                    self.assertIn("denied", log.lower())
                    self.assertNotIn("desktop", self.calls)
                    self.assertIn("config", self.calls)

    def test_missing_cli_os_errors_and_timeouts_are_redacted(self):
        for failure in (FileNotFoundError(LOCAL), PermissionError(LOCAL), OSError(LOCAL),
                        subprocess.TimeoutExpired("docker", 15, stderr=LOCAL)):
            with self.subTest(failure=failure):
                self.assertEqual(self.check(info=[failure])[0], 1)
                self.assertNotIn("desktop", self.calls)

    def test_invalid_local_env_stops_before_any_docker_command(self):
        (self.root / ".env.local").write_text("ONEMARKET_ENV=private-marker\n")
        with self.assertRaises(SystemExit) as refusal:
            self.check("--start-desktop", env={"ONEMARKET_ENV": "SIM"})
        self.assertNotIn("private-marker", str(refusal.exception))
        self.assertEqual(self.calls, [])

    def test_local_env_takes_precedence_and_must_be_readable(self):
        local = self.root / ".env.local"
        local.write_text("ONEMARKET_ENV=DEV\n")
        (self.root / ".env.example").unlink()
        self.assertEqual(self.check()[0], 0)
        local.write_bytes(b"private-marker\xff")
        with self.assertRaises(SystemExit) as refusal:
            self.check("--start-desktop")
        self.assertNotIn("private-marker", str(refusal.exception))
        self.assertEqual(self.calls, [])

    def test_remote_host_or_context_never_contacts_engine(self):
        for env, endpoint in [({"DOCKER_HOST": REMOTE}, LOCAL), ({}, REMOTE)]:
            with self.subTest(env=env):
                self.assertEqual(self.check("--start-desktop", env=env, context=[endpoint])[0], 1)
                self.assertTrue({"info", "ps", "desktop"}.isdisjoint(self.calls))

    def test_recovery_requires_explicit_request_and_macos(self):
        self.assertEqual(self.check(info=[STOPPED])[0], 1)
        self.assertNotIn("desktop", self.calls)
        self.assertEqual(self.check("--start-desktop", platform="linux", info=[STOPPED])[0], 1)
        self.assertNotIn("desktop", self.calls)
        self.assertEqual(self.check("--start-desktop", info=[STOPPED])[0], 0)
        self.assertEqual([c for c in self.calls if c in ("context", "info", "desktop", "ps")],
                         ["context", "info", "desktop", "context", "info", "ps"])

    def test_deleted_disk_blocks_startup_even_if_engine_can_still_respond(self):
        disk = (0, b"p123\0\nf6\0n/private-marker/.Trash/Docker.raw\0\n", b"")
        for info in ([], [STOPPED]):
            status, log = self.check("--start-desktop", disk=disk, info=info)
            self.assertEqual(status, 1)
            self.assertIn("Keep Docker running", log)
            self.assertNotIn("desktop", self.calls)
            self.assertIn("info", self.calls)
            self.assertIn("config", self.calls)

    def test_unrelated_unlinked_files_do_not_block_recovery(self):
        disk = (0, b"p12\0\nf4\0n/private-marker/Docker.raw.bak\0\n", b"")
        self.assertEqual(self.check("--start-desktop", disk=disk, info=[STOPPED])[0], 0)
        self.assertIn("desktop", self.calls)

    def test_failed_storage_check_disables_startup_without_leaking_output(self):
        for disk in [(1, b"", b"private-marker"), (2, b"", b""), PermissionError("private-marker"),
                     subprocess.TimeoutExpired("private-marker", 5)]:
            status, log = self.check("--start-desktop", disk=disk, info=[STOPPED])
            self.assertEqual(status, 1)
            self.assertIn("Automatic startup disabled", log)
            self.assertNotIn("desktop", self.calls)

    def test_changed_context_and_failed_rechecks_after_startup_are_blocking(self):
        self.assertEqual(self.check("--start-desktop", info=[STOPPED], context=[LOCAL, REMOTE])[0], 1)
        self.assertEqual(self.calls.count("info"), 1)
        self.assertNotIn("ps", self.calls)
        self.assertEqual(self.check("--start-desktop", info=[STOPPED, STOPPED])[0], 1)
        self.assertEqual(self.calls.count("desktop"), 1)
        self.assertNotIn("ps", self.calls)
