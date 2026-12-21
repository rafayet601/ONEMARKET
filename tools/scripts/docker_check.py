"""Check local Docker access separately from OneMarket's image review gates."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import check_env


ROOT = Path(__file__).resolve().parents[2]


def docker(*args, timeout=15):
    # Avoid printing environment values, registry names, container IDs or raw errors.
    try:
        result = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout,
                                stdin=subprocess.DEVNULL, check=True)
    except FileNotFoundError as exc:
        raise ValueError("Docker CLI missing from PATH") from exc
    except PermissionError as exc:
        raise PermissionError("access denied in this session") from exc
    except OSError as exc:
        raise ValueError("could not execute Docker CLI") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError("Docker command timed out") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").lower()
        if "permission denied" in detail or "operation not permitted" in detail:
            raise PermissionError("access denied in this session") from exc
        raise ValueError(f"Docker command exited {exc.returncode}") from exc
    return result.stdout.strip()


def version_number(output):
    match = re.match(r"^(?:Docker version )?v?([0-9]+(?:\.[0-9]+){1,3})\b", output)
    if not match:
        raise ValueError("missing or unexpected version")
    return match.group(1)


def check_desktop_disk():
    """Detect an unlinked, still-open Docker VM disk without reading its contents."""
    # A missing default path alone could just mean a custom data location.
    # Limit lsof to this account's unlinked files and never log its output.
    try:
        result = subprocess.run(
            ["/usr/sbin/lsof", "-nP", "-a", "-u", str(os.getuid()), "+L1", "-F0n"],
            stdin=subprocess.DEVNULL, capture_output=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError("could not check for an open deleted disk. Automatic startup disabled") from None
    if any(field.endswith(b"/Docker.raw") for field in result.stdout.split(b"\0")):
        raise ValueError("Docker.raw was deleted while open. Keep Docker running and back up data before restarting")
    # lsof returns 1 without output when no files match.
    if result.stderr or (result.returncode and (result.returncode != 1 or result.stdout)):
        raise ValueError("disk check inconclusive. Automatic startup disabled")


def engine(start):
    if not os.environ.get("DOCKER_HOST", "unix://").startswith("unix://"):
        raise ValueError("remote DOCKER_HOST refused")
    endpoint = docker("context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
    if not endpoint.startswith("unix://"):
        raise ValueError("a local Docker context is required")
    try:
        version = docker("info", "--format", "{{.ServerVersion}}")
    except ValueError:
        if not start or sys.platform != "darwin":
            raise
        print("Starting Docker Desktop. No OneMarket services will be started.", flush=True)
        docker("desktop", "start", "--timeout", "60", timeout=65)
        # Desktop can select a different context on startup. Check it again.
        return engine(False)
    version = version_number(version)
    docker("ps", "--quiet")
    return version


def compose_config(env_file):
    # Compose renders interpolated credentials. Keep the model in memory and
    # report only counts and fixed diagnostics, even on a malformed response.
    try:
        from lint_pins import image_error
    except ImportError:
        raise ValueError("install the project's pinned PyYAML dependency") from None
    raw = docker("compose", "-p", "onemarket", "--env-file", str(env_file),
                 "-f", str(ROOT / "deploy/docker-compose.yml"),
                 "--profile", "observability", "config", "--format", "json")
    try:
        services = json.loads(raw)["services"]
        if not isinstance(services, dict) or not services:
            raise ValueError("no Compose services found")
        ports = set()
        files = 0
        for service in services.values():
            if image_error(service.get("image", "")):
                raise ValueError("every service needs a versioned image pinned by digest")
            if service.get("network_mode") == "host":
                raise ValueError("host networking is not allowed for the local stack")
            for port in service.get("ports", []):
                number = str(port.get("published", ""))
                if (port.get("host_ip") != "127.0.0.1" or not re.fullmatch(r"[0-9]{1,5}", number)
                        or not 1 <= int(number) <= 65535):
                    raise ValueError("publish each service port on 127.0.0.1 with a valid host port")
                binding = (port.get("protocol", "tcp"), int(number))
                if binding in ports:
                    raise ValueError(f"duplicate host port {int(number)}. Check the *_PORT overrides")
                ports.add(binding)
            for volume in service.get("volumes", []):
                if volume.get("type") == "bind":
                    source = Path(volume["source"])
                    if volume.get("read_only") is not True or not source.is_file() or not os.access(source, os.R_OK):
                        raise ValueError("bind mounts must be readable configuration files mounted read-only")
                    files += 1
        # Mirror the validation in the two service entrypoints.
        ch = services["clickhouse"]["environment"]
        if (ch.get("CLICKHOUSE_USER") == "default" or not ch.get("CLICKHOUSE_PASSWORD")
                or not all(re.fullmatch(r"[a-zA-Z_][a-zA-Z_0-9]*", ch.get(key, ""))
                           for key in ("CLICKHOUSE_USER", "CLICKHOUSE_DB"))):
            raise ValueError("check ClickHouse credentials and database name. The default user is disabled")
        store = services["object-store"]["environment"]
        for key in ("SEAWEED_S3_ACCESS_KEY", "SEAWEED_S3_SECRET_KEY"):
            if not store.get(key) or re.search(r'[\x00-\x1f\x7f"\\]', store[key]):
                raise ValueError("check the local S3 access and secret keys")
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError, OSError):
        raise ValueError("invalid or incomplete Compose configuration") from None
    mounts = "file" if files == 1 else "files"
    return f"{len(services)} pinned services, {len(ports)} loopback ports, {files} read-only {mounts}"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--tools-only", action="store_true", help="skip the project-specific checks")
    mode.add_argument("--start-desktop", action="store_true", help="start Docker Desktop on macOS if stopped")
    args = parser.parse_args()
    env_file = ROOT / ".env.local"
    if not env_file.exists():
        env_file = ROOT / ".env.example"
    try:
        errors, _ = check_env.check(os.environ.get("ONEMARKET_ENV"), env_file)
    except (OSError, UnicodeError):
        sys.exit("Docker check could not read the local environment file")
    if errors:
        sys.exit("Docker check refused by the local environment guard")

    failed = False

    def probe(label, run):
        nonlocal failed
        try:
            value = run()
        except (OSError, ValueError) as exc:
            print(f"  BLOCKED  {label}: {exc}")
            failed = True
        else:
            print(f"  ok       {label}: {value}")

    probe("Docker CLI", lambda: version_number(docker("--version")))
    probe("Compose", lambda: version_number(docker("compose", "version", "--short")))
    if not args.tools_only:
        probe("Compose configuration", lambda: compose_config(env_file))
    start = args.start_desktop and not failed
    if sys.platform == "darwin":
        try:
            check_desktop_disk()
        except ValueError as exc:
            print(f"  BLOCKED  Docker Desktop storage: {exc}", flush=True)
            failed = True
            start = False
    probe("Engine and container listing", lambda: engine(start))
    if not args.tools_only:
        print("Host checks only. Image review and disk requirements still apply.")
        if failed:
            print("Check Docker Desktop and run make docker-check from a local terminal.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
