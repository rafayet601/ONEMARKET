#!/usr/bin/env python3
"""Reject any ONEMARKET_ENV other than DEV or SIM.

Checks the process environment and every assignment in the env file. All values
found must be permitted, and at least one must be present.
"""
import argparse
import os
import re
import sys

PERMITTED = ("DEV", "SIM")
ASSIGNMENT = re.compile(r"^\s*(?:export\s+)?ONEMARKET_ENV\s*=(.*)$")


def file_values(path):
    """Yield (line number, value), unquoted and without a trailing comment."""
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            match = ASSIGNMENT.match(line)
            if not match:
                continue
            raw = match.group(1).strip()
            quoted = re.match(r"""^(["'])(.*?)\1\s*(?:#.*)?$""", raw)
            yield number, quoted.group(2) if quoted else re.sub(r"\s+#.*$", "", raw)


def check(process_value, env_file):
    """Return (error messages, accepted values)."""
    found = []
    if process_value is not None:
        found.append(("process environment", process_value))
    if env_file:
        found += [("%s:%d" % (env_file, n), v) for n, v in file_values(env_file)]
    if not found:
        return ["ONEMARKET_ENV is not set; expected DEV or SIM"], []
    errors = [
        "ONEMARKET_ENV=%r in %s is not permitted; the ceiling for this phase is SIM" % (value, where)
        for where, value in found
        if value not in PERMITTED
    ]
    return errors, [value for _, value in found]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file")
    args = parser.parse_args()
    errors, values = check(os.environ.get("ONEMARKET_ENV"), args.env_file)
    for error in errors:
        print("check_env: " + error, file=sys.stderr)
    if errors:
        return 1
    print("check_env: ok (%s)" % values[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
