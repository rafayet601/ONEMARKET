"""SYNTHETIC_REFERENCE tape and depth from the local OMS and matching engine."""
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "build/tools/sessionctl"
LABEL = "SYNTHETIC_REFERENCE"
DATE = "2026-12-12"
TICK = 5
LOT = 10
START = 600
MINUTES = 180

# Ten-minute price targets for the fictional issuers' limit orders.
ISSUERS = (
    ("NEXA", "Nexa Dynamics", 12525, (
        12515, 12590, 12540, 12455, 12585, 12610, 12575, 12675, 12700,
        12630, 12585, 12655, 12735, 12710, 12680, 12760, 12740, 12865, 12840)),
    ("ORBT", "Orbitra Networks", 8765, (
        8795, 8810, 8840, 8780, 8725, 8740, 8710, 8660, 8675,
        8715, 8680, 8640, 8595, 8550, 8610, 8620, 8590, 8650, 8645)),
    ("FLUX", "Fluxora Power", 16120, (
        16140, 16260, 16310, 16295, 16355, 16435, 16405, 16515, 16505,
        16455, 16390, 16490, 16435, 16590, 16615, 16695, 16630, 16690, 16745)),
    ("VELA", "Velara Textiles", 5390, (
        5385, 5350, 5390, 5410, 5380, 5360, 5410, 5425, 5440,
        5405, 5415, 5445, 5430, 5455, 5505, 5490, 5455, 5480, 5435)),
    ("AXIS", "Axionis Logistics", 10320, (
        10300, 10250, 10310, 10365, 10330, 10390, 10330, 10290, 10240,
        10150, 10105, 10140, 10185, 10150, 10210, 10250, 10215, 10280, 10245)),
)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def _opening(instruments, accounts):
    n = len(instruments)
    return dict(label=LABEL, business_date=DATE, step_ns=1_000_000_000,
                instruments=[item["id"] for item in instruments],
                accounts=[dict(account=name, cash_minor=cash, shares=[shares] * n, entitled=[True] * n)
                          for name, cash, shares in accounts],
                member_enabled=True, session_enabled=True, risk_available=True)


def _order(account, key, instrument, side, price, qty):
    return dict(account=account, key=key, instrument_id=instrument, action=side,
                price_ticks=price, qty_units=qty, target_order=0, automated=False)


