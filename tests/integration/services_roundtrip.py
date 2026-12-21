"""After owner clearance, probe the four replacements on a disposable network."""
import base64
from datetime import datetime, timezone
import hashlib
import hmac
import http.client
import io
import json
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from xml.etree import ElementTree

from isolated import ROOT, approved_images, invoke, service_config

CONFIGS = {
    "clickhouse": (("clickhouse/low-memory.xml", "/etc/clickhouse-server/config.d/low-memory.xml"),
                   ("clickhouse/remove-default.xml", "/etc/clickhouse-server/users.d/zz-remove-default.xml")),
    "prometheus": (("observability/prometheus.yaml", "/etc/prometheus/prometheus.yaml"),),
    "grafana": (("observability/grafana/datasources.yaml", "/etc/grafana/provisioning/datasources/onemarket.yaml"),),
}


def definition(approved, folder):
    services = {name: service_config(approved, name) for name in (*CONFIGS, "object-store")}
    services["clickhouse"]["environment"].update(
        CLICKHOUSE_USER="simcheck", CLICKHOUSE_PASSWORD=secrets.token_hex(24), CLICKHOUSE_DB="smoke")
    services["object-store"]["environment"].update(
        SEAWEED_S3_ACCESS_KEY=secrets.token_hex(10), SEAWEED_S3_SECRET_KEY=secrets.token_hex(20))
    services["grafana"]["environment"].update(
        GF_SECURITY_ADMIN_USER="simcheck", GF_SECURITY_ADMIN_PASSWORD=secrets.token_hex(24))
    services["clickhouse"]["volumes"] = ["/var/lib/clickhouse"]
    services["object-store"]["volumes"] = ["/data"]
    services["prometheus"]["volumes"] = ["/prometheus"]
    # Mount private read-only copies of known configs, never a project directory.
    for name, files in CONFIGS.items():
        for src, dest in files:
            path = folder.joinpath(Path(src).name)
            shutil.copyfile(ROOT / "deploy" / src, path)
            path.chmod(0o644)
            services[name].setdefault("volumes", []).append(f"{path}:{dest}:ro")
    return dict(services=services, networks={"default": {"internal": True}})


class Reply:
    """Expose the bytes returned by docker exec to the standard HTTP parser."""

    def __init__(self, data):
        self.data = data

    def makefile(self, mode):
        return io.BytesIO(self.data)


def request(compose, host, method, path, body=b"", headers=None):
    # The proposed Grafana image already contains bash and cat. Stream a
    # single request through that container on the disposable network. No
    # published ports or extra client image. Credentials stay off argv.
    if host not in ("object-store:9000", "clickhouse:8123", "127.0.0.1:3000"):
        raise ValueError("unexpected integration endpoint")
    name, port = host.split(":")
    lines = [f"{method} {path} HTTP/1.1", f"Host: {host}", "Connection: close", f"Content-Length: {len(body)}"]
    lines.extend(f"{k}: {v}" for k, v in (headers or {}).items())
    wire = ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + body
    raw = invoke(*compose, "exec", "-T", "grafana", "/bin/bash", "-ec",
                 'exec 3<>"/dev/tcp/$1/$2"\ncat >&3\ncat <&3', "request", name, port,
                 payload=wire, timeout=30)
    try:
        with http.client.HTTPResponse(Reply(raw)) as response:
            response.begin()
            return response.status, response.read()
    except http.client.HTTPException:
        raise ValueError(f"invalid HTTP reply from {host}") from None


def basic(user, password):
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def clickhouse(compose, env):
    user, password = env["CLICKHOUSE_USER"], env["CLICKHOUSE_PASSWORD"]

    def query(sql, account=user, credential=password, denied=False):
        code, result = request(compose, "clickhouse:8123", "POST", "/", sql.encode(),
                               basic(account, credential))
        if denied:
            if code not in (401, 403) or b"AUTHENTICATION_FAILED" not in result:
                raise ValueError("expected explicit ClickHouse authentication failure")
        elif code != 200:
            raise ValueError(f"ClickHouse query failed with HTTP {code}")
        return result

    if query("SELECT currentUser(), currentDatabase()").strip() != b"simcheck\tsmoke":
        raise ValueError("unexpected ClickHouse identity or database")
    query("SELECT 1", "default", "", denied=True)
    query("SELECT 1", credential="wrong", denied=True)
    query("CREATE TABLE receipt (id UInt64) ENGINE = MergeTree ORDER BY id")
    token = secrets.randbits(63)
    query(f"INSERT INTO receipt VALUES ({token})")
    if query("SELECT id FROM receipt") != f"{token}\n".encode():
        raise ValueError("ClickHouse receipt mismatch")


