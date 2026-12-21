"""Check both full SIM archives without starting a worker or trusting a UI snapshot."""
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import sys

from .capacity import require
from .practice import _decode, _encode, _require_sim, LABEL


def check_run(root, reference):
    pointer = _decode((root / "session.json").read_bytes())
    data = pointer["data"]
    require(sha256(_encode(data)).hexdigest() == pointer["sha256"] and data["pending"] is None
            and data["head"] == reference["halted_head"] and data["sequence"] == 1023,
            "wrong retained receipt")
    folder, = [p for p in root.iterdir() if p.is_dir() and not p.is_symlink()]
    require(folder.name == data["generation"], "wrong retained generation")
    opening = _decode((folder / "opening.json").read_bytes())
    holder, = [a for a in opening["accounts"] if a["account"] == "TRADER"]
    require(len(opening["instruments"]) == 5, "expected five lanes")
    archive = folder / "archive"
    files = sorted(archive.iterdir())
    require(len(files) == 1023, "unexpected archive length")
    heads, live, issued = [], {}, set()
    totals = Counter()
    for n, path in enumerate(files, 1):
        raw = path.read_bytes()
        r = _decode(raw)
        require(path.name == f"{n:08d}.json" and raw == _encode(r) and r["sequence"] == n and
                r["label"] == LABEL and not r["trades"] and r["killed"] is (n == 1023) and
                r["previous"] == (heads[-1] if heads else "GENESIS"), "invalid archive link")
        head = sha256(raw).hexdigest()
        heads.append(head)
        if n in (514, 1022, 1023):
            require(head == reference[{514: "full_head", 1022: "working_head", 1023: "halted_head"}[n]],
                    "wrong checkpoint")
        if n == 1:
            seed = r
        else:
            requests = r["wave"]["requests"]
            require(len(requests) == len(r["decisions"]) == (512 if n == 1023 else 1), "wrong decision count")
            for q, d in zip(requests, r["decisions"]):
                symbol, number = q["instrument_id"], d["order_id"]
                pair = symbol, number
                require(symbol in opening["instruments"] and q["account"] == "TRADER"
                        and not q["automated"] and not d["retry"], "invalid request scope")
                expected = ("ROUTED" if n <= 513 else "INSUFFICIENT_CASH" if n == 514 else
                            "REPLACED" if n < 1023 else "CANCELED")
                require(d["status"] == expected, "unexpected decision")
                totals[expected] += 1
                if expected == "CANCELED":
                    require(q["action"] == "CANCEL" and q["target_order"] == number
                            and pair in live, "canceled an unknown order")
                    del live[pair]
                    continue
                require(q["action"] == "BUY" and q["target_order"] == 0, "wrong side")
                value = q["price_ticks"] * q["qty_units"]
                if expected == "INSUFFICIENT_CASH":
                    require((symbol, q["replaces"]) in live and number == 0 and value > holder["cash_minor"],
                            "wrong denial")
                    continue
                require(number > 0 and pair not in issued, "reused order number")
                if expected == "REPLACED":
                    old = symbol, q["replaces"]
                    require(old in live and number > old[1] and value == 4550, "wrong amendment")
                    del live[old]
                else:
                    require("replaces" not in q and value == 4500, "wrong initial hold")
                issued.add(pair)
                live[pair] = value
        trader, = [a for a in r["accounts"] if a["account"] == "TRADER"]
        require(r["live_orders"] == seed["live_orders"] + len(live) and len(live) <= 512
                and trader["cash_minor"] == holder["cash_minor"] and trader["held_minor"] == sum(live.values())
                and trader["shares"] == holder["shares"] and trader["reserved"] == [0]*5, "exposure mismatch")
        if n == 1022:
            require(sum(live.values()) == reference["working_hold_minor"] == reference["released_minor"],
                    "wrong released amount")
    require(not live and r["open_sha256"] == seed["open_sha256"] and r["accounts"] == seed["accounts"]
            and sha256(_encode(heads)).hexdigest() == reference["chain_sha256"], "halt or chain mismatch")
    require(totals == dict(ROUTED=512, INSUFFICIENT_CASH=1, REPLACED=508, CANCELED=512),
            "invalid disposition totals")
    return heads


def audit(folder):
    _require_sim()
    report = _decode((folder / "report.json").read_bytes())
    require(report["label"] == LABEL and report["schema"] == "onemarket.sim.desk-capacity.v1"
            and report["informational"] is True, "incorrect report scope")
    result = report["result"]
    require([result[k] for k in ("posted", "changed", "denied", "canceled", "receipts")] ==
            [512, 508, 1, 512, 1023], "wrong capacity totals")
    first = check_run(folder / "first", result)
    require(first == check_run(folder / "repeat", result), "different decision history")
    return result


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: python3 -m dashboard.capacity_audit PRIVATE_RUN_DIRECTORY")
    print(json.dumps(audit(Path(sys.argv[1])), sort_keys=True))
