"""No service startup. Exercise the isolated test with a simulated Docker CLI."""
import base64
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tests/integration"))
import isolated
import services_roundtrip as smoke


def response(code, body=b""):
    return f"HTTP/1.1 {code} Reply\r\nContent-Length: {len(body)}\r\n\r\n".encode() + body


class Services(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.fail = self.payload = self.token = self.bucket = None
        self.approved = isolated.image_scan.targets(False, True)
        self.retries = 0

    def docker(self, *args, **options):
        self.calls.append(args[5])
        config = json.loads(Path(args[4]).read_text())
        self.assertRegex(args[2], "^onemarket-services-check-[0-9a-f]{32}$")
        self.assertTrue(config["networks"]["default"]["internal"])
        services = config["services"]
        self.assertEqual(set(services), {"clickhouse", "object-store", "grafana", "prometheus"})
        for name, service in services.items():
            self.assertEqual(service["image"], self.approved[name + "-amd64"][0])
            for forbidden in ("ports", "profiles", "container_name", "build"):
                self.assertNotIn(forbidden, service)
            for mount in service["volumes"]:
                if ":" in mount:
                    self.assertTrue(mount.endswith(":ro"))
                    self.assertEqual(Path(mount.split(":")[0]).parent, Path(args[4]).parent)
                else:
                    self.assertTrue(mount.startswith("/"))
        if args[5] == "ps" and self.fail == "collision":
            return b"existing"
        if args[5] == "down":
            self.assertIn("--volumes", args)
            self.assertNotIn("--remove-orphans", args)
        if args[5] == self.fail:
            raise subprocess.TimeoutExpired(args, 1)
        if args[5] != "exec":
            return b""

        self.assertEqual(args[6:9], ("-T", "grafana", "/bin/bash"))
        self.assertIn("cat >&3", args[10])
        wire = options["payload"]
        head, body = wire.split(b"\r\n\r\n", 1)
        operation, *lines = head.decode("ascii").split("\r\n")
        method, path, _ = operation.split()
        headers = dict(field.split(": ", 1) for field in lines)
        self.assertEqual(headers["Host"], ":".join(args[-2:]))
        self.assertEqual(int(headers["Content-Length"]), len(body))
        self.assertEqual(headers["Connection"], "close")
        authorization = headers.get("Authorization", "")
        if authorization:
            self.assertNotIn(authorization, " ".join(args))
        if args[-2] == "object-store":
            env = services["object-store"]["environment"]
            for key in ("SEAWEED_S3_ACCESS_KEY", "SEAWEED_S3_SECRET_KEY"):
                self.assertNotIn(env[key], " ".join(args))
            self.assertNotIn(env["SEAWEED_S3_SECRET_KEY"].encode(), wire)
            if authorization:
                signed = smoke.sign_s3(method, path, body, env["SEAWEED_S3_ACCESS_KEY"],
                                       env["SEAWEED_S3_SECRET_KEY"], headers["X-Amz-Date"])
                self.assertEqual(headers["X-Amz-Content-Sha256"], signed["X-Amz-Content-Sha256"])
                if signed["Authorization"] != authorization:
                    self.assertEqual(method, "GET")
                    error = "AccessDenied" if self.fail == "wrong-denial" else "SignatureDoesNotMatch"
                    return response(200 if self.fail == "bad-secret" else 403,
                                    f"<Error><Code>{error}</Code></Error>".encode())
            return self.s3(method, path, body, authorization)
        if args[-2] == "clickhouse":
            account = base64.b64decode(authorization.split()[1]).decode()
            if account in ("default:", "simcheck:wrong"):
                if self.fail == "login-outage":
                    return response(503)
                if self.fail == "login":
                    return response(200)
                return response(403, b"Code: 516 AUTHENTICATION_FAILED")
            self.assertEqual(account, "simcheck:" + services["clickhouse"]["environment"]["CLICKHOUSE_PASSWORD"])
            if body.startswith(b"SELECT current"):
                return response(200, b"simcheck\tsmoke\n")
            if body.startswith(b"INSERT INTO"):
                self.token = body.split(b"(")[1].split(b")")[0]
            if body.startswith(b"SELECT id"):
                return response(200, b"wrong" if self.fail == "row" else self.token + b"\n")
            return response(200)
        self.assertEqual(args[-2], "127.0.0.1")
        admin = services["grafana"]["environment"]["GF_SECURITY_ADMIN_PASSWORD"]
        self.assertEqual(base64.b64decode(authorization.split()[1]).decode(), "simcheck:" + admin)
        if path == "/api/plugins/prometheus/settings":
            signature = self.fail if self.fail in ("unsigned", "modified", "invalid", "internal") else "valid"
            return response(200, json.dumps(dict(id="prometheus", type="datasource", signature=signature)).encode())
        if path.endswith("/health"):
            return response(200, b'{"status":"ERROR"}' if self.fail == "health" else b'{"status":"OK"}')
        self.assertEqual(path, "/api/datasources/proxy/uid/prometheus/api/v1/query?query=vector%281%29")
        value = "0" if self.fail == "prometheus" else "1"
        return response(200, json.dumps(dict(status="success", data=dict(
            resultType="vector", result=[dict(value=[0, value])]))).encode())

    def s3(self, method, path, body, auth):
        if not auth:
            self.assertEqual(method, "GET")
            if self.fail == "timeout":
                raise subprocess.TimeoutExpired("S3", 1)
            if self.fail == "outage":
                return response(500, b"403 Forbidden")
            if self.fail == "non-s3":
                return response(403, b"Forbidden")
            if self.fail == "clock-skew":
                return response(403, b"<Error><Code>RequestTimeTooSkewed</Code></Error>")
            return response(200 if self.fail == ("listing" if path == "/" else "anonymous") else 403,
                            b"<Error><Code>AccessDenied</Code></Error>")
        if method == "PUT":
            if not body:
                self.assertRegex(path, "^/sim-[0-9a-f]{20}$")
                self.bucket = path
                if self.fail == "warming" and self.retries == 0:
                    self.retries += 1
                    return response(503)
            else:
                self.assertEqual(path, self.bucket + "/receipt")
                self.assertTrue(body.startswith(b"SYNTHETIC_REFERENCE"))
                self.payload = body
            return response(403 if self.fail == "put" else 200)
        self.assertEqual(path, self.bucket + "/receipt")
        return response(200, b"wrong" if self.fail == "bytes" else self.payload)

    def run_probe(self):
        with patch.object(smoke, "approved_images", return_value=self.approved), \
                patch.object(smoke, "invoke", side_effect=self.docker), redirect_stdout(StringIO()):
            smoke.roundtrip()

    def test_isolation_and_cleanup(self):
        self.run_probe()
        self.assertEqual(self.calls, ["ps", "up"] + ["exec"] * 15 + ["down"])
        self.assertIsNotNone(self.token)
        self.assertIsNotNone(self.payload)

    def test_open_s3_and_connection_errors_fail_and_clean_up(self):
        for self.fail in ("listing", "anonymous", "bad-secret", "put", "bytes", "outage", "timeout",
                          "non-s3", "clock-skew", "wrong-denial"):
            self.calls.clear()
            with self.subTest(failure=self.fail), self.assertRaises((ValueError, subprocess.TimeoutExpired)):
                self.run_probe()
            self.assertEqual(self.calls[-1], "down")

    def test_only_transient_writes_are_retried(self):
        self.fail = "warming"
        with patch.object(smoke.time, "sleep") as sleep:
            self.run_probe()
            sleep.assert_called_once_with(1)
        self.fail = "put"
        with patch.object(smoke.time, "sleep") as sleep, self.assertRaisesRegex(ValueError, "S3 write"):
            self.run_probe()
        sleep.assert_not_called()

    def test_database_and_data_source_failures(self):
        for self.fail in ("login-outage", "login", "row", "health", "prometheus"):
            self.calls.clear()
            with self.subTest(failure=self.fail), self.assertRaises(ValueError):
                self.run_probe()
            self.assertEqual(self.calls[-1], "down")

    def test_unsigned_or_unverified_plugin_cannot_pass_a_healthy_query(self):
        for self.fail in ("unsigned", "modified", "invalid", "internal"):
            self.calls.clear()
            with self.subTest(signature=self.fail), self.assertRaisesRegex(ValueError, "signed Grafana"):
                self.run_probe()
            self.assertEqual(self.calls[-1], "down")

    def test_s3_signature(self):
        # Independent OpenSSL HMAC calculation over the ASCII SigV4 canonical request.
        signed = smoke.sign_s3("PUT", "/sim-test/receipt", b"test", "demo", "fake", "20261214T140000Z")
        self.assertTrue(signed["Authorization"].endswith(
            "Signature=c3392b227f859a1aef995e0a081b265fc5d1617d98d8b4296d6c6db83956e26e"))

    def test_bad_http_and_unsupported_destination(self):
        with patch.object(smoke, "invoke", return_value=b"not a response") as cli:
            with self.assertRaisesRegex(ValueError, "invalid HTTP"):
                smoke.request([], "object-store:9000", "GET", "/")
            with self.assertRaisesRegex(ValueError, "unexpected integration endpoint"):
                smoke.request([], "external.invalid:9000", "GET", "/")
            self.assertEqual(cli.call_count, 1)

    def test_private_configuration_and_credential_guards(self):
        # Exercise the same shell preambles with a throwaway config directory.
        # No image binary is present or executed in this test.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            services = smoke.definition(self.approved, root)["services"]
            self.assertTrue(services["grafana"]["read_only"])
            self.assertTrue(all("noexec" in mount for mount in services["grafana"]["tmpfs"]))
            self.assertEqual(services["grafana"]["command"], ["cfg:plugins.allow_loading_unsigned_plugins="])
            grafana = services["grafana"]["environment"]
            self.assertEqual(grafana["GF_PLUGINS_PLUGIN_ADMIN_ENABLED"], "false")
            self.assertEqual(grafana["GF_AUTH_ANONYMOUS_ENABLED"], "false")
            self.assertEqual(grafana["GF_USERS_ALLOW_SIGN_UP"], "false")
            invalid = {
                "clickhouse": {"CLICKHOUSE_USER": ["default", "bad<&>", ""],
                               "CLICKHOUSE_DB": ["<db>", ""], "CLICKHOUSE_PASSWORD": [""]},
                "object-store": {key: ["", 'bad"', "bad\\", "bad\nkey", "bad\rkey"]
                                 for key in ("SEAWEED_S3_ACCESS_KEY", "SEAWEED_S3_SECRET_KEY")},
            }
            for name, invalid_env in invalid.items():
                service = services[name]
                shell, opts, script, *args = service["entrypoint"]
                prelude, command = script.replace("$$", "$").split("exec ")
                self.assertIn("docker-entrypoint.sh", command)
                env = dict(service["environment"], PATH="/bin:/usr/bin")
                if name == "clickhouse":
                    env["CLICKHOUSE_CONFIG_DIR"] = str(root / "runtime")
                    for src, dest in smoke.CONFIGS["clickhouse"]:
                        prelude = prelude.replace(dest, "./" + Path(src).name)
                else:
                    # Capture the arguments forwarded to the publisher without
                    # launching the server. Its own wildcard bind comes first.
                    stub = script.replace("$$", "$").replace(
                        "exec /usr/local/bin/docker-entrypoint.sh", r"printf '%s\n'")
                    flags = subprocess.check_output([shell, opts, stub, *args, *service["command"]],
                                                    env=env, cwd=root, timeout=5, text=True).splitlines()
                    self.assertIn("-ip=127.0.0.1", flags)
                    self.assertEqual(flags[-2:], ["-ip.bind=127.0.0.1", "-s3.ip.bind=0.0.0.0"])

                def start(**changes):
                    return subprocess.run([shell, opts, prelude + "umask", *args],
                                          env=dict(env, **changes), cwd=root, capture_output=True, timeout=5)

                valid = start()
                self.assertEqual(valid.returncode, 0, valid.stderr)
                self.assertEqual(int(valid.stdout.strip(), 8), 0o077)
                for key, values in invalid_env.items():
                    for value in values:
                        with self.subTest(service=name, key=key, value=value):
                            self.assertNotEqual(start(**{key: value}).returncode, 0)
            for src, dest in smoke.CONFIGS["clickhouse"]:
                copied = root.joinpath("runtime", *Path(dest).parts[-2:])
                self.assertEqual(copied.read_bytes(), root.joinpath(Path(src).name).read_bytes())
                self.assertEqual(copied.stat().st_mode & 0o077, 0)

    def test_changed_pin_prevents_project_creation(self):
        for arch in ("amd64", "arm64"):
            self.approved["clickhouse-" + arch] = ("changed", arch, None)
        with self.assertRaisesRegex(ValueError, "changed after clearance"):
            self.run_probe()
        self.assertFalse(self.calls)

    def test_stop_line_precedes_every_call(self):
        with patch.object(smoke, "approved_images", side_effect=ValueError("STOP-LINE")), \
                patch.object(smoke, "invoke") as cli, self.assertRaisesRegex(ValueError, "STOP-LINE"):
            smoke.roundtrip()
        cli.assert_not_called()

    def test_collision_and_failed_launch_or_teardown(self):
        self.fail = "collision"
        with self.assertRaisesRegex(ValueError, "reuse"):
            self.run_probe()
        self.assertEqual(self.calls, ["ps"])
        for self.fail in ("up", "down"):
            self.calls.clear()
            with self.subTest(failure=self.fail), self.assertRaises(subprocess.TimeoutExpired):
                self.run_probe()
            self.assertEqual(self.calls[-1], "down")
