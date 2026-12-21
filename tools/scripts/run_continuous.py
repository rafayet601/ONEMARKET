"""Certify two synthetic portfolio waves through the public session CLI."""
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile

from assess_scale import FIX, LABEL, digest, read, require

OPENING = FIX / "sim/portfolio.json"
CLI = Path("build/tools/sessionctl")
GENESIS = "GENESIS"


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def instruction(account, key, instrument, action, qty, target=0):
    return dict(account=account, key=key, instrument_id=instrument, action=action,
                price_ticks=0 if action == "CANCEL" else 1000, qty_units=qty,
                target_order=target, automated=False)


def scenario(first, second):
    buy = instruction("A", "buy-a", first, "BUY", 60)
    partial = dict(kill=False, close=False, requests=[
        buy,
        instruction("A", "double-spend", second, "BUY", 60),
        instruction("B", "wrong-symbol", second, "SELL", 20),
        instruction("B", "partial", first, "SELL", 20),
    ])
    # The exact client retry must neither reserve again nor consume an order ID.
    close = dict(kill=False, close=True, requests=[
        buy,
        instruction("A", "cancel-a", first, "CANCEL", 0, target=1),
        instruction("A", "buy-b", second, "BUY", 60),
        instruction("C", "sell-b", second, "SELL", 60),
    ])
    return partial, close


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def invoke(folder, previous, *waves, refuse=None):
    before = files(folder) if refuse or not waves else None
    proc = subprocess.run([CLI, OPENING, folder, previous, *waves],
                          capture_output=True, timeout=30)
    if before is not None:
        require(files(folder) == before, "replay or refusal changed archive bytes")
    if refuse:
        require(proc.returncode == 1 and not proc.stdout and refuse in proc.stderr,
                "unexpected portfolio refusal or acknowledgement")
        return
    proc.check_returncode()
    require(len(proc.stdout.splitlines()) == max(1, len(waves)), "missing or extra acknowledgement")
    return proc.stdout


def check_records(folder, waves, raw, config):
    base = read(FIX / "sim/risk.json")
    rules = [dict(base, instrument_id=i) for i in config["instruments"]]
    opening = digest(canonical(dict(config=config, rules=rules)))
    pins = {r["instrument_id"]: "sha256:" + digest(canonical(r)) for r in rules}
    first, second = config["instruments"]

    def balance(account, cash, held, x, y):
        return dict(account=account, cash_minor=cash, held_minor=held, shares=[x, y], reserved=[0, 0])

    # Independently check the shared cash ledger and both share ledgers.
    balances = [
        [balance("A", 80000, 40000, 20, 0), balance("B", 20000, 0, 40, 0), balance("C", 0, 0, 0, 60)],
        [balance("A", 20000, 0, 20, 60), balance("B", 20000, 0, 40, 0), balance("C", 60000, 0, 0, 0)],
    ]
    expected = [
        [("ROUTED", 1), ("INSUFFICIENT_CASH", 0), ("INSUFFICIENT_SHARES", 0), ("ROUTED", 2)],
        [("ROUTED", 1), ("CANCELED", 1), ("ROUTED", 1), ("ROUTED", 2)],
    ]
    previous = GENESIS
    for i, ack in enumerate(map(json.loads, raw.splitlines())):
        record = ack["record"]
        stored = (folder / f"{i+1:08d}.json").read_bytes()
        require(stored == canonical(record) and ack["head"] == digest(stored)
                and record["schema"] == "onemarket.sim.portfolio.v1"
                and record["previous"] == previous and record["sequence"] == i + 1
                and record["opening_sha256"] == opening and record["label"] == LABEL,
                "unbound portfolio evidence")
        previous = ack["head"]
        decisions = [dict(status=status, order_id=order, retry=(i == 1 and j == 0),
                          rule_set_id=pins[request["instrument_id"]])
                     for j, (request, (status, order)) in enumerate(zip(waves[i]["requests"], expected[i]))]
        require(record["wave"] == waves[i] and record["decisions"] == decisions and not record["killed"],
                "unexpected risk decision or client retry")
        require(record["accounts"] == balances[i] and record["live_orders"] == 1 - i,
                "cash, holdings or open order mismatch")
        residual = struct.pack("<5Q", first, 1, 1, 1000, 40) if i == 0 else b""
        require(record["open_sha256"] == digest(b"onemarket.open.v1" + residual),
                "wrong open-order digest")
        symbol = (first, second)[i]
        fill = dict(id=f"C-{symbol}-2-1", instrument_id=symbol, buy_order_id=1,
                    sell_order_id=2, price_ticks=1000, qty_units=(20, 60)[i])
        require(record["trades"] == [fill], "execution mismatch")
    return previous


