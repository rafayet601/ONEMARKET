#!/usr/bin/env python3
"""vuln_report.py <folder>: summarise grype JSON reports, one per target.

Exits 1 if any finding is High or Critical.
"""
import json
import os
import sys
from collections import Counter

ORDER = ("Critical", "High", "Medium", "Low", "Negligible", "Unknown")
BLOCKING = ("Critical", "High")


def main():
    folder = sys.argv[1]
    total, databases, blocking = Counter(), set(), []
    print("%-16s %s" % ("target", " ".join("%10s" % name for name in ORDER)))
    for name in sorted(n for n in os.listdir(folder) if n.endswith(".json")):
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            report = json.load(handle)
        databases.add(report["descriptor"]["db"]["status"]["built"])
        target = name[: -len(".json")]
        # One vulnerability can match several packages; count each pair once.
        found = {}
        for match in report["matches"]:
            vulnerability, artifact = match["vulnerability"], match["artifact"]
            severity = vulnerability.get("severity") or "Unknown"
            fixes = ", ".join(vulnerability.get("fix", {}).get("versions") or []) or "no fix"
            found[(vulnerability["id"], artifact["name"], artifact["version"])] = (severity, fixes)
        counts = Counter(severity for severity, _ in found.values())
        total += counts
        print("%-16s %s" % (target, " ".join("%10d" % counts[s] for s in ORDER)))
        blocking += [(ORDER.index(s), target, key, fixes) for key, (s, fixes) in found.items() if s in BLOCKING]
    if not databases:
        print("vuln_report: no reports in %s" % folder, file=sys.stderr)
        return 1
    print("%-16s %s" % ("total", " ".join("%10d" % total[s] for s in ORDER)))
    print("vulnerability database built: %s" % ", ".join(sorted(databases)))
    for rank, target, (identifier, package, version), fixes in sorted(blocking):
        print("%-8s %-14s %-20s %s %s -> %s" % (ORDER[rank], target, identifier, package, version, fixes))
    if blocking:
        print("vuln_report: FAILED, %d High or Critical finding(s)" % len(blocking), file=sys.stderr)
        return 1
    print("vuln_report: ok, nothing High or Critical")
    return 0


if __name__ == "__main__":
    sys.exit(main())