def sign_s3(method, path, body, access, secret, stamp):
    """SigV4 for fixed ASCII paths with no query, in the isolated S3 test only."""
    day = stamp[:8]
    scope = f"{day}/us-east-1/s3/aws4_request"
    hashed = hashlib.sha256(body).hexdigest()
    names = "host;x-amz-content-sha256;x-amz-date"
    canonical = (f"{method}\n{path}\n\nhost:object-store:9000\nx-amz-content-sha256:{hashed}\n"
                 f"x-amz-date:{stamp}\n\n{names}\n{hashed}")
    signed = f"AWS4-HMAC-SHA256\n{stamp}\n{scope}\n{hashlib.sha256(canonical.encode()).hexdigest()}"
    key = ("AWS4" + secret).encode()
    for part in (day, "us-east-1", "s3", "aws4_request"):
        key = hmac.digest(key, part.encode(), "sha256")
    signature = hmac.digest(key, signed.encode(), "sha256").hex()
    auth = f"AWS4-HMAC-SHA256 Credential={access}/{scope}, SignedHeaders={names}, Signature={signature}"
    return {"X-Amz-Content-Sha256": hashed, "X-Amz-Date": stamp, "Authorization": auth}


def s3(compose, env):
    key, secret = env["SEAWEED_S3_ACCESS_KEY"], env["SEAWEED_S3_SECRET_KEY"]
    bucket = "/sim-" + secrets.token_hex(10)
    path = bucket + "/receipt"
    payload = b"SYNTHETIC_REFERENCE\n" + secrets.token_bytes(32)

    def signed(method, target, content=b"", credential=secret):
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        headers = sign_s3(method, target, content, key, credential, stamp)
        return request(compose, "object-store:9000", method, target, content, headers)

    def denied(reply, expected):
        # SeaweedFS also returns 403 for clock skew.
        # Require the S3 error for the particular failure being tested.
        status, data = reply
        if status != 403 or len(data) > 4096:
            raise ValueError(f"expected S3 denial {expected}")
        try:
            error = ElementTree.fromstring(data)
        except ElementTree.ParseError:
            raise ValueError("malformed S3 error response") from None
        if error.tag != "Error" or error.findtext("Code") != expected:
            raise ValueError(f"expected S3 denial {expected}")

    denied(request(compose, "object-store:9000", "GET", "/"), "AccessDenied")
    # The filer and volume may still be warming up after /healthz. Only
    # retry transient server errors on idempotent writes to this test bucket.
    for name, body in ((bucket, b""), (path, payload)):
        for attempt in range(6):
            code, _ = signed("PUT", name, body)
            if code == 200:
                break
            if code not in (500, 502, 503, 504) or attempt == 5:
                raise ValueError(f"S3 write failed with HTTP {code}")
            time.sleep(1)
    if signed("GET", path) != (200, payload):
        raise ValueError("signed S3 read failed or bytes changed")
    denied(signed("GET", path, credential="wrong"), "SignatureDoesNotMatch")
    denied(request(compose, "object-store:9000", "GET", path), "AccessDenied")


def grafana(compose, env):
    auth = basic(env["GF_SECURITY_ADMIN_USER"], env["GF_SECURITY_ADMIN_PASSWORD"])

    def api(path):
        code, body = request(compose, "127.0.0.1:3000", "GET", "/api/" + path, headers=auth)
        if code != 200:
            raise ValueError(f"Grafana API failed with HTTP {code}")
        return json.loads(body)

    plugin = api("plugins/prometheus/settings")
    if (plugin["id"], plugin["type"], plugin["signature"]) != ("prometheus", "datasource", "valid"):
        raise ValueError("expected a valid signed Grafana Prometheus plugin")
    if api("datasources/uid/prometheus/health")["status"] != "OK":
        raise ValueError("Grafana could not query the provisioned Prometheus data source")
    reply = api("datasources/proxy/uid/prometheus/api/v1/query?query=vector%281%29")
    if (reply["status"] != "success" or reply["data"]["resultType"] != "vector"
            or len(reply["data"]["result"]) != 1 or reply["data"]["result"][0]["value"][1] != "1"):
        raise ValueError("unexpected Prometheus query result via Grafana")


def roundtrip():
    approved = approved_images()
    if approved is None:
        return
    project = "onemarket-services-check-" + uuid.uuid4().hex
    with tempfile.TemporaryDirectory(prefix="onemarket-services-") as tmp:
        folder = Path(tmp)
        path = folder / "compose.json"
        config = definition(approved, folder)
        path.write_text(json.dumps(config))
        path.chmod(0o600)
        compose = ["compose", "-p", project, "-f", str(path)]
        if invoke(*compose, "ps", "--all", "--quiet").strip():
            raise ValueError("refusing to reuse existing project")
        print("Isolated services smoke project", project, flush=True)
        try:
            invoke(*compose, "up", "--detach", "--no-build", "--wait", "--wait-timeout", "180", timeout=360)
            services = config["services"]
            clickhouse(compose, services["clickhouse"]["environment"])
            s3(compose, services["object-store"]["environment"])
            grafana(compose, services["grafana"]["environment"])
        finally:
            invoke(*compose, "down", "--volumes", "--timeout", "30", timeout=90)
    print("Verified ClickHouse and signed S3 round trips, authentication denials and Grafana to Prometheus query")


if __name__ == "__main__":
    try:
        roundtrip()
    except (OSError, ValueError, KeyError, TypeError, IndexError, subprocess.SubprocessError) as err:
        sys.exit(f"Service integration refused: {err}")
