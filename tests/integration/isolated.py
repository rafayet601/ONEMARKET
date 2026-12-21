"""Shared preflight for post-clearance local service tests. No network is opened here."""
import os
from pathlib import Path
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/scripts"))
import check_env
import image_scan
import lint_pins


def invoke(*args, payload=b"", timeout=30):
    result = subprocess.run(["docker", *args], input=payload, capture_output=True, check=True,
                            timeout=timeout, env={k: v for k, v in os.environ.items()
                                                  if not k.startswith("COMPOSE_")})
    return result.stdout


def approved_images():
    env = ROOT / ".env.local"
    errors, _ = check_env.check(os.getenv("ONEMARKET_ENV"), env if env.exists() else ROOT / ".env.example")
    if errors or os.getenv("ONEMARKET_ENV") not in check_env.PERMITTED:
        raise ValueError("DEV or SIM required")
    approved = image_scan.clearance()
    image_scan.disk()
    endpoint = invoke("context", "inspect", "--format", "{{.Endpoints.docker.Host}}", timeout=10)
    if not endpoint.strip().startswith(b"unix://") or not os.getenv("DOCKER_HOST", "unix://").startswith("unix://"):
        raise ValueError("a local Docker socket is required")
    try:
        invoke("info", "--format", "{{.ServerVersion}}", timeout=15)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        print("SKIPPED: Docker daemon unreachable. No integration test ran.")
        return

    return approved


def service_config(approved, name):
    service = lint_pins.load(ROOT, "deploy/docker-compose.yml")["services"][name]
    # Copy only known keys. No project data, named volumes or published ports.
    isolated = {key: service[key] for key in ("image", "user", "healthcheck", "mem_limit", "cap_drop",
                                           "security_opt", "logging")}
    for key in ("environment", "entrypoint", "command", "ulimits", "depends_on", "read_only", "tmpfs"):
        if key in service:
            isolated[key] = service[key]
    arch = "arm64" if platform.machine() in ("arm64", "aarch64") else "amd64"
    if approved[name + "-" + arch][0] != isolated["image"]:
        raise ValueError(f"{name} image changed after clearance")
    isolated["platform"] = "linux/" + arch
    if isolated["user"] != "1001:1001" or isolated["cap_drop"] != ["ALL"] or isolated["security_opt"] != ["no-new-privileges:true"]:
        raise ValueError(f"{name} privilege settings changed")
    return isolated
