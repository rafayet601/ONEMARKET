"""Compare individual and grouped SIM receipt delivery on a fixed local backlog."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic_ns

from assess_scale import CPP, FIX, LABEL, NS, digest, host, read, require
from bench_continuous import prepare, verify
from check_receipt_restart import recover
from run_continuous import CLI, GENESIS, OPENING, canonical, files

RECEIPTS = Path("build/tools/receiptctl")
SETTLE = Path("build/tools/settleportfolio")


def workload(trades, burst=None, *, revisions=None):
    require(4 <= trades <= 512 and trades % 4 == 0, "invalid trade count")
    if revisions is not None:
        # The first two bursts share one repeated leg. Keep both below the
        # leg limit, even at 512 trades, and reserve at least one late burst.
        require(burst is None and 4 <= revisions <= min(1024, 1 + 2*trades), "invalid revision count or burst")
        return revisions
    require(burst is not None and 1 <= burst <= 512, "invalid burst count")
    revisions = 2 + 2*((trades+burst-1)//burst)
    require(revisions <= 1024, "receipt history exceeds revision limit")
    return revisions


def schedule(pin, trades, burst=None, *, revisions=None):
    # The verified book alternates two trades per instrument, reversing
    # buyer and seller on every second fill. Each order is filled in full.
    count = workload(trades, burst, revisions=revisions)
    rules = read(FIX / "posttrade/continuous.json")["settlement_rule_set_id"]
    base = dict(label=LABEL, head=pin, settlement_rule_set_id=rules)
    batches = [dict(base, delivery_id="open", as_of="2026-12-12", receipts=[])]
    first, late, obligations = [], [], []
    for j in range(trades):
        lane = j//2 % 2
        symbol, due, owner = [(123456, "2026-12-15", "B"), (123457, "2026-12-16", "C")][lane]
        buy = 4*(j//4) + 2*(j%2+1)
        key = f"C-{symbol}-{buy}-1"
        buyer, seller = (owner, "A") if j % 2 else ("A", owner)
        trade = dict(trade_id=key, source="exchange-sim", business_date=batches[0]["as_of"], instrument_id=symbol,
                     buy_order_id=buy, sell_order_id=buy-1, price_ticks=1000, qty_units=10)
        obligations.append(dict(obligation_id=f"{pin}/exchange-sim/2026-12-12/{key}", trade=trade,
                                buyer=buyer, seller=seller, due_date=due, currency="BDT", cash_minor=10000))
        cash = dict(trade_id=key, leg="CASH", date=due, cash_minor=10000, qty_units=0, result="READY")
        stock = dict(trade_id=key, leg="SECURITIES", date=due, cash_minor=0, qty_units=10, result="READY")
        first.append(stock if lane else cash)
        late.append(cash if lane else stock)
    phases = (("first", "2026-12-16", first), ("delayed", "2026-12-17", late))
    for index, (phase, date, rows) in enumerate(phases):
        if revisions is None:
            starts = range(0, trades, burst)
        else:
            # Reserve one opening. Split N-1 nonempty deliveries across the
            # two dates, balancing fresh legs within each date to within one.
            parts = (revisions-index)//2
            starts = [j*trades//parts for j in range(parts)]
        for i, end in zip(starts, [*starts[1:], trades]):
            batches.append(dict(base, delivery_id=f"{phase}-{i}", as_of=date, receipts=rows[i:end]))
    if revisions is None:
        batches.insert(2, dict(batches[1], delivery_id="duplicate"))
    else:
        batches[2]["receipts"].append(dict(first[0]))
    require(len(batches) == count, "wrong schedule")
    return batches, sorted(obligations, key=lambda o: o["due_date"])


def project(config, obligations, scenario):
    """Independently post paired legs in due-date order and reconstruct the ledger."""
    ready = {(r["trade_id"], r["leg"]) for r in scenario["receipts"]}
    balances = {a["account"]: [a["cash_minor"], *a["shares"]] for a in config["accounts"]}
    rows, exceptions = [], []
    for order in obligations:
        trade = order["trade"]
        bank, stock = ["READY" if (trade["trade_id"], leg) in ready else "MISSING"
                       for leg in ("CASH", "SECURITIES")]
        if scenario["as_of"] < order["due_date"]:
            status = "PENDING"
        elif bank == stock == "READY":
            status = "SETTLED"
            lane = 1 + config["instruments"].index(trade["instrument_id"])
            buyer, seller = balances[order["buyer"]], balances[order["seller"]]
            buyer[0] -= order["cash_minor"]
            seller[0] += order["cash_minor"]
            buyer[lane] += trade["qty_units"]
            seller[lane] -= trade["qty_units"]
            require(buyer[0] >= 0 and seller[lane] >= 0, "unfunded synthetic schedule")
        else:
            status = "EXCEPTION"
            exceptions.append(dict(obligation_id=order["obligation_id"], reason="MISSING_CONFIRMATION",
                                   owner="SYNTHETIC_OPERATIONS"))
        rows.append(dict(order, status=status, bank_stub=bank, depository_stub=stock))
    # Every round trip ends flat in the verified portfolio. The actually
    # posted holdings can differ when a burst ends between paired trades.
    positions = []
    for a in config["accounts"]:
        cash, *units = balances[a["account"]]
        holdings = [dict(instrument_id=i, trade_qty_units=t, settled_qty_units=s)
                    for i, t, s in zip(config["instruments"], a["shares"], units)]
        positions.append(dict(account=a["account"], trade_cash_minor=a["cash_minor"],
                              settled_cash_minor=cash, holdings=holdings))
    ledger = dict(obligations=rows, positions=positions, exceptions=exceptions, reconciled=True,
                  pending=sum(o["status"] == "PENDING" for o in rows), settled=sum(o["status"] == "SETTLED" for o in rows))
    state = dict(schema="onemarket.sim.portfolio.settlement.v1", label=LABEL, business_date=config["business_date"],
                 head=scenario["head"], as_of=scenario["as_of"], settlement_rule_set_id=scenario["settlement_rule_set_id"],
                 scenario_hash=digest(canonical(scenario)), ledger=ledger)
    return dict(state=state, state_hash=digest(canonical(state)))


def expected(config, batches, obligations, *, changing=False):
    prior, seen, archive, replies = GENESIS, {}, {}, []
    hashes = set()
    for seq, delivery in enumerate(batches, 1):
        before = len(seen)
        for row in delivery["receipts"]:
            key = row["trade_id"], row["leg"]
            require(seen.setdefault(key, row) == row, "conflicting receipt")
        scenario = {k: delivery[k] for k in ("label", "head", "as_of", "settlement_rule_set_id")}
        scenario["receipts"] = [seen[k] for k in sorted(seen)]
        result = project(config, obligations, scenario)
        if changing:
            require(not seen if seq == 1 else len(seen) > before, "expected empty opening then fresh legs")
            hashes.add(result["state_hash"])
            require(len(hashes) == seq, "repeated projection")
        raw = canonical(dict(schema="onemarket.sim.receipt.v1", sequence=seq, previous=prior,
                             delivery=delivery, state_hash=result["state_hash"]))
        archive[f"{seq:08d}.json"] = raw
        prior = digest(raw)
        reply = canonical(dict(sequence=seq, head=prior, projection=result)) + b"\n"
        replies.append((prior, digest(reply)))
    ledger = result["state"]["ledger"]
    require(len(seen) == 2*len(obligations) == 2*ledger["settled"], "incomplete ledger")
    require(all(p["trade_cash_minor"] == p["settled_cash_minor"] and
                all(h["trade_qty_units"] == h["settled_qty_units"] for h in p["holdings"])
                for p in ledger["positions"]), "final positions diverged")
    return archive, replies, scenario, result


def measure(command, expected_digest):
    # Leave headroom for the environment on macOS. Include a NUL byte and
    # a 64-bit pointer per argument, plus the terminal null pointer.
    require(8 + sum(len(os.fsencode(arg)) + 9 for arg in command) <= 65536, "command argv exceeds 64 KiB")
    start = monotonic_ns()
    raw = subprocess.check_output(command, timeout=120)
    elapsed = monotonic_ns() - start
    require(digest(raw) == expected_digest, "acknowledgement or projection diverged")
    return elapsed


def sample(inbox, tool, source, paths, archive, replies, grouped):
    inbox.mkdir(mode=0o700)
    command = [tool, *source, inbox]
    if grouped:
        timings = [measure([*command, GENESIS, *paths], replies[-1][1])]
    else:
        parent, timings = GENESIS, []
        for path, (head, expected_digest) in zip(paths, replies):
            timings.append(measure([*command, parent, path], expected_digest))
            parent = head
    require(files(inbox) == archive, "revision bytes differ from independent history")
    head, answer = replies[-1]
    replay = measure([*command, head], answer)
    require(files(inbox) == archive, "replay changed receipt history")
    retry = measure([*command, replies[-2][0], paths[-1]], answer)
    require(files(inbox) == archive, "replay or retry changed receipt history")
    return dict(commands_ns=timings, delivery_ns=sum(timings), replay_ns=replay, last_retry_ns=retry)


def summarize(rows, revisions):
    count = len(rows)*revisions
    elapsed = sum(s["delivery_ns"] for s in rows)
    medians = {k: sorted(s[k] for s in rows)[(len(rows)-1)//2]
               for k in ("delivery_ns", "replay_ns", "last_retry_ns")}
    return dict(offered=count, completed=count, invocations=sum(len(s["commands_ns"]) for s in rows),
                elapsed_ns=elapsed, revisions_per_s=count*NS//elapsed, median=medians)


def run(folder, pairs, trades, burst=None, reference=None, *, revisions=None, grouped_only=False, interrupt_after=None):
    require(os.environ.get("ONEMARKET_ENV") == "SIM", "SIM required")
    require(1 <= pairs <= 10, "invalid pair count")
    if revisions is None and burst is None:
        burst = 15
    n = workload(trades, burst, revisions=revisions)
    require(interrupt_after is None or 1 <= interrupt_after < n, "invalid interruption point")
    binaries = dict(sessionctl=CLI, receiptctl=RECEIPTS, settleportfolio=SETTLE,
                    book=CPP / "exchange_sim/continuous-book", risk=CPP / "risk_gateway/risk-gateway")
    modes = {"single": RECEIPTS, "grouped": RECEIPTS}
    if reference is not None:
        # A bare file name would otherwise run a PATH lookup, which could
        # execute a different controller from the one fingerprinted below.
        reference = reference.resolve(strict=True)
        binaries["reference"] = reference
        modes = {"single": RECEIPTS, "reference_single": reference,
                 "grouped": RECEIPTS, "reference_grouped": reference}
    if grouped_only:
        modes = {name: tool for name, tool in modes.items() if name.endswith("grouped")}
    hashes = {name: digest(path.read_bytes()) for name, path in binaries.items()}
    config = read(OPENING)
    size = max(k for k in range(8, 513, 8) if 2*trades % k == 0)
    opening, waves = prepare(folder, config, 2*trades//size, size)
    portfolio = folder / "portfolio"
    lines = subprocess.check_output([CLI, opening, portfolio, GENESIS, *waves], timeout=120).splitlines(keepends=True)
    pin, _ = verify(portfolio, opening, waves, config, size, lines)
    original = files(portfolio)
    source = [opening, portfolio, pin]
    batches, obligations = schedule(pin, trades, burst, revisions=revisions)
    archive, replies, final, result = expected(config, batches, obligations, changing=revisions is not None)
    paths = []
    for i, batch in enumerate(batches, 1):
        paths.append(folder / f"delivery-{i}.json")
        paths[-1].write_bytes(canonical(batch))
    one = folder / "scenario.json"
    one.write_bytes(canonical(final))
    samples, baseline = [], []
    for i in range(pairs):
        order = list(modes) if i % 2 == 0 else list(reversed(modes))
        for mode in order:
            row = sample(folder / f"{mode}-{i+1}", modes[mode], source, paths, archive, replies, mode.endswith("grouped"))
            samples.append(dict(pair=i+1, mode=mode, **row))
        baseline.append(measure([SETTLE, *source, one], digest(canonical(result) + b"\n")))
        require(files(portfolio) == original, "receipt trial changed portfolio")
    details = {}
    if interrupt_after is not None:
        details["restart"] = recover(folder / "interrupted", RECEIPTS, source, paths, archive, replies, interrupt_after)
        require(files(portfolio) == original, "restart changed the closed portfolio")
    require(all(digest(path.read_bytes()) == hashes[k] for k, path in binaries.items()), "binary changed during trial")
    machine = host()
    machine.pop("compile_command", None)
    machine["topology"] = "Local serial SIM commands, private archives and C++ book and risk workers"
    summary = {m: summarize([s for s in samples if s["mode"] == m], n) for m in modes}
    method = ""
    if revisions is not None:
        burst = max(len(batch["receipts"]) for batch in batches)
        details.update(opening_revisions=1, changing_revisions=n-1, distinct_state_hashes=n)
        method += (" Revisions include one empty opening. Every subsequent delivery adds fresh legs. "
                   "One also repeats a prior leg. Burst is the largest observed delivery.")
    if grouped_only:
        details["grouped_only"] = True
        method += " Grouped delivery only. Individual delivery performance was not measured."
    if interrupt_after is not None:
        method += " Separate untimed interruption of a new grouped writer. Retry from the original parent."
    repeated = sum(len(batch["receipts"]) for batch in batches) - 2*trades
    return dict(schema="onemarket.sim.receipt-benchmark.v1", label=LABEL, informational=True, environment="SIM",
                timestamp=datetime.now(timezone.utc).isoformat(), host=machine, binary_hashes=hashes,
                pairs=pairs, trades=trades, distinct_legs=2*trades, burst=burst, repeated_legs=repeated,
                revisions=n, portfolio_head=pin, receipt_head=replies[-1][0], settlement_hash=result["state_hash"],
                samples=samples, summary=summary, one_shot_ns=baseline, one_shot_median_ns=sorted(baseline)[(pairs-1)//2],
                method="Fixed backlog offered at launch. Wall time sums command start through process exit, including "
                       "source checks, durable writes and output. Grouped calls emit one final reply. Separate fresh "
                       "processes measure full replay, final delivery retry and one-shot settlement. Nearest-rank "
                       "medians are local observations. No live throughput claim." + method, **details)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=3)
    parser.add_argument("--trades", type=int, default=128)
    schedule_args = parser.add_mutually_exclusive_group()
    schedule_args.add_argument("--burst", type=int, help="maximum receipt legs per delivery (default 15)")
    schedule_args.add_argument("--revisions", type=int, help="distinct projections including the empty opening "
                               "(4 to min(1024, 1 + 2*trades))")
    parser.add_argument("--grouped-only", action="store_true", help="omit individual delivery timings for long histories")
    parser.add_argument("--interrupt-after", type=int, help="kill a separate SIM writer after this numbered record "
                        "appears, then verify recovery and retry outside the timing samples")
    parser.add_argument("--reference", type=Path, help="trusted reference receiptctl for the selected delivery modes")
    args = parser.parse_args()
    require(os.environ.get("ONEMARKET_ENV") == "SIM", "SIM required")
    base = Path("build/receipts")
    base.mkdir(parents=True, exist_ok=True, mode=0o700)
    # mkdtemp can return absolute paths. Keep up to 1024 delivery arguments short.
    folder = Path(os.path.relpath(tempfile.mkdtemp(dir=base, prefix="bench.")))
    report = run(folder, **vars(args))
    path = folder / "report.json"
    data = json.dumps(report, indent=2, sort_keys=True)
    with path.open("x", encoding="utf-8") as output:
        output.write(data + "\n")
    print("Verified report", path, file=sys.stderr)
    print(data)


if __name__ == "__main__":
    main()
