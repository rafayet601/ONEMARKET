"""Check the four-book routing script against sealed and recovered M1 journals."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

FIX = Path("tests/fixtures/sim")
PACK = FIX / "syn-book.r1.json"
BIN = Path("build/release/cpp")
SIM = BIN / "exchange_sim/exchange-sim"
CLI = [sys.executable, "tools/recovery/replica.py"]
LABEL = "SYNTHETIC_REFERENCE"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def command(*args, data=None):
    return subprocess.check_output(args, input=data, timeout=60)


def route(case, golden):
    pack = read(PACK)
    canonical = json.dumps(pack, sort_keys=True, separators=(",", ":")).encode()
    require(case["label"] == pack["label"] == golden["label"] == LABEL and
            case["rule_set_id"] == "sha256:" + hashlib.sha256(canonical).hexdigest(),
            "unrecognized market or fixture")
    offers = case["offers"]
    bounds = ("min_price_ticks", "max_price_ticks", "tick", "lot", "max_qty_units")
    header = [pack["rules"][k] for k in bounds] + [case["depth"], *case["instruments"], len(offers)]
    data = "\n".join(" ".join(map(str, row)) for row in [header, *offers]).encode()
    result = command(BIN / "bench/sim-load", "route", data=data).decode().splitlines()
    require(result == golden["route"] and
            sorted(int(line.split()[0]) for line in result) == list(range(len(offers))),
            "unexpected admission, dispatch order, fill or tag coverage")
    plans = {i: [] for i in case["instruments"]}
    refused = {}
    for line in result:
        tag, kind, status, *terms = line.split()
        if kind == "REFUSED":
            refused[tag] = status
            continue
        _, instrument, *values = offers[int(tag)]
        request = dict(zip(case["columns"][2:], values))
        require(kind == "BOOK" and len(terms) % 4 == 0, "malformed plan")
        fills = [tuple(map(int, terms[j:j+4])) for j in range(0, len(terms), 4)]
        plans[instrument].append((request, status, fills))
    return plans, refused


def input_envelopes(journal):
    # Replay already validated the segments. The private exchange report omits
    # OMS inputs, whose UUIDs must also be unique across instrument streams.
    for segment in sorted(journal.glob("*.journal")):
        data = segment.read_bytes()
        pos = 128
        while pos + 32 <= len(data):
            size, kind = struct.unpack_from("<IH", data, pos)
            if not size:
                break
            end = pos + 32 + size
            if kind == 2:
                yield json.loads(data[pos+32:end])
            pos = (end + 7) & ~7


def check_events(report, case, instrument, plan, inputs, ids, trades):
    events = report["events"]
    require(len(inputs) == len(plan), "missing or extra input")
    pos = 0
    for index, (request, status, fills) in enumerate(plan):
        event = inputs[index]
        outcome = events[pos]
        require(event["payload"] == request and event["source_seq"] == index + 1 and
                event["event_id"] not in ids and event["correlation_id"] == outcome["correlation_id"],
                "misrouted, repeated or uncorrelated input")
        ids.add(event["event_id"])
        expected = dict(command_id=request["command_id"], order_id=request["order_id"], status=status)
        require(outcome["schema"] == "onemarket.sim.outcome.v1" and
                outcome["payload"] == expected, "unexpected command disposition")
        pos += 1
        for buy, sell, price, qty in fills:
            trade = events[pos]
            payload = trade["payload"]
            key = (report["journal_hash"], instrument, trade["business_date"], payload["trade_id"])
            require(key not in trades and trade["schema"] == "onemarket.trade.executed.v1" and
                    trade["correlation_id"] == outcome["correlation_id"] and
                    trade["occurred_at"] == outcome["occurred_at"] and
                    payload == dict(trade_id=f"SIM-{pos+1}", instrument_id=instrument,
                                    buy_order_id=f"O-{buy}", sell_order_id=f"O-{sell}",
                                    price_ticks=price, qty_units=qty), "unexpected scoped fill")
            trades.add(key)
            pos += 1
    require(pos == len(events) and report["commands"] == len(plan) and
            report["trades"] == pos - len(plan), "wrong journal counts")
    for seq, event in enumerate(events, 1):
        require(event["event_id"] not in ids and event["source_seq"] == seq and
                event["source"] == "exchange-sim" and event["rule_set_id"] == case["rule_set_id"]
                and event["business_date"] == case["business_date"], "event identity violation")
        ids.add(event["event_id"])


def seal(folder, case, plans):
    ids, trades, hashes = set(), set(), {}
    for instrument, plan in plans.items():
        session = {k: case[k] for k in ("label", "business_date", "start_time_ns", "step_ns", "rule_set_id")}
        # Domain separation prevents UUID reuse at the same sequence and logical time.
        key = b"onemarket.sim.multi.v1\0" + case["master_seed"].to_bytes(8, "little")
        seed = hashlib.sha256(key + instrument.to_bytes(8, "little")).digest()[:8]
        session.update(instrument_id=instrument, master_seed=int.from_bytes(seed, "little"),
                       commands=[request for request, _, _ in plan])
        script, journal = folder / f"{instrument}.json", folder / str(instrument)
        script.write_text(json.dumps(session))
        raw = command(SIM, "run", script, PACK, journal, "--events", "--commit-groups=16")
        require(raw == command(SIM, "replay", "-", PACK, journal, "--events"), "replay changed")
        report = json.loads(raw)
        check_events(report, case, instrument, plan, list(input_envelopes(journal)), ids, trades)
        hashes[str(instrument)] = {k: report[k] for k in ("journal_hash", "state_hash")}
        (folder / f"{instrument}.events.json").write_bytes(raw)
    return dict(hashes=hashes, event_count=len(ids) - sum(map(len, plans.values())), trades=len(trades))


def recover(folder, instruments, pin):
    root = folder / "sites"
    args = [arg for i in instruments for arg in ("--journal", f"{i}={folder / str(i)}")]
    initial = json.loads(command(*CLI, "publish", root, "primary", "1", *args))
    require(initial["pin"] == pin, "independent bundle pin mismatch")
    command(*CLI, "replicate", root, pin)
    (root / "primary").rename(root / "offline")
    active = json.loads(command(*CLI, "promote", root, "standby", "1", pin))
    require(active == dict(initial, writer="standby", term=2), "unexpected promotion")
    stale = subprocess.run([*CLI, "publish", root, "primary", "1", "--previous", pin, *args],
                           capture_output=True, timeout=60)
    require(stale.returncode == 1 and b"writer fenced" in stale.stderr and not stale.stdout and
            json.loads(command(*CLI, "verify", root, "standby", pin)) == active,
            "stale writer failed to stay fenced")
    for instrument in instruments:
        raw = command(*CLI, "replay", root, "standby", pin, str(instrument))
        require(raw == (folder / f"{instrument}.events.json").read_bytes(), "standby replay changed")
    return active


def main():
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    case, golden = read(FIX / "multi.json"), read(FIX / "multi-expected.json")
    plans, refused = route(case, golden)
    Path("build/multi").mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir="build/multi", prefix="session."))
    evidence = seal(folder, case, plans)
    require(evidence == golden["durable"], "unexpected durable evidence")
    active = recover(folder, plans, golden["pin"])
    evidence.update(active=active, offered=len(case["offers"]), refused=refused,
                    journaled=sum(map(len, plans.values())), label=LABEL)
    (folder / "report.json").write_text(json.dumps(evidence, sort_keys=True, indent=2) + "\n")
    print("Verified four instruments, scoped fills, replay and stale writer refusal in", folder)
    print(json.dumps(evidence, sort_keys=True))


if __name__ == "__main__":
    main()
