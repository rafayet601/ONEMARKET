"""Recheck one retained SIM pilot run against this checkout without executing it."""
import json
import os
from pathlib import Path
import re
import sys

import pilot_evidence as pilot
from assess_scale import LABEL, digest, require
from pilot_evidence import read_file


def unique(pairs):
    fields = dict(pairs)
    require(len(fields) == len(pairs), "duplicate report field")
    return fields


def verify(folder):
    require(folder.parent == pilot.BASE and re.fullmatch(r"run\.[\w-]+", folder.name),
            "choose one run with PILOT_RUN=build/pilot/run.<id>")
    require(folder.absolute() == folder.resolve(), "redirected pilot directory")
    data = read_file(folder / "report.json")
    report = json.loads(data, object_pairs_hook=unique)
    require(isinstance(report, dict) and report.get("schema") == "pilot-evidence-v1" and
            report.get("environment") == "SIM" and report.get("label") == LABEL and
            report.get("release_authorized") is False, "invalid SIM report")
    print(f"SIM checkpoint {folder} · report SHA-256 {digest(data)}")
    expected = pilot.stages()
    rows = report["stages"]
    require(isinstance(rows, list) and len(rows) == len(expected) == 6, "expected six stages")
    verified = 0
    for row, (name, command, check) in zip(rows, expected):
        require(isinstance(row, dict) and row.get("name") == name and row.get("log") == name + ".log",
                f"expected {name} and its own log")
        require(row["command"] == command, f"{name} command changed. Check MARKETS_PYTHON")
        log = read_file(folder / (name + ".log"))
        require(digest(log) == row["sha256"], f"{name} log changed")
        if row["verified"] is True:
            require(type(row["exit_code"]) is int and row["exit_code"] == 0 and "error" not in row,
                    f"{name} has contradictory results")
            check(log.decode())
            verified += 1
            print("VERIFIED", name)
        else:
            print("UNVERIFIED", name)
    require(report["pages"] == {str(p): digest(read_file(p)) for p in pilot.PAGES},
            "dashboard pages changed since collection")
    complete = (verified == 6 and report["complete"] is True and report["platform"] == "linux" and
                report["pages_unchanged"] is True and report["logs_unchanged"] is True)
    verdict = "COMPLETE" if complete else "INCOMPLETE"
    print(f"{verdict} ({verified}/6 SIM stages verified). No release authorization.")
    require(complete, "pilot evidence incomplete")


def main():
    require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    verify(Path(os.getenv("PILOT_RUN", "")))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError, SyntaxError, RecursionError, RuntimeError) as exc:
        sys.exit(f"Checkpoint failed: {exc}")
