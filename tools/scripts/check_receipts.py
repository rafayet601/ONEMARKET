"""Exercise paired gross settlement and restart through the public SIM CLIs."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import tempfile

from run_continuous import (FIX, GENESIS, LABEL, OPENING, canonical, check_records,
                            digest, files, invoke, read, require, scenario, settle)

CLI = Path("build/tools/receiptctl")
FIXTURE = FIX / "posttrade/continuous.json"


def deliveries(seed, date):
    cash_a, stock_a, cash_b, stock_b = seed["receipts"]

    def delivery(name, as_of, *rows):
        return dict(seed, delivery_id=name, as_of=as_of, receipts=list(rows))

    start = delivery("open", date)
    first, last = cash_a["date"], cash_b["date"]
    return [
        start, delivery("cash-a", first, cash_a), delivery("repeat-a", first, cash_a),
        delivery("stock-b", last, stock_b), delivery("late-stock-a", last, stock_a),
        delivery("late-cash-b", last, cash_b),
    ], [
        start, delivery("stock-a", first, stock_a), delivery("cash-b", last, cash_b),
        delivery("pair", last, stock_b, cash_a),
    ]


def projection(delivery, received, date):
    """Independent fixture arithmetic. No asset moves until both legs are ready."""
    inputs = {k: delivery[k] for k in ("label", "head", "as_of", "settlement_rule_set_id")}
    inputs["receipts"] = [received[k] for k in sorted(received)]
    obligations, exceptions, moved = [], [], []
    for symbol, qty, seller, due in [(123456, 20, "B", "2026-12-15"), (123457, 60, "C", "2026-12-16")]:
        key = f"C-{symbol}-2-1"
        identity = f"{delivery['head']}/exchange-sim/{date}/{key}"
        cash, stock = [received.get((key, leg), {}).get("result", "MISSING") for leg in ("CASH", "SECURITIES")]
        if delivery["as_of"] < due:
            status = "PENDING"
        elif cash == stock == "READY":
            status = "SETTLED"
        else:
            status = "EXCEPTION"
            reason = "LEG_FAILED" if "FAILED" in (cash, stock) else "MISSING_CONFIRMATION"
            exceptions.append(dict(obligation_id=identity, reason=reason, owner="SYNTHETIC_OPERATIONS"))
        moved.append(qty if status == "SETTLED" else 0)
        trade = dict(trade_id=key, source="exchange-sim", business_date=date, instrument_id=symbol,
                     buy_order_id=1, sell_order_id=2, price_ticks=1000, qty_units=qty)
        obligations.append(dict(obligation_id=identity, trade=trade, buyer="A", seller=seller, due_date=due,
                                currency="BDT", cash_minor=1000*qty, bank_stub=cash, depository_stub=stock,
                                status=status))

    def position(account, projected, settled, holdings, posted):
        return dict(account=account, trade_cash_minor=projected, settled_cash_minor=settled,
                    holdings=[dict(instrument_id=i, trade_qty_units=q, settled_qty_units=s)
                              for i, q, s in zip((123456, 123457), holdings, posted)])

    x, y = moved
    positions = [position("A", 20000, 100000-1000*(x+y), (20, 60), (x, y)),
                 position("B", 20000, 1000*x, (40, 0), (60-x, 0)),
                 position("C", 60000, 1000*y, (0, 0), (0, 60-y))]
    ledger = dict(obligations=obligations, positions=positions, exceptions=exceptions, reconciled=True,
                  pending=sum(o["status"] == "PENDING" for o in obligations), settled=sum(q > 0 for q in moved))
    state = dict(schema="onemarket.sim.portfolio.settlement.v1", label=LABEL, head=delivery["head"],
                 business_date=date, as_of=delivery["as_of"], settlement_rule_set_id=delivery["settlement_rule_set_id"],
                 scenario_hash=digest(canonical(inputs)), ledger=ledger)
    return dict(state_hash=digest(canonical(state)), state=state)


def expected(batch, received, date, seq, parent):
    for row in batch["receipts"]:
        key = row["trade_id"], row["leg"]
        require(received.setdefault(key, row) == row, "conflicting test fixture")
    result = projection(batch, received, date)
    record = canonical(dict(schema="onemarket.sim.receipt.v1", sequence=seq, previous=parent,
                            delivery=batch, state_hash=result["state_hash"]))
    ack = dict(sequence=seq, head=digest(record), projection=result)
    return record, ack


class Exercise:
    def __init__(self, folder, seed):
        self.folder = folder
        folder.mkdir(mode=0o700)
        self.portfolio, self.inbox = folder / "portfolio", folder / "inbox"
        self.portfolio.mkdir(mode=0o700)
        self.inbox.mkdir(mode=0o700)
        opening = read(OPENING)
        self.date = opening["business_date"]
        waves = scenario(*opening["instruments"])
        paths = [self.write(f"wave-{i}.json", wave) for i, wave in enumerate(waves, 1)]
        raw = invoke(self.portfolio, GENESIS, *paths)
        self.pin = check_records(self.portfolio, waves, raw, opening)
        require(self.pin == seed["head"] and seed["label"] == LABEL, "wrong portfolio fixture")
        self.source = files(self.portfolio)
        closed = json.loads(raw.splitlines()[-1])["record"]["accounts"]
        self.oneshot = settle(self.portfolio, self.pin, opening, closed)

    def write(self, name, value):
        path = self.folder.joinpath(name)
        path.write_bytes(canonical(value))
        return path

    def command(self, inbox, parent, path=None, pin=None, discard=False):
        args = [CLI, OPENING, self.portfolio, pin or self.pin, inbox, parent]
        if path is not None:
            args.append(path)
        proc = subprocess.run(args, timeout=30, stdout=subprocess.DEVNULL if discard else subprocess.PIPE,
                              stderr=subprocess.PIPE)
        require(files(self.portfolio) == self.source, "receipt processing mutated the portfolio")
        return proc

    def replay(self, inbox, parent, path=None, *, answer=None, pin=None):
        before = files(inbox)
        proc = self.command(inbox, parent, path, pin)
        require(files(inbox) == before, "replay, retry or refusal changed receipt history")
        if answer is None:
            require(proc.returncode == 1 and not proc.stdout and proc.stderr, "missing refusal or leaked result")
        else:
            require(proc.returncode == 0 and proc.stdout == answer, "restart or exact retry diverged")

    def run(self, batches, lose=False):
        received, history, retries = {}, {}, []
        parent = GENESIS
        for seq, batch in enumerate(batches, 1):
            path = self.write(f"delivery-{seq}.json", batch)
            record, ack = expected(batch, received, self.date, seq, parent)
            answer = canonical(ack) + b"\n"
            discard = lose and seq == 2
            proc = self.command(self.inbox, parent, path, discard=discard)
            require(proc.returncode == 0 and (discard or proc.stdout == answer),
                    f"unexpected delivery {seq}: {proc.stderr[:300]!r}")
            history[f"{seq:08d}.json"] = record
            require(files(self.inbox) == history, "receipt chain, hash or append count mismatch")
            if discard:
                self.replay(self.inbox, parent, path, answer=answer)
            retries.append((parent, path, answer))
            parent = ack["head"]
            self.replay(self.inbox, parent, answer=answer)
        for prior, path, answer in retries:
            self.replay(self.inbox, prior, path, answer=answer)
        require(canonical(ack["projection"]) + b"\n" == self.oneshot, "one-shot settlement divergence")
        require(all(not f.is_symlink() and f.stat().st_mode & 0o077 == 0 for f in self.inbox.iterdir()),
                "receipt file permissions")
        self.write("projection.json", ack["projection"])
        return parent, history

    def negatives(self, batches, head, history):
        start, first = batches[:2]
        wrong = "0" * 64
        previous = digest(history["00000001.json"])
        self.replay(self.inbox, previous)
        self.replay(self.inbox, head, pin=wrong)
        self.replay(self.inbox, head, self.folder / "delivery-2.json")
        self.replay(self.inbox, previous, self.write("conflict.json", dict(first, receipts=[])))
        base = dict(batches[-1], delivery_id="new")
        self.replay(self.inbox, previous, self.write("stale.json", base))
        cash = base["receipts"][0]
        cases = [dict(head=wrong), dict(settlement_rule_set_id="sha256:" + wrong), dict(label="UNKNOWN"),
                 dict(delivery_id="bad/id"), dict(delivery_id="open"), dict(as_of=self.date, receipts=[]),
                 dict(receipts=[dict(cash, result="FAILED")]), dict(receipts=[dict(cash, cash_minor=1)]),
                 dict(receipts=[dict(cash, trade_id="unmatched")]), dict(receipts=[dict(cash, date=self.date)])]
        for i, change in enumerate(cases):
            self.replay(self.inbox, head, self.write(f"refusal-{i}.json", dict(base, **change)))
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            empty = Path(tmp)
            self.replay(empty, GENESIS, self.folder / "delivery-2.json")
            self.replay(empty, GENESIS, self.write("wrong-date.json", dict(start, as_of=first["as_of"])))
        # Rehash every revision after changing an earlier economic result.
        # Even a matching final pin cannot make that result valid.
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            damaged = Path(tmp)
            forged = GENESIS
            for name, raw in history.items():
                item = dict(json.loads(raw), previous=forged)
                if item["sequence"] == 2:
                    item["state_hash"] = wrong
                data = canonical(item)
                path = damaged.joinpath(name)
                path.write_bytes(data)
                path.chmod(0o600)
                forged = digest(data)
            require(forged != head, "unmodified tamper case")
            self.replay(damaged, forged)
            self.replay(damaged, GENESIS, self.folder / "delivery-1.json")

    def grouped(self, history, head):
        # A bad fourth delivery leaves exactly the first three commits.
        # Recover using the original parent, even if no stdout was retained.
        inbox = self.folder / "grouped"
        inbox.mkdir(mode=0o700)
        paths = [self.folder / f"delivery-{i}.json" for i in range(1, 7)]
        invalid = self.write("invalid-fourth.json", dict(read(paths[3]), head="0" * 64))

        def send(batch):
            return subprocess.run([CLI, OPENING, self.portfolio, self.pin, inbox, GENESIS, *batch],
                                  capture_output=True, timeout=30)

        partial = send([*paths[:3], invalid, *paths[4:]])
        prefix = {name: history[name] for name in sorted(history)[:3]}
        require(partial.returncode == 1 and not partial.stdout and files(inbox) == prefix,
                "failed suffix advanced past the valid prefix or emitted a result")
        divergent = send([paths[0], paths[2], paths[1]])
        require(divergent.returncode == 1 and not divergent.stdout and files(inbox) == prefix,
                "conflicting receipt prefix accepted")
        final = canonical(dict(head=head, sequence=6, projection=json.loads(self.oneshot))) + b"\n"
        for _ in range(2):
            proc = send(paths)
            require(proc.returncode == 0 and proc.stdout == final and files(inbox) == history,
                    "grouped recovery diverged from individual receipt deliveries")
        earlier = send(paths[:3])
        require(earlier.returncode == 0 and files(inbox) == history, "historical group not replayable")
        self.replay(self.inbox, digest(history["00000002.json"]), paths[2], answer=earlier.stdout)
        self.replay(inbox, head, answer=final)

    def race(self, first, other, history):
        # Only the writer whose parent still matches may publish.
        with tempfile.TemporaryDirectory(dir=self.folder) as tmp:
            inbox = Path(tmp)
            initial = history["00000001.json"]
            (inbox / "00000001.json").write_bytes(initial)
            (inbox / "00000001.json").chmod(0o600)
            parent = digest(initial)
            pair = (first, other)
            with ThreadPoolExecutor(max_workers=2) as pool:
                writers = [pool.submit(self.command, inbox, parent, self.write(f"writer-{i}.json", batch))
                           for i, batch in enumerate(pair)]
                responses = [writer.result() for writer in writers]
            codes = [proc.returncode for proc in responses]
            require(sorted(codes) == [0, 1] and not responses[codes.index(1)].stdout, "competing writers acknowledged")
            winner = codes.index(0)
            record, ack = expected(pair[winner], {}, self.date, 2, parent)
            answer = canonical(ack) + b"\n"
            require(responses[winner].stdout == answer and
                    files(inbox) == {"00000001.json": initial, "00000002.json": record}, "writer race diverged")
            self.replay(inbox, ack["head"], answer=answer)


def main():
    require(os.environ.get("ONEMARKET_ENV") == "SIM", "SIM required")
    seed = read(FIXTURE)
    batches, alternate = deliveries(seed, read(OPENING)["business_date"])
    base = Path("build/receipts")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix="new.", dir=base))
    first = Exercise(run / "first", seed)
    head, history = first.run(batches)
    restarted = Exercise(run / "restart", seed)
    require(restarted.run(batches, lose=True) == (head, history) and restarted.source == first.source,
            "lost response changed archive bytes")
    other = Exercise(run / "alternate", seed)
    require(other.run(alternate)[0] != head and other.oneshot == first.oneshot, "arrival order changed settlement")
    first.negatives(batches, head, history)
    first.race(batches[1], alternate[1], history)
    first.grouped(history, head)
    print(LABEL, "verified two receipt histories, lost reply, grouped recovery, competing writers and tamper refusal in", run)
    print("Receipt head", head)
    print("Settlement state", json.loads(first.oneshot)["state_hash"])


if __name__ == "__main__":
    main()
