"""Probe local SIM pilot prerequisites without building or collecting evidence."""
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile


def output(command, **options):
    return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True, timeout=10,
                          check=True, **options).stdout.strip()


def linux():
    if sys.platform != "linux":
        raise ValueError(f"Linux required for receipt recovery, found {sys.platform}")
    machine = platform.machine()
    if machine.lower() not in ("x86_64", "amd64"):
        raise ValueError(f"pinned Linux chdb-core wheel requires x86-64, found {machine}")
    if not output(["stat", "-f", "-c", "%T", "."]):
        raise ValueError("stat must report the filesystem type")


def pin(path, package):
    versions = re.findall(rf"^{package}==([0-9.]+)\s", Path(path).read_text(), re.M)
    if len(versions) != 1:
        raise ValueError(f"expected one {package} pin in {path}")
    return versions[0]


def history():
    # Match the journey's Python search path without starting an embedded database.
    version = pin("tools/replayctl/requirements.txt", "chdb-core")
    command = [sys.executable, "-B", "-s", "-c",
               "from importlib.metadata import version; print(version('chdb-core'))"]
    try:
        installed = output(command, env=dict(os.environ, PYTHONPATH=str(Path("build/md-python").absolute())))
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"cannot find chdb-core=={version} in the journey environment") from exc
    if installed != version:
        raise ValueError(f"expected chdb-core=={version}")


def markets():
    # The server checks Python >= 3.11 and distribution metadata before importing
    # the pinned implementation. Constructing the factory opens no listener.
    version = pin("dashboard/requirements-markets.txt", "websockets")
    python = os.environ.get("MARKETS_PYTHON", "python3")
    probe = """
import sys
if sys.version_info < (3, 11):
    sys.exit(11)
from dashboard import markets_server as s
s._serve()
print(s.VERSION)
"""
    try:
        installed = output([python, "-B", "-c", probe])
    except subprocess.CalledProcessError as exc:
        reason = "Python is too old" if exc.returncode == 11 else f"cannot load websockets=={version}"
        raise ValueError(reason) from exc
    if installed != version:
        raise ValueError(f"expected websockets=={version}")


def browser():
    chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if sys.platform != "darwin" or not mac.is_file() or not os.access(mac, os.X_OK):
            raise ValueError("google-chrome or chromium executable required")
        chrome = str(mac)

    # Match the offline acceptance launch without using the operator's profile.
    with tempfile.TemporaryDirectory(prefix="sim-pilot-") as folder:
        root = Path(folder).resolve()
        page = root / "probe.html"
        page.write_text('<!doctype html><body><script>document.body.textContent="SIM "+(6*7)</script></body>')
        try:
            dom = output([chrome, "--headless", "--disable-background-networking", "--no-first-run",
                          "--disable-extensions", "--user-data-dir=" + str(root / "profile"),
                          "--dump-dom", page.as_uri()])
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"headless browser failed ({exc.returncode})") from exc
        if "<body>SIM 42</body>" not in dom:
            raise ValueError("headless browser did not render the JavaScript marker")


def node():
    probe = 'require("node:test")("preflight", () => { if (typeof fetch !== "function") throw Error() })'
    lines = output(["node", "--test-reporter=tap", "-e", probe]).splitlines()
    if lines[:3] != ["TAP version 13", "# Subtest: preflight", "ok 1 - preflight"] or "# pass 1" not in lines:
        raise ValueError("expected a passing TAP 13 test")


def loopback():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)


def main():
    if os.getenv("ONEMARKET_ENV") != "SIM" or os.getenv("ONEMARKET_TEST_LOOPBACK") != "1":
        print("Require ONEMARKET_ENV=SIM and ONEMARKET_TEST_LOOPBACK=1", file=sys.stderr)
        return 2
    checks = [
        ("Linux x86-64 and filesystem stat", linux),
        ("ClickHouse package metadata (tools/replayctl/requirements.txt)", history),
        ("MARKETS_PYTHON 3.11+ with websockets (dashboard/requirements-markets.txt)", markets),
        ("Headless Chrome or Chromium with JavaScript", browser),
        ("Node TAP reporter and Fetch", node),
        ("IPv4 loopback bind and listen", loopback),
    ]
    print("SYNTHETIC_REFERENCE SIM prerequisites only. Pilot evidence and release approval remain separate.")
    failed = False
    for name, check in checks:
        try:
            check()
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            detail = type(exc).__name__ if isinstance(exc, subprocess.SubprocessError) else str(exc)
            print(f"BLOCKED  {name} ({detail})")
            failed = True
        else:
            print(f"OK       {name}")
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
