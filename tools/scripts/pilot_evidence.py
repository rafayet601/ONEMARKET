"""Collect local SIM pilot checks and M4 Linux recovery after one dashboard build."""
import ast
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

import check_linux_recovery as recovery
from assess_scale import LABEL, digest, read, require

BASE = Path("build/pilot")
PAGES = [Path("build/dashboard") / f"{name}.html" for name in ("OneMarket", "Markets", "Developer")]
WIDTHS = "1440,1024,768,390,320"
BROWSER = [f"PASS {WIDTHS} retained {WIDTHS}", f"PASS markets {WIDTHS}", f"PASS api explorer {WIDTHS}"]
RESUME = "PASS Markets WebSocket · stale at 241 · verified resume · totals match at 242"
CONNECTED = "connected desk through HTTP handler and real streaming worker, including cancel all"
LOOPBACK = "# SIM practice HTTP loopback verified"


def check_unittest(log, module, minimum, required):
    # Read declarations without importing the tests into the collector's interpreter.
    source = ast.parse(Path("dashboard", module + ".py").read_text())
    declared = [(cls.name, case.name) for cls in source.body if isinstance(cls, ast.ClassDef)
                for case in cls.body if isinstance(case, (ast.FunctionDef, ast.AsyncFunctionDef))
                and case.name.startswith("test_")]
    count = len(declared)
    require(count >= minimum and len(set(declared)) == count and
            set(required) <= {name for _, name in declared}, "missing or duplicate unittest declaration")
    lines = log.splitlines()
    require(len(lines) == count + 5 and lines[-5:-3] == ["", "-" * 70] and
            re.fullmatch(rf"Ran {count} tests in [0-9]+\.[0-9]+s", lines[-3]) and lines[-2:] == ["", "OK"],
            "missing clean unittest summary")

    # Older Python versions omit the repeated method name in parentheses.
    def passed(qualified):
        return sorted(f"{name} (dashboard.{module}.{cls}{'.' + name if qualified else ''}) ... ok"
                      for cls, name in declared)

    require(sorted(lines[:count]) in (passed(False), passed(True)), "missing or unsuccessful unittest case")


def check_practice(log):
    names = re.findall(r"^test\('([^']+)'", Path("dashboard/test_app.js").read_text(), re.M)
    expected = len(names)
    require(expected >= 20 and len(set(names)) == expected and CONNECTED in names,
            "missing or duplicate practice test declaration")
    lines = iter(log.splitlines())
    require(next(lines, None) == "TAP version 13", "missing TAP header")
    duration = r"[0-9]+(?:\.[0-9]+)?"
    for i, name in enumerate(names, 1):
        require(next(lines, None) == f"# Subtest: {name}" and next(lines, None) == f"ok {i} - {name}" and
                next(lines, None) == "  ---" and re.fullmatch("  duration_ms: " + duration, next(lines, "")),
                f"missing or unsuccessful practice case {i}")
        # Node 20 omits the test type in the timing block.
        end = next(lines, None)
        if end == "  type: 'test'":
            end = next(lines, None)
        require(end == "  ...", f"invalid TAP diagnostics for case {i}")
        if name == CONNECTED:
            # This test also passes through the in-memory bridge without TCP.
            require(next(lines, None) == LOOPBACK, "missing practice loopback confirmation")
    require(re.fullmatch(rf"1\.\.{expected}\n# tests {expected}\n(?:# suites 0\n)?# pass {expected}\n"
                         r"# fail 0\n# cancelled 0\n# skipped 0\n# todo 0\n# duration_ms " + duration,
                         "\n".join(lines)),
            "incomplete or skipped TAP plan")


def check_browser(log, expected):
    lines = log.splitlines()
    if expected == [RESUME]:
        # The reconnect probe inherits Chrome's stderr. Only allow known
        # startup diagnostics before the probe prints its final verdict.
        diagnostic = r"\[[0-9]+:[0-9]+:[0-9]+/[0-9]+\.[0-9]+:(?:INFO|WARNING|ERROR):[^]]+\] .+"
        require(all(re.fullmatch(diagnostic, line) or line == "Created TensorFlow Lite XNNPACK delegate for CPU."
                    for line in lines[:-1]),
                "unexpected browser output")
        lines = lines[-1:]
    require(lines == expected, "missing or unexpected browser result")


def trial_report(line):
    def unique(pairs):
        obj = dict(pairs)
        require(len(obj) == len(pairs), "duplicate Linux report field")
        return obj

    def invalid_number(_):
        raise ValueError("expected integer Linux report metrics")

    report = json.loads(line, object_pairs_hook=unique, parse_float=invalid_number, parse_constant=invalid_number)
    # In Python, false compares equal to zero. Both of these fields can be zero.
    require(isinstance(report, dict) and report.get("schema") == "onemarket.sim.receipt-benchmark.v1" and
            isinstance(report.get("restart"), dict) and type(report["restart"].get("original_reply_bytes")) is int and
            type(report.get("settled_at_interruption")) is int, "invalid Linux interruption report")
    return report


def check_recovery(log):
    lines = log.splitlines()
    require(sys.platform == "linux" and len(lines) == 5, "both Linux trials required")
    header = re.fullmatch(LABEL + r" Linux process recovery on (\S+) in (build/receipts/linux\.[\w-]+)", lines[0])
    require(header, "missing Linux filesystem and run path")
    filesystem, folder = header.groups()
    baseline = read(recovery.BASELINE)
    for index, marker in enumerate(recovery.MARKERS):
        report = trial_report(lines[1 + index * 2])
        settled = recovery.verify(report, baseline, marker)
        visible = report["restart"]["visible_revisions"]
        require(report["host"]["os"] == "Linux" and report["filesystem"] == filesystem and
                report["settled_at_interruption"] == settled and lines[2 + index * 2] ==
                f"Verified {folder}/{marker} {visible} revisions, {settled} trades settled before restart, "
                f"recovered {report['receipt_head']}", "Linux trial summary mismatch")


