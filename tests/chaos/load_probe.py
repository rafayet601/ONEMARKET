"""Run the same executable probes under the release and sanitizer presets."""
import json
import os
from pathlib import Path
import subprocess
import sys

BIN, FIX = map(Path, sys.argv[1:])
RULES = json.loads((FIX / "syn-book.r1.json").read_bytes())["rules"]
CASE = json.loads((FIX / "multi.json").read_bytes())
GOLDEN = json.loads((FIX / "multi-expected.json").read_bytes())
BOUNDS = [RULES[k] for k in ("min_price_ticks", "max_price_ticks", "tick", "lot", "max_qty_units")]


def invoke(mode, fields, *, depth=64, success=False, env="SIM"):
    data = [*BOUNDS, depth, *CASE["instruments"], *fields]
    proc = subprocess.run([BIN, mode], env=dict(os.environ, ONEMARKET_ENV=env),
                          input=" ".join(map(str, data)), text=True, capture_output=True, timeout=10)
    if success:
        if proc.returncode or proc.stderr:
            raise AssertionError(proc.stderr)
    elif proc.returncode != 1 or not proc.stderr.startswith("sim-load refused:"):
        raise AssertionError((proc.returncode, proc.stderr))
    return proc.stdout.splitlines()


profile = [CASE["master_seed"], 4000, 1, 200, 1, 0, 0]
for field, invalid in ((1, 0), (1, 3999), (2, 0), (2, 301), (3, 3999), (6, 1)):
    changed = profile.copy()
    changed[field] = invalid
    invoke("load", changed)
invoke("load", profile, env="PROD")
invoke("load", profile, depth=0)
invoke("load", profile + ["trailing"])
invoke("route", [4097])
invoke("route", [1, 1, 1, 1])
offers = [item for row in CASE["offers"] for item in row]
routed = invoke("route", [len(CASE["offers"]), *offers], depth=CASE["depth"], success=True)
if routed != GOLDEN["route"]:
    raise AssertionError("multi-book plan diverged")
lines = invoke("load", profile, success=True)
stats = [list(map(int, line.split())) for line in lines]
if (len(stats) != 9 or stats[0][:2] != [4000, 1000000000] or stats[0][3:] != [124, 1240, 0, 0]
        or [row[0] for row in stats[1:5]] != [2480, 1520, 20, 2480]
        or [row[1] for row in stats[5:]] != [1520, 0, 0, 0]):
    raise AssertionError(stats)
