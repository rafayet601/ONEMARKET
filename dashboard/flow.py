"""Historical projections of a fixed, isolated SYNTHETIC_REFERENCE order-flow exercise."""
from pathlib import Path
import re
import tempfile

if __package__:
    from .market import CLI, DATE, LABEL, MINUTES, TICK, _aggregate, _opening_hash, _order, _risk, practice
    from .practice import _decode, _encode, _require_sim, _snapshot
    from .scenario import _digest, _require, _run
else:
    from market import CLI, DATE, LABEL, MINUTES, TICK, _aggregate, _opening_hash, _order, _risk, practice
    from practice import _decode, _encode, _require_sim, _snapshot
    from scenario import _digest, _require, _run


# Alternating marketable SELL and BUY limits. Never adapt this tape to the
# trader's decision. The first four packets consume 50 shares on each side.
TAPE = (20, 20, 30, 30, 300, 20, 400, 20, 550, 30, 70, 30, 30, 30, 40)
CHECKPOINT = 5


def _sweep(depth, side, qty):
    for price, size in depth["asks" if side == "BUY" else "bids"]:
        qty -= size
        if qty <= 0:
            return price
    raise ValueError("insufficient visible NEXA liquidity")


def _wave(order):
    return dict(requests=[order], close=False, kill=False)


def _receipt(work, opening, waves):
    """Authenticate each committed wave and replay the sealed prefix in a fresh process."""
    work.mkdir()
    config, archive = work / "opening.json", work / "archive"
    config.write_bytes(_encode(opening))
    paths = []
    for i, wave in enumerate(waves):
        path = work / f"wave-{i}.json"
        path.write_bytes(_encode(wave))
        paths.append(path)
    raw = _run(CLI, config, archive, "GENESIS", *paths).splitlines()
    _require(len(raw) == len(waves), "incomplete order flow")
    opening_hash, head = _opening_hash(opening), "GENESIS"
    records = []
    for number, (line, wave) in enumerate(zip(raw, waves), 1):
        ack = _decode(line)
        rec = ack["record"]
        stored = (archive / f"{number:08d}.json").read_bytes()
        _require(rec["schema"] == "onemarket.sim.portfolio.v1" and rec["label"] == LABEL
                 and rec["sequence"] == number and rec["previous"] == head and rec["killed"] is False
                 and rec["opening_sha256"] == opening_hash and _encode(rec["wave"]) == _encode(wave)
                 and stored == _encode(rec) and _digest(rec) == ack["head"], "invalid order flow receipt")
        head = ack["head"]
        records.append(ack)
    _require(_run(CLI, config, archive, head).splitlines() == [raw[-1]], "order flow replay mismatch")
    return records


def _apply(rec, orders, accounts, rule, command):
    """Validate actual executions against the resting price and FIFO position."""
    expected, tape = [], []
    for q in rec["wave"]["requests"]:
        cancel = q["action"] == "CANCEL"
        target = q.get("replaces", q["target_order"])
        if target:
            old = orders[target]
            _require(old["account"] == q["account"] == "TRADER" and old["qty_units"] > 0
                     and (cancel or (old["action"] == q["action"] and old["qty_units"] == q["qty_units"])),
                     "invalid flow amendment")
            old["qty_units"] = 0
        command += 2 if "replaces" in q else 1
        if not cancel:
            orders[command] = dict(q)
        status = "CANCELED" if cancel else "REPLACED" if target else "ROUTED"
        expected.append(dict(status=status, order_id=target if cancel else command, retry=False, rule_set_id=rule))
    _require(_encode(rec["decisions"]) == _encode(expected), "unexpected order flow decision")
    for n, trade in enumerate(rec["trades"], 1):
        incoming = orders[command]
        buy = incoming["action"] == "BUY"
        price, qty = trade["price_ticks"], trade["qty_units"]
        resting = [(o["price_ticks"] if buy else -o["price_ticks"], i) for i, o in orders.items()
                   if o["qty_units"] and o["action"] != incoming["action"]]
        _require(resting, "fill without resting liquidity")
        _, maker = min(resting)
        old = orders[maker]
        symbol = incoming["instrument_id"]
        want = dict(id=f"C-{symbol}-{command}-{n}", instrument_id=symbol,
                    buy_order_id=command if buy else maker, sell_order_id=maker if buy else command,
                    price_ticks=old["price_ticks"], qty_units=min(old["qty_units"], incoming["qty_units"]))
        _require(_encode(trade) == _encode(want) and old["account"] != incoming["account"]
                 and (price <= incoming["price_ticks"] if buy else price >= incoming["price_ticks"]),
                 "unexpected FIFO execution")
        for order in (old, incoming):
            order["qty_units"] -= qty
            account = accounts[order["account"]]
            delta = qty if order["action"] == "BUY" else -qty
            account["shares"][0] += delta
            account["cash_minor"] -= price * delta
        tape.append(dict(side=incoming["action"], price=price, qty=qty,
                         own="TRADER" in (old["account"], incoming["account"])))
    for a in accounts.values():
        a.update(held_minor=0, reserved=[0])
    for q in orders.values():
        _require(q["account"] != "FLOW" or q["qty_units"] == 0, "unfilled external order")
        a = accounts[q["account"]]
        if q["action"] == "BUY":
            a["held_minor"] += q["qty_units"] * q["price_ticks"]
        else:
            a["reserved"][0] += q["qty_units"]
    _require(_encode(list(accounts.values())) == _encode(rec["accounts"]), "flow account or hold mismatch")
    return command, tape