def stages():
    markets = os.environ.get("MARKETS_PYTHON", "python3")
    options = ["-B", "-Werror::ResourceWarning", "-m", "unittest", "-v"]
    return [
        ("test-api-loopback", ["python3", *options, "dashboard.api_listener_test"],
         lambda log: check_unittest(log, "api_listener_test", 2,
                                    ["test_partial_headers_leave_capacity_for_an_authenticated_reader",
                                     "test_restart_during_reconciliation_and_resume_with_new_key"])),
        ("test-practice-loopback", ["node", "--test", "--test-reporter=tap", "dashboard/test_app.js"],
         check_practice),
        ("test-browser-offline", ["python3", "-B", "dashboard/browser_check.py"],
         lambda log: check_browser(log, BROWSER)),
        ("test-markets-loopback", [markets, *options, "dashboard.markets_server_test"],
         lambda log: check_unittest(log, "markets_server_test", 18,
                                    ["test_developer_http_loopback", "test_real_loopback"])),
        ("test-markets-browser", [markets, "-B", "-m", "dashboard.markets_browser_reconnect"],
         lambda log: check_browser(log, [RESUME])),
        ("test-linux-recovery", ["python3", "-B", "tools/scripts/check_linux_recovery.py"], check_recovery),
    ]


def collect(folder, name, command, check):
    path = folder / (name + ".log")
    result = dict(name=name, command=command, log=path.name, exit_code=None, verified=False)
    # Node warns before the TAP header if both colour overrides are set.
    env = dict(os.environ, NO_COLOR="1", PYTHON_COLORS="0")
    env.pop("FORCE_COLOR", None)
    with path.open("xb") as out:
        try:
            run = subprocess.run(command, stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                 timeout=600, env=env)
            result["exit_code"] = run.returncode
        except (OSError, subprocess.TimeoutExpired) as exc:
            result["error"] = type(exc).__name__
            out.write(f"\n{exc}\n".encode())
    data = path.read_bytes()
    result["sha256"] = digest(data)
    if result["exit_code"] == 0:
        try:
            check(data.decode())
            result["verified"] = True
        except (ValueError, TypeError, KeyError, IndexError, OSError, SyntaxError, RecursionError) as exc:
            result["error"] = str(exc)
    elif "error" not in result:
        result["error"] = "command failed"
    print("PASS" if result["verified"] else "FAIL", name, path, flush=True)
    return result


def read_file(path):
    require(path.absolute() == path.resolve() and path.is_file(), f"expected a regular file at {path}")
    return path.read_bytes()


def unchanged(path, expected):
    try:
        return digest(read_file(path)) == expected
    except (OSError, ValueError, RuntimeError):
        return False


def step_summary(report, report_hash):
    # Publish only structured results from this invocation. Commands, raw logs
    # and diagnostic text can contain local paths or untrusted output.
    state = "complete" if report["complete"] else "incomplete"
    count = sum(stage["verified"] for stage in report["stages"])
    lines = [f"### SIM pilot {state} ({count}/6 checks verified)", "",
             "SYNTHETIC_REFERENCE · No release authorization", "",
             "| Check | Result | Exit code |", "|---|---|---|"]
    for stage in report["stages"]:
        verdict = "Verified" if stage["verified"] else "Unverified"
        code = stage["exit_code"] if stage["exit_code"] is not None else "Unavailable"
        lines.append(f"| `{stage['name']}` | {verdict} | {code} |")
    for label, key in (("Dashboard pages", "pages_unchanged"), ("Logs", "logs_unchanged")):
        lines.append(f"| {label} | {'Unchanged' if report[key] else 'Integrity check failed'} | |")
    return "\n".join([*lines, "", f"Report SHA-256 `{report_hash}`"])


def main():
    require(os.environ.get("ONEMARKET_ENV") == "SIM" and os.environ.get("ONEMARKET_TEST_LOOPBACK") == "1",
            "SIM and explicit loopback opt-in required")
    require(BASE.resolve() == BASE.absolute(), "redirected evidence directory")
    BASE.mkdir(parents=True, exist_ok=True, mode=0o700)
    folder = Path(tempfile.mkdtemp(prefix="run.", dir=BASE))
    report = dict(schema="pilot-evidence-v1", label=LABEL, environment="SIM", release_authorized=False,
                  platform=sys.platform, started_at=datetime.now(timezone.utc).isoformat(),
                  pages={str(p): digest(read_file(p)) for p in PAGES})
    results = report["stages"] = [collect(folder, *stage) for stage in stages()]
    report["pages_unchanged"] = all(unchanged(Path(p), h) for p, h in report["pages"].items())
    report["logs_unchanged"] = all(unchanged(folder.joinpath(r["log"]), r["sha256"]) for r in results)
    report["complete"] = (report["pages_unchanged"] and report["logs_unchanged"] and
                          len(results) == 6 and all(r["verified"] for r in results))
    path = folder / "report.json"
    data = (json.dumps(report, sort_keys=True, indent=2) + "\n").encode()
    with path.open("xb") as out:
        out.write(data)
    print(path)
    if os.environ.get("PILOT_STEP_SUMMARY") == "1":
        require(os.environ.get("GITHUB_STEP_SUMMARY"), "missing CI step summary path")
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(step_summary(report, digest(data)), file=summary)
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"Pilot evidence failed: {exc}")
