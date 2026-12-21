"""Read-only, finite SYNTHETIC_REFERENCE projection of a verified SIM market."""
from copy import deepcopy
from hashlib import sha256
import os
import re

if __package__:
    from . import market as fixture
else:
    import market as fixture


SCHEMA = "onemarket.sim.markets.v1"
SOURCE_SHA256 = "5e2e1137739318ad597b659116ce801b6a8b97c5d8b2e8c3eb7fa43c406104a5"
SECONDS = (1, 17, 36, 56)
FRAMES = fixture.MINUTES * len(SECONDS)


def _require(condition, reason):
    if not condition:
        raise ValueError(reason)


def _sim():
    _require(os.environ.get("ONEMARKET_ENV") == "SIM", "market replay requires SIM")


def _fields(value, names):
    _require(type(value) is dict and value.keys() == names, "unexpected market fields")


def _rows(value, length):
    _require(type(value) is list and len(value) == length, "unexpected market row count")


def _match_numbers(actual, expected):
    _rows(actual, len(expected))
    _require(all(type(n) is int for n in actual) and actual == expected, "market figures disagree")


def _quote(price, quantity, limits):
    _require(type(price) is int and limits["min_price_ticks"] <= price <= limits["max_price_ticks"]
             and price % limits["tick"] == 0, "invalid SIM price")
    _require(type(quantity) is int and 0 < quantity <= limits["max_qty_units"]
             and quantity % limits["lot"] == 0, "invalid SIM quantity")


def _book(item, limits):
    book = {}
    for side, step in (("bids", -limits["tick"]), ("asks", limits["tick"])):
        _rows(item[side], 8)
        book[side] = []
        for level, row in enumerate(item[side], 1):
            _rows(row, 2)
            price, qty = row
            _quote(price, qty, limits)
            _require(price == item["last"] + step * level, "unordered or crossed SIM depth")
            book[side].append([price, qty])
    return book


def _series(item, frames, limits):
    _rows(item["tape"], FRAMES)
    _rows(item["bars"], fixture.MINUTES)
    bars = []
    for i, bar in enumerate(item["bars"]):
        minute = fixture.START + i
        prices, volume = [], 0
        for j, second in enumerate(SECONDS):
            index = i * len(SECONDS) + j
            trade = item["tape"][index]
            _fields(trade, {"id", "minute", "second", "price", "qty", "side"})
            # Paired orders give every (instrument, index) a unique, lane-local taker ID.
            _require(trade["id"] == f"C-{item['id']}-{2*(index+1)}-1", "unexpected SIM execution ID")
            _match_numbers([trade["minute"], trade["second"]], [minute, second])
            price, qty, side = trade["price"], trade["qty"], trade["side"]
            _quote(price, qty, limits)
            _require(side in ("BUY", "SELL"), "invalid SIM aggressor")
            frames[index].append([price, qty, side])
            prices.append(price)
            volume += qty
        expected = [minute, prices[0], max(prices), min(prices), prices[-1], volume]
        _match_numbers(bar, expected)
        bars.append(expected)
    _match_numbers([item[k] for k in ("open", "high", "low", "last", "volume")],
                   [bars[0][1], max(b[2] for b in bars), min(b[3] for b in bars),
                    bars[-1][4], sum(b[5] for b in bars)])


def project(market):
    """Validate the complete build_market() result before returning any frames."""
    _sim()
    _fields(market, {"label", "source", "date", "head", "limits", "instruments"})
    head = market["head"]
    _require(market["label"] == fixture.LABEL and market["source"] == "sessionctl"
             and market["date"] == fixture.DATE and type(head) is str and re.fullmatch("[0-9a-f]{64}", head),
             "invalid SIM market source")
    limits = market["limits"]
    keys = ("tick", "lot", "min_price_ticks", "max_price_ticks", "max_qty_units")
    _fields(limits, set(keys))
    risk = fixture._risk()
    _match_numbers([limits[k] for k in keys], [risk[k] for k in keys])
    _rows(market["instruments"], len(fixture.ISSUERS))
    symbols, depth = [], []
    frames = [[minute * 60 + second] for minute in range(fixture.START, fixture.START + fixture.MINUTES)
              for second in SECONDS]
    for i, item in enumerate(market["instruments"]):
        _fields(item, {"id", "symbol", "name", "previous", "head", "tape", "bars", "open",
                       "high", "low", "last", "volume", "bids", "asks"})
        symbol, name, previous, _ = fixture.ISSUERS[i]
        _match_numbers([item["id"], item["previous"]], [123456 + i, previous])
        _require(item["symbol"] == symbol and item["name"] == name and item["head"] == head,
                 "inconsistent SIM instrument or portfolio head")
        _series(item, frames, limits)
        depth.append(_book(item, limits))
        symbols.append(dict(symbol=symbol, name=name, previous=previous))
    # The portfolio head hashes the last controller receipt, not this derived market.
    _require(sha256(fixture._canonical(market)).hexdigest() == SOURCE_SHA256, "SIM market digest mismatch")
    return dict(schema=SCHEMA, label=fixture.LABEL, date=fixture.DATE, head=head,
                symbols=symbols, frames=frames, depth=depth)


def _read(tape, n):
    _sim()
    _require(type(n) is int and 1 <= n <= FRAMES, "invalid market sequence")
    _fields(tape, {"schema", "label", "date", "head", "symbols", "frames", "depth"})
    _require(tape["schema"] == SCHEMA and tape["label"] == fixture.LABEL
             and tape["date"] == fixture.DATE, "invalid SIM tape")
    _rows(tape["frames"], FRAMES)
    return tape["depth"] if n == FRAMES else None


def snapshot(tape, n):
    """Read the inclusive prefix of a private project() result."""
    depth = _read(tape, n)
    return deepcopy(dict(tape, kind="snapshot", sequence=n, frames=tape["frames"][:n], depth=depth))


def tick(tape, n):
    """Read one synchronized update. Only the last update has a verified book."""
    depth = _read(tape, n)
    return deepcopy(dict(kind="tick", head=tape["head"], sequence=n, frame=tape["frames"][n-1], depth=depth))
