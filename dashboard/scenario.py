"""SYNTHETIC_REFERENCE desk exercise. Only the built-in SIM script can run."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile

if __package__:
    from .market import CLI, DATE, LABEL, LOT, ROOT, TICK, _opening_hash, _order, _risk, practice
    from .practice import _decode, _encode, _require_sim, _snapshot
else:
    from market import CLI, DATE, LABEL, LOT, ROOT, TICK, _opening_hash, _order, _risk, practice
    from practice import _decode, _encode, _require_sim, _snapshot


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _digest(document):
    return sha256(_encode(document)).hexdigest()


def _run(*args):
    return subprocess.check_output(args, cwd=ROOT, env={"ONEMARKET_ENV": "SIM"},
                                   stdin=subprocess.DEVNULL, timeout=30)


def _plan(stock, seed):
    mid, instrument = stock["last"], stock["id"]
    _require(type(mid) is int and mid % TICK == 0, "invalid NEXA mid price")
    for side, sign in (("asks", 1), ("bids", -1)):
        levels = stock[side]
        _require(len(levels) == 8 and all(
            type(p) is int and p == mid + sign * TICK * n and type(q) is int and q > 0 and q % LOT == 0
            for n, (p, q) in enumerate(levels, 1)), "invalid NEXA depth")
    bid, size = stock["bids"][0]
    _require(size > 30, "insufficient opening depth")
    # Each step names the actor responsible for the resulting state. Cancel
    # displays the released remainder while the actual command carries zeros.
    actions = [
        ("OPEN", "MAKER", 0, 0),
        ("BUY", "TRADER", 100, mid),
        ("PARTIAL", "MAKER", 60, mid),
        ("CANCEL", "TRADER", 40, mid),
        ("SELL", "TRADER", 30, bid),
        ("REJECT", "TRADER", 200, stock["asks"][0][0]),
        ("CLOSE", "MAKER", 0, 0),
    ]

    def cancel(account, target):
        q = _order(account, f"release-{target}", instrument, "CANCEL", 0, 0)
        return dict(q, target_order=target)

    waves = [seed]
    for action, actor, qty, price in actions[1:-1]:
        side = "SELL" if action in ("PARTIAL", "SELL") else "BUY"
        q = cancel(actor, 17) if action == "CANCEL" else _order(actor, action, instrument, side, price, qty)
        waves.append(dict(requests=[q], kill=False, close=False))
    # The final snapshot has a single closing command, just as practice does.
    # Only the original sixteen MAKER quotes are still live.
    waves.append(dict(requests=[cancel("MAKER", i) for i in range(1, 16)], kill=False, close=False))
    waves.append(dict(requests=[cancel("MAKER", 16)], kill=False, close=True))
    return actions, waves


def _project(work, opening, waves, actions):
    config, archive = work / "opening.json", work / "archive"
    config.write_bytes(_encode(opening))
    paths = []
    for i, wave in enumerate(waves):
        path = work / f"step-{i}.json"
        path.write_bytes(_encode(wave))
        paths.append(path)
    raw = _run(CLI, config, archive, "GENESIS", *paths).splitlines()
    _require(len(raw) == len(waves), "incomplete exercise history")
    instrument, = opening["instruments"]
    rules = dict(_risk(), instrument_id=instrument)
    pin = "sha256:" + _digest(rules)
    opening_hash = _opening_hash(opening, rules)
    head = "GENESIS"
    records, steps = [], []
    command = 0
    for number, (line, wave) in enumerate(zip(raw, waves), 1):
        ack = _decode(line)
        record = ack["record"]
        stored = (archive / f"{number:08d}.json").read_bytes()
        _require(record["schema"] == "onemarket.sim.portfolio.v1" and record["label"] == LABEL
                 and stored == _encode(record) and sha256(stored).hexdigest() == ack["head"]
                 and record["sequence"] == number and record["previous"] == head
                 and record["opening_sha256"] == opening_hash and record["wave"] == wave
                 and record["killed"] is False, "invalid exercise receipt")
        expected = []
        for q in wave["requests"]:
            if q["key"] == "REJECT":
                status, order = "INSUFFICIENT_CASH", 0
            else:
                command += 1
                status, order = ("CANCELED", q["target_order"]) if q["action"] == "CANCEL" else ("ROUTED", command)
            expected.append(dict(status=status, order_id=order, retry=False, rule_set_id=pin))
        _require(_encode(record["decisions"]) == _encode(expected), "unexpected order decision")
        head = ack["head"]
        records.append(record)
        if number == len(waves) - 1:
            continue  # The two cleanup waves form a single desk action.
        snap = _snapshot(opening["instruments"], records, head)
        action, actor, qty, price = actions[len(steps)]
        if action == "CLOSE":
            snap.pop("decision")
        steps.append(dict(action=action, actor=actor, qty=qty, price=price, snapshot=snap))
    _require(_run(CLI, config, archive, head).splitlines() == [raw[-1]], "exercise replay mismatch")
    return records, steps


def _verify_economics(opening, records, steps):
    instrument, = opening["instruments"]
    maker, trader = opening["accounts"]
    purchase, sale = steps[2], steps[4]
    expected = {
        3: (18, 17, 18, purchase),
        5: (20, 9, 20, sale),
    }
    total_cash = maker["cash_minor"] + trader["cash_minor"]
    total_qty = maker["shares"][0] + trader["shares"][0]
    cash, shares = trader["cash_minor"], trader["shares"][0]
    held = [0, steps[1]["price"] * 100, purchase["price"] * 40, 0, 0, 0, 0, 0]
    tape = []
    for number, record in enumerate(records, 1):
        fills = []
        if number in expected:
            incoming, buy, sell, action = expected[number]
            price, qty = action["price"], action["qty"]
            trade_id = f"C-{instrument}-{incoming}-1"
            fills.append(dict(id=trade_id, instrument_id=instrument, buy_order_id=buy, sell_order_id=sell,
                              price_ticks=price, qty_units=qty))
            buying = buy == 17
            cash += (-1 if buying else 1) * qty * price
            shares += qty if buying else -qty
            tape.insert(0, dict(id=trade_id, instrument_id=instrument, side="BUY" if buying else "SELL",
                                price_ticks=price, qty_units=qty))
        a, b = record["accounts"]
        _require(record["trades"] == fills and a["account"] == "MAKER" and b["account"] == "TRADER"
                 and a["cash_minor"] == total_cash - cash and a["shares"] == [total_qty - shares]
                 and b["cash_minor"] == cash and b["shares"] == [shares]
                 and b["held_minor"] == held[number-1] and b["reserved"] == [0],
                 "exercise cash, shares or execution mismatch")
        if number != len(records) - 1:
            step = steps[-1] if number == len(records) else steps[number-1]
            snapshot = step["snapshot"]
            _require(snapshot["trades"] == tape, "exercise tape mismatch")
            _require(dict(account="TRADER", **snapshot["account"]) == b, "exercise account mismatch")
    _require(not records[-1]["live_orders"] and all(
        a["held_minor"] == 0 and a["reserved"] == [0] for a in records[-1]["accounts"]),
        "unreleased closing collateral")


def _settle(work, records, head):
    # Use the existing independently pinned gross fixture and its actual
    # business calendar. Every confirmed fill gets two synthetic READY legs.
    gross = _decode((ROOT / "config/rules/syn-gross.r1.json").read_bytes())
    pin = _decode((ROOT / "tests/fixtures/posttrade/continuous.json").read_bytes())["settlement_rule_set_id"]
    _require(pin == "sha256:" + _digest(gross), "unexpected gross settlement rules")
    rules = gross["rules"]
    fills = [t for r in records for t in r["trades"]]
    instrument = fills[0]["instrument_id"]
    schedule, = [i for i in rules["instruments"] if i["instrument_id"] == instrument]
    dates = rules["business_dates"]
    due = dates[dates.index(DATE) + schedule["business_days"]]
    receipts, obligations = [], []
    for fill, buyer, seller in zip(fills, ("TRADER", "MAKER"), ("MAKER", "TRADER")):
        qty, trade_id = fill["qty_units"], fill["id"]
        cash = fill["price_ticks"] * qty
        for leg, amount, units in (("CASH", cash, 0), ("SECURITIES", 0, qty)):
            receipts.append(dict(trade_id=trade_id, date=due, leg=leg, result="READY",
                                 cash_minor=amount, qty_units=units))
        trade = dict(fill, source="exchange-sim", business_date=DATE, trade_id=trade_id)
        del trade["id"]
        obligations.append(dict(obligation_id=f"{head}/exchange-sim/{DATE}/{trade_id}",
                                trade=trade, buyer=buyer, seller=seller, due_date=due, currency="BDT",
                                cash_minor=cash, bank_stub="READY", depository_stub="READY", status="SETTLED"))
    scenario = dict(label=LABEL, as_of=due, head=head, settlement_rule_set_id=pin, receipts=receipts)
    path = work / "confirmations.json"
    path.write_bytes(_encode(scenario))
    result = _decode(_run(ROOT / "build/tools/settleportfolio", work / "opening.json", work / "archive", head, path))
    positions = []
    for account in records[-1]["accounts"]:
        qty, cash = account["shares"][0], account["cash_minor"]
        positions.append(dict(account=account["account"], trade_cash_minor=cash, settled_cash_minor=cash,
                              holdings=[dict(instrument_id=instrument, trade_qty_units=qty, settled_qty_units=qty)]))
    ledger = dict(obligations=obligations, positions=positions, settled=2, pending=0, exceptions=[], reconciled=True)
    expected = dict(schema="onemarket.sim.portfolio.settlement.v1", label=LABEL, business_date=DATE, as_of=due,
                    head=head, settlement_rule_set_id=pin, scenario_hash=_digest(scenario), ledger=ledger)
    _require(_encode(result) == _encode(dict(state=expected, state_hash=_digest(expected))),
             "gross settlement mismatch")
    return result


def _projection(opening, final, scenario):
    """Calculate the expected paired transfers independently for one desk revision."""
    state = deepcopy(final)
    state.update(as_of=scenario["as_of"], scenario_hash=_digest(scenario))
    ledger = state["ledger"]
    ledger.update(pending=0, settled=0, exceptions=[])
    legs = {(r["trade_id"], r["leg"]): r["result"] for r in scenario["receipts"]}
    cash = {a["account"]: a["cash_minor"] for a in opening["accounts"]}
    shares = {a["account"]: a["shares"][0] for a in opening["accounts"]}
    for o in ledger["obligations"]:
        trade = o["trade"]
        bank = legs.get((trade["trade_id"], "CASH"), "MISSING")
        stock = legs.get((trade["trade_id"], "SECURITIES"), "MISSING")
        o.update(bank_stub=bank, depository_stub=stock)
        if state["as_of"] < o["due_date"]:
            o["status"] = "PENDING"
            ledger["pending"] += 1
        elif bank == stock == "READY":
            o["status"] = "SETTLED"
            ledger["settled"] += 1
            for account, sign in ((o["buyer"], 1), (o["seller"], -1)):
                cash[account] -= sign * o["cash_minor"]
                shares[account] += sign * trade["qty_units"]
        else:
            o["status"] = "EXCEPTION"
            ledger["exceptions"].append(dict(obligation_id=o["obligation_id"], reason="MISSING_CONFIRMATION",
                                             owner="SYNTHETIC_OPERATIONS"))
    for position in ledger["positions"]:
        account = position["account"]
        holding, = position["holdings"]
        position["settled_cash_minor"] = cash[account]
        holding["settled_qty_units"] = shares[account]
    return dict(state=state, state_hash=_digest(state))


def _timeline(work, opening, settlement):
    """Append the five fixture deliveries and check every canonical receipt against the archive."""
    final = settlement["state"]
    complete = _decode((work / "confirmations.json").read_bytes())
    _require(_digest(complete) == final["scenario_hash"], "unbound desk confirmations")
    buy_cash, buy_stock, sale_cash, sale_stock = complete["receipts"]
    due = complete["as_of"]
    stages = (("trade-date", DATE, []), ("cash", due, [buy_cash, sale_cash]),
              ("cash-repeat", due, [buy_cash]), ("purchase", due, [buy_stock]), ("sale", due, [sale_stock]))
    inbox = work / "inbox"
    command = (ROOT / "build/tools/receiptctl", work / "opening.json", work / "archive", final["head"], inbox)
    previous, confirmed, timeline = "GENESIS", {}, []
    for number, (name, date, batch) in enumerate(stages, 1):
        delivery = dict(complete, delivery_id=name, as_of=date, receipts=batch)
        path = work / f"delivery-{number}.json"
        path.write_bytes(_encode(delivery))
        raw = _run(*command, previous, path)
        for leg in batch:
            key = leg["trade_id"], leg["leg"]
            _require(confirmed.setdefault(key, leg) == leg, "conflicting desk confirmation")
        scenario = dict(complete, as_of=date, receipts=[confirmed[k] for k in sorted(confirmed)])
        expected = _projection(opening, final, scenario)
        revision = dict(schema="onemarket.sim.receipt.v1", sequence=number, previous=previous,
                        delivery=delivery, state_hash=expected["state_hash"])
        stored = (inbox / f"{number:08d}.json").read_bytes()
        _require(stored == _encode(revision), "receipt revision mismatch")
        previous = sha256(stored).hexdigest()
        ack = dict(head=previous, sequence=number, projection=expected)
        _require(raw == _encode(ack) + b"\n", "receipt projection mismatch")
        timeline.append(_decode(raw))
    _require(_run(*command, previous) == raw, "receipt replay mismatch")
    _require(_encode(timeline[-1]["projection"]) == _encode(settlement), "receipt settlement mismatch")
    return timeline


def build_scenario(market):
    """Replay the fixed NEXA exercise in isolation from the practice account."""
    _require_sim()
    stock, = [s for s in market["instruments"] if s["symbol"] == "NEXA"]
    _require(market["source"] == "sessionctl" and market["date"] == DATE and stock["id"] == 123456
             and stock["head"] == market["head"] and stock["last"] == stock["bars"][-1][4],
             "expected verified NEXA market")
    # Gross settlement requires a schedule for every instrument in a session.
    # Its pinned calendar covers NEXA but not the whole five-symbol dashboard.
    opening, seed = practice(dict(label=market["label"], instruments=[stock]))
    actions, waves = _plan(stock, seed)
    with tempfile.TemporaryDirectory(prefix="onemarket-desk-") as folder:
        work = Path(folder)
        records, steps = _project(work, opening, waves, actions)
        _verify_economics(opening, records, steps)
        head = steps[-1]["snapshot"]["head"]
        settlement = _settle(work, records, head)
        timeline = _timeline(work, opening, settlement)
    return dict(label=LABEL, symbol=stock["symbol"], instrument_id=stock["id"], head=head,
                market_head=market["head"], steps=steps, settlement=settlement, timeline=timeline)