def _frames(opening, receipts):
    accounts = {a["account"]: dict(account=a["account"], cash_minor=a["cash_minor"], shares=a["shares"].copy())
                for a in opening["accounts"]}
    symbol, = opening["instruments"]
    rule = "sha256:" + _digest(dict(_risk(), instrument_id=symbol))
    orders, history, frames = {}, [], []
    command = 0
    for ack in receipts:
        rec, head = ack["record"], ack["head"]
        history.append(rec)
        command, tape = _apply(rec, orders, accounts, rule, command)
        # Practice's projection checks the C++ open-order digest for each prefix.
        snap = _snapshot([symbol], history, head)
        account, depth = snap["account"], snap["depth"][0]
        own = snap["orders"][0] if snap["orders"] else {}
        number, price, remaining = own.get("order_id", 0), own.get("price_ticks", 0), own.get("remaining", 0)
        ahead = sum(q["qty_units"] for i, q in orders.items() if i < number and q["price_ticks"] == price
                    and q["action"] == own["side"]) if remaining else 0
        filled = sum(t["qty_units"] for t in snap["trades"])
        gross = sum(t["price_ticks"] * t["qty_units"] for t in snap["trades"])
        _require(0 <= filled + remaining <= 100 and depth["bids"][0][0] < depth["asks"][0][0],
                 "invalid NEXA projection")
        frames.append(dict(head=head, **depth, trades=tape, order=number, price=price, open=remaining,
                           ahead=ahead, filled=filled, gross=gross,
                           cashAvailable=account["cash_minor"] - account["held_minor"],
                           sharesAvailable=account["shares"][0] - account["reserved"][0]))
    return frames


def build_flow(market):
    """Build the fourteen finite NEXA paths without touching the practice session."""
    _require_sim()
    stock, = [s for s in market["instruments"] if s["symbol"] == "NEXA"]
    symbol, mid = stock["id"], stock["last"]
    _require(market["source"] == "sessionctl" and market["date"] == DATE and type(symbol) is int and symbol == 123456
             and stock["head"] == market["head"] and isinstance(stock["head"], str)
             and re.fullmatch("[0-9a-f]{64}", stock["head"]) and len(stock["tape"]) == 4 * MINUTES
             and type(mid) is int and mid == stock["bars"][-1][4] and mid % TICK == 0, "invalid NEXA source")
    # Regenerate the practice quote ladder from the same trade history without
    # touching the caller's market or duplicating the thin inside quote rules.
    expected = dict(id=symbol, symbol="NEXA", tape=stock["tape"])
    _aggregate(expected)
    _require(all(_encode(stock[k]) == _encode(expected[k]) for k in ("last", "bars", "bids", "asks")),
             "invalid NEXA history or practice depth")
    opening, seed = practice(dict(label=market["label"], instruments=[stock]))
    opening["accounts"].insert(0, dict(account="FLOW", cash_minor=100_000_000, shares=[10000], entitled=[True]))
    flow = [_wave(_order("FLOW", f"tape-{i}", symbol, "BUY" if i % 2 else "SELL",
                         mid + (3 if i % 2 else -2) * TICK, qty)) for i, qty in enumerate(TAPE)]
    paths = {}
    with tempfile.TemporaryDirectory(prefix="onemarket-flow-") as root:
        for side, sign in (("BUY", -1), ("SELL", 1)):
            for style, limit in (("JOIN", mid + sign * TICK), ("IMPROVE", mid), ("CROSS", _sweep(stock, side, 100))):
                base = f"{side}-{style}"
                entry = _wave(_order("TRADER", "entry", symbol, side, limit, 100))
                waves = [seed, entry, *flow]
                keep = _frames(opening, _receipt(Path(root) / base, opening, waves))
                point = keep[CHECKPOINT]
                _require(keep[-1]["filled"] == 100 and keep[-1]["open"] == 0, "incomplete KEEP path")
                # Waiting places no order. Preserve a common timeline without
                # manufacturing a new receipt or displaying the last trade twice.
                keep.insert(CHECKPOINT + 1, dict(point, trades=[]))
                paths[base + "-KEEP"] = keep
                if style == "CROSS":
                    _require(keep[1]["filled"] == 100, "incomplete entry sweep")
                    continue
                qty = point["open"]
                _require((style == "JOIN" and point["ahead"] > 0 and qty == 100)
                         or (style == "IMPROVE" and point["ahead"] == 0 and qty == 50), "invalid flow checkpoint")
                cancel = dict(_order("TRADER", "cancel", symbol, "CANCEL", 0, 0), target_order=point["order"])
                replace = dict(_order("TRADER", "replace", symbol, side, _sweep(point, side, qty), qty),
                               replaces=point["order"])
                for action, q in (("CANCEL", cancel), ("REPLACE", replace)):
                    key = base + "-" + action
                    fork = CHECKPOINT + 1
                    branch = [*waves[:fork], _wave(q), *waves[fork:]]
                    frames = _frames(opening, _receipt(Path(root) / key, opening, branch))
                    total = point["filled"] if action == "CANCEL" else 100
                    _require(frames[:fork] == keep[:fork] and all(f["open"] == 0 and f["filled"] == total
                             for f in frames[fork:]), "divergent order flow branch")
                    paths[key] = frames
    return dict(symbol="NEXA", mid=mid, checkpoint=CHECKPOINT, paths=paths)