def _prints(instrument, anchors):
    """Four pairs per minute. Time labels belong to the fixture clock."""
    rng = Random(instrument)
    start = anchors[0]
    for i in range(MINUTES):
        segment, offset = divmod(i, 10)
        remaining = 10 - offset
        gap = (anchors[segment + 1] - start) // TICK
        jitter = rng.randrange(-4, 5) if remaining > 1 else 0
        move = (gap + remaining // 2) // remaining + jitter
        end = start + move * TICK
        high = max(start, end) + rng.randrange(4) * TICK
        low = min(start, end) - rng.randrange(4) * TICK
        path = (start, low, high, end) if move >= 0 else (start, high, low, end)
        lots = 35 + 7 * abs(move) + (50 if i < 10 or i >= 160 else 0)
        if not rng.randrange(12):
            lots *= 3
        last = start
        for second, price in zip((1, 17, 36, 56), path):
            side = "BUY" if price > last or price == last and rng.randrange(2) else "SELL"
            qty = LOT * rng.randrange(lots, 3 * lots)
            key = f"{instrument}-{START+i}-{second}"
            maker = "SELL" if side == "BUY" else "BUY"
            yield (_order("HISTORY-A", key, instrument, maker, price, qty),
                   _order("HISTORY-B", key, instrument, side, price, qty))
            last = price
        start = end


def _levels(item, side):
    rng = Random(item["id"] * 2 + (side == "BUY"))
    direction = 1 if side == "SELL" else -1
    return [[item["last"] + direction * TICK * level,
             LOT * rng.randrange(30 + level * 5, 180 + level * 45)] for level in range(1, 9)]


def _quotes(instruments):
    requests = []
    for item in instruments:
        for side, field in (("SELL", "asks"), ("BUY", "bids")):
            for level, (price, qty) in enumerate(item[field], 1):
                key = f"quote-{item['id']}-{side}-{level}"
                requests.append(_order("MAKER", key, item["id"], side, price, qty))
    return dict(requests=requests, kill=False, close=False)


def practice(market):
    """Seed a fresh session at the verified depth without historical accounts."""
    if market.get("label") != LABEL:
        raise ValueError("synthetic reference required")
    instruments = market["instruments"]
    opening = _opening(instruments, [("MAKER", 100_000_000_000, 1_000_000), ("TRADER", 2_500_000, 100)])
    return opening, _quotes(instruments)


def _risk():
    # An execution's price_ticks can be displayed as BDT minor units only
    # for this particular market convention.
    risk = json.loads((ROOT / "tests/fixtures/sim/risk.json").read_bytes())
    if (risk["label"], risk["currency"], risk["tick_value_minor"], risk["tick"], risk["lot"]) != (
            LABEL, "BDT", 1, TICK, LOT):
        raise ValueError("incompatible dashboard price or quantity units")
    if risk["effective_from"] > DATE:
        raise ValueError("risk rules are not effective for this session")
    return risk


def _opening_hash(opening, risk=None):
    risk = risk or _risk()
    rules = [dict(risk, instrument_id=i) for i in opening["instruments"]]
    return sha256(_canonical(dict(config=opening, rules=rules))).hexdigest()


def _verify(ack, previous, number, wave, opening_hash):
    record = ack["record"]
    if (record["previous"] != previous or record["sequence"] != number or record["label"] != LABEL
            or record["opening_sha256"] != opening_hash or record["schema"] != "onemarket.sim.portfolio.v1"
            or record["wave"] != wave or record["killed"]
            or sha256(_canonical(record)).hexdigest() != ack["head"]
            or len(record["decisions"]) != len(wave["requests"])
            or any(d["status"] != "ROUTED" or d["retry"] for d in record["decisions"])):
        raise ValueError("invalid market receipt or denied synthetic order")
    return record


def _read_fills(record, items):
    requests, decisions, trades = record["wave"]["requests"], record["decisions"], record["trades"]
    if record["live_orders"] or len(trades) * 2 != len(requests):
        raise ValueError("incomplete historical matches")
    for i, trade in enumerate(trades):
        maker, taker = requests[2*i:2*i+2]
        resting, incoming = decisions[2*i:2*i+2]
        orders = {maker["action"]: resting["order_id"], taker["action"]: incoming["order_id"]}
        symbol = taker["instrument_id"]
        if trade != dict(id=f"C-{symbol}-{incoming['order_id']}-1", instrument_id=symbol,
                         buy_order_id=orders["BUY"], sell_order_id=orders["SELL"],
                         price_ticks=taker["price_ticks"], qty_units=taker["qty_units"]):
            raise ValueError("historical execution does not match paired orders")
        _, minute, second = taker["key"].split("-")
        items[symbol]["tape"].append(dict(minute=int(minute), second=int(second),
                                          price=trade["price_ticks"], qty=trade["qty_units"],
                                          side=taker["action"], id=trade["id"]))


def _aggregate(item):
    tape, bars = item["tape"], []
    for i in range(MINUTES):
        fills = tape[4*i:4*i+4]
        if len(fills) != 4 or any(f["minute"] != START + i for f in fills):
            raise ValueError("incomplete historical minute")
        prices = [f["price"] for f in fills]
        bars.append([START + i, prices[0], max(prices), min(prices), prices[-1], sum(f["qty"] for f in fills)])
    item.update(bars=bars, open=bars[0][1], high=max(b[2] for b in bars), low=min(b[3] for b in bars),
                last=bars[-1][4], volume=sum(b[5] for b in bars))
    item.update(asks=_levels(item, "SELL"), bids=_levels(item, "BUY"))
    # A thin inside market lets the default account experience a partial
    # fill, a sweep across levels and a cancellation with cash on hold.
    if item["symbol"] == "NEXA":
        item["asks"][0][1], item["asks"][1][1] = 80, 60


def _verify_depth(record):
    residual = sha256(b"onemarket.open.v1")
    requests = record["wave"]["requests"]
    for q, d in zip(requests, record["decisions"]):
        residual.update(struct.pack("<5Q", q["instrument_id"], d["order_id"], q["action"] == "BUY",
                                    q["price_ticks"], q["qty_units"]))
    if record["live_orders"] != len(requests) or record["trades"] or record["open_sha256"] != residual.hexdigest():
        raise ValueError("verified book differs from displayed depth")


def build_market():
    """Rebuild and replay a private portfolio before returning any chart data."""
    if os.environ.get("ONEMARKET_ENV") not in ("DEV", "SIM"):
        raise ValueError("DEV or SIM required")
    items = {i: dict(id=i, symbol=symbol, name=name, previous=previous, tape=[])
             for i, (symbol, name, previous, _) in enumerate(ISSUERS, 123456)}
    instruments = list(items.values())
    history = [(name, 1_000_000_000_000, 10_000_000) for name in ("HISTORY-A", "HISTORY-B")]
    opening = _opening(instruments, history + [("MAKER", 100_000_000_000, 1_000_000)])
    risk = _risk()
    opening_hash = _opening_hash(opening, risk)
    streams = [_prints(i, data[3]) for i, data in zip(items, ISSUERS)]
    orders = [q for instant in zip(*streams) for pair in instant for q in pair]
    waves = [dict(requests=orders[i:i+480], kill=False, close=False) for i in range(0, len(orders), 480)]
    with tempfile.TemporaryDirectory(prefix="onemarket-tape-") as folder:
        work = Path(folder)
        config = work / "opening.json"
        config.write_bytes(_canonical(opening))
        command = [CLI, config, work / "archive"]

        def submit(head, inputs):
            files = []
            for index, wave in enumerate(inputs):
                path = work / f"wave-{index}.json"
                path.write_bytes(_canonical(wave))
                files.append(path)
            output = subprocess.check_output([*command, head, *files], cwd=ROOT, timeout=60).splitlines()
            if len(output) != max(1, len(inputs)):
                raise ValueError("missing market receipts")
            return [json.loads(line) for line in output]

        head = "GENESIS"
        for number, (wave, ack) in enumerate(zip(waves, submit(head, waves)), 1):
            _read_fills(_verify(ack, head, number, wave, opening_hash), items)
            head = ack["head"]
        for item in instruments:
            _aggregate(item)
        quotes = _quotes(instruments)
        final, = submit(head, [quotes])
        _verify_depth(_verify(final, head, len(waves) + 1, quotes, opening_hash))
        if submit(final["head"], []) != [final]:
            raise ValueError("market replay mismatch")
    for item in instruments:
        item["head"] = final["head"]
    limits = {k: risk[k] for k in ("tick", "lot", "min_price_ticks", "max_price_ticks", "max_qty_units")}
    return dict(label=LABEL, date=DATE, source="sessionctl", head=final["head"],
                instruments=instruments, limits=limits)
