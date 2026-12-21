"""Require full samples, reject a changed tape or a forbidden environment."""
import json
import os
from pathlib import Path
import subprocess
import sys

fixtures = Path(__file__).resolve().parents[1] / "fixtures"
data = (fixtures / "md/expected.ndjson").read_bytes()
pin = json.loads((fixtures / "md/expected.json").read_bytes())["state_hash"]
for env, ticks, expected in [("SIM", data, 0), ("SIM", data[:-600], 1), ("PROD", data, 1)]:
    result = subprocess.run([sys.argv[1], fixtures / "sim/syn-book.r1.json", pin],
                            input=ticks, capture_output=True, env=dict(os.environ, ONEMARKET_ENV=env))
    if result.returncode != expected or (expected and result.stdout):
        raise RuntimeError(result.stderr)
    if expected == 0:
        rows = result.stdout.splitlines()
        if len(rows) != 3802 or rows[0] != b"md_tick 20000 2800" or rows[2801] != b"md_recovery 2000 1000":
            raise RuntimeError("missing samples")