def settle(folder, head, opening, accounts):
    scenario = FIX / "posttrade/continuous.json"
    before = files(folder)
    raw = subprocess.check_output(["build/tools/settleportfolio", OPENING, folder, head, scenario], timeout=30)
    result = json.loads(raw)
    state = result["state"]
    ledger = state["ledger"]
    require(files(folder) == before and state["label"] == LABEL and state["head"] == head and
            state["business_date"] == opening["business_date"] and
            state["scenario_hash"] == digest(canonical(read(scenario))) and
            result["state_hash"] == digest(canonical(state)), "unbound settlement projection")
    require(ledger["reconciled"] and ledger["settled"] == 2 and ledger["pending"] == 0
            and not ledger["exceptions"] and len(ledger["obligations"]) == 2,
            "unresolved portfolio settlement")
    for obligation, expected in zip(ledger["obligations"], [
            (123456, "C-123456-2-1", "B", 20000, "2026-12-15"),
            (123457, "C-123457-2-1", "C", 60000, "2026-12-16")]):
        trade = obligation["trade"]
        require(obligation["status"] == "SETTLED" and obligation["buyer"] == "A" and
                obligation["currency"] == "BDT" and
                (trade["instrument_id"], trade["trade_id"], obligation["seller"],
                 obligation["cash_minor"], obligation["due_date"]) == expected,
                "incorrect trade disposition")
    positions = [dict(account=a["account"], trade_cash_minor=a["cash_minor"], settled_cash_minor=a["cash_minor"],
                      holdings=[dict(instrument_id=symbol, trade_qty_units=q, settled_qty_units=q)
                                for symbol, q in zip(opening["instruments"], a["shares"])]) for a in accounts]
    require(ledger["positions"] == positions, "settlement diverged from closing portfolio")
    return raw


def main():
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    opening = read(OPENING)
    require(opening["label"] == LABEL and opening["instruments"] == [123456, 123457],
            "unexpected synthetic portfolio")
    base = Path("build/continuous")
    base.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="session.", dir=base))
    warm, restarted = run / "warm", run / "restarted"
    warm.mkdir(mode=0o700)
    restarted.mkdir(mode=0o700)
    waves = scenario(*opening["instruments"])
    one, two = run / "partial.json", run / "close.json"
    for path, wave in zip((one, two), waves):
        path.write_bytes(canonical(wave))

    both = invoke(warm, GENESIS, one, two)
    head = check_records(warm, waves, both, opening)
    a = invoke(restarted, GENESIS, one)
    prior = json.loads(a)["head"]
    require(invoke(restarted, prior) == a and invoke(restarted, GENESIS, one) == a,
            "partial replay or lost-response retry changed the outcome")
    invoke(restarted, GENESIS, two, refuse=b"stale head")
    b = invoke(restarted, prior, two)
    require(a + b == both and invoke(restarted, prior, two) == b and invoke(restarted, head) == b,
            "restart, close retry or replay changed the outcome")
    require(invoke(restarted, GENESIS, one, two) == both, "lost suffix retry drift")
    invoke(restarted, prior, refuse=b"stale head")
    invoke(restarted, head, one, refuse=b"closed")
    require(files(warm) == files(restarted) and len(files(warm)) == 2, "archive byte drift")

    accounts = json.loads(b)["record"]["accounts"]
    settled = settle(warm, head, opening, accounts)
    require(settle(restarted, head, opening, accounts) == settled, "settlement changed after restart")
    (run / "settlement.json").write_bytes(settled)

    # Alter only a disposable copy. Recompute its entire hash chain to prove
    # that verifying the last digest alone cannot replace economic replay.
    with tempfile.TemporaryDirectory(dir=run) as tmp:
        damaged = Path(tmp)
        forged = GENESIS
        for path in sorted(warm.iterdir()):
            record = read(path)
            record["previous"] = forged
            if record["sequence"] == 1:
                record["accounts"][0]["held_minor"] -= 1
            raw = canonical(record)
            (damaged / path.name).write_bytes(raw)
            (damaged / path.name).chmod(0o600)
            forged = digest(raw)
        require(forged != head, "unmodified tamper case")
        invoke(damaged, forged, refuse=b"divergent continuous record 1")

    print(LABEL, "verified two waves, two fills, shared holds, restart and tamper refusal in", run)
    print("Portfolio head", head)
    print("Reconciled both instruments, settlement state", json.loads(settled)["state_hash"])


if __name__ == "__main__":
    main()
