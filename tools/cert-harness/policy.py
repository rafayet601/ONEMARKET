"""Local, offline SIM admission. No deploy, activation or network adapter."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
FIX = ROOT / "tests/fixtures"
PROFILE = ROOT / "config/synthetic/mvp.json"
BIN = ROOT / "build/release/cpp/exchange_sim"
TOOLS = ROOT / "build/tools"
LABEL = "SYNTHETIC_REFERENCE"
# Capability -> trusted service, fixed executable and permitted subcommands.
# No executable, flags or working directory come from an admission request.
COMMANDS = {
    "access": ("sim-access", [TOOLS / "accessctl"], ()),
    "broker": ("sim-broker", [TOOLS / "omsrun"], ()),
    "exchange": ("sim-audit", [BIN / "exchange-sim"], ("replay",)),
    "history": ("sim-history", [sys.executable, ROOT / "tools/replayctl/replayctl.py"], ("capture", "replay")),
    "settlement": ("sim-clearing", [TOOLS / "posttrade"], ()),
    "filing": ("sim-issuer", [TOOLS / "disclosurectl"], ("validate", "publish")),
    "reader": ("sim-reader", [TOOLS / "disclosurectl"], ("read",)),
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate field")
        result[key] = value
    return result


def bad_number(_):
    raise ValueError("only integer values are permitted")


def parse(raw):
    return json.loads(raw, object_pairs_hook=unique, parse_float=bad_number, parse_constant=bad_number)


def read(path):
    require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 8 << 20, "invalid input")
    return parse(path.read_bytes())


def encode(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def identity(obj):
    return digest(encode(obj))


def admit(request):
    require(os.environ.get("ONEMARKET_ENV") == "SIM", "certification requires SIM")
    require(set(request) == {"schema", "label", "environment", "connectivity", "product_activation",
                             "master_seed", "trade_at", "settlement_date", "client_account", "model"}
            and request["schema"] == "onemarket.sim.journey.v1" and request["label"] == LABEL
            and request["environment"] == "SIM" and request["connectivity"] == "OFFLINE"
            and request["product_activation"] is False and request["client_account"] == "A"
            and type(request["master_seed"]) is int and 0 <= request["master_seed"] < 2**64,
            "only the local unactivated SIM profile is admissible")
    review = read(FIX / "posttrade/review.json")
    model = request["model"]
    pack = read(ROOT / "config/rules/syn-review.r1.json")
    require(model == dict(review="PENDING_HUMAN", action="REVIEW_ONLY",
                          rule_set_id=review["surveillance_rule_set_id"])
            and model["rule_set_id"] == "sha256:" + identity(pack)
            and pack["scope"] == "surveillance" and pack["label"] == LABEL and not pack["blocked_by"]
            and pack["effective_from"] <= request["trade_at"][:10], "unreviewed rule or action")
    return request


def environment(role, capability):
    require(os.environ.get("ONEMARKET_ENV") == "SIM" and capability in COMMANDS
            and COMMANDS[capability][0] == role, "capability denied")
    # Nothing inherited from proxy, credential, loader or fault-injection variables.
    env = {k: os.environ[k] for k in ("TMPDIR", "LANG", "LC_ALL") if k in os.environ}
    env.update(ONEMARKET_ENV="SIM", PATH=os.defpath, ONEMARKET_ROLE=role, TZ="UTC")
    if capability == "history":
        env["PYTHONPATH"] = str(ROOT / "build/md-python")
        env["PYTHONNOUSERSITE"] = "1"
    return env


def call(capability, *args):
    role, cmd, verbs = COMMANDS[capability]
    require(not verbs or args[0] in verbs, "operation denied")
    p = subprocess.run([*cmd, *args], cwd=ROOT, capture_output=True, timeout=90,
                       env=environment(role, capability), umask=0o077)
    if p.returncode:
        if capability == "history" and b"No module named 'chdb" in p.stderr:
            raise ValueError("missing embedded ClickHouse, see docs/runbooks/market-data.md")
        raise ValueError(f"{capability} refused operation (exit {p.returncode})")
    return p.stdout.rstrip(b"\n")
