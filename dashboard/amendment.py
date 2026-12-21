"""Independent checks for a single SIM order change and the offline choices."""
from copy import deepcopy


def working(before, ticket):
    return next((o for o in before["orders"] if o["instrument_id"] == ticket["instrument_id"]
                 and o["order_id"] == ticket["target_order"] and o["side"] == ticket["side"]
                 and o["remaining"] > 0), None)


def verify(instruments, before, ticket, record, after):
    """Rebuild the expected exposure and fills from the previously displayed depth."""
    def require(ok):
        if not ok:
            raise ValueError("unverified amendment receipt")

    old = working(before, ticket)
    d, = record["decisions"]
    require(old and before["head"] == record["previous"] == ticket["head"]
            and not record["killed"] and after["head"] != before["head"])
    symbol, price, qty = ticket["instrument_id"], ticket["price_ticks"], ticket["qty_units"]
    buy = old["side"] == "BUY"
    i = instruments.index(symbol)
    if d["status"] != "REPLACED":
        require(d["status"] in {"INVALID_ORDER", "DENIED", "CONFLICT", "INSUFFICIENT_CASH",
                "INSUFFICIENT_SHARES", "SELF_TRADE", "RATE_LIMIT", "RISK_UNAVAILABLE"}
                and not record["trades"] and not d["retry"] and d["order_id"] == 0)
        require(all(before[k] == after[k] for k in ("depth", "account", "orders", "trades")))
        require(after["rejections"] == [dict(instrument_id=symbol, side=old["side"],
                price_ticks=price, qty_units=qty, status=d["status"])] + before["rejections"])
        return

    new = d["order_id"]
    require(not d["retry"] and new > old["order_id"] and before["rejections"] == after["rejections"])
    account = deepcopy(before["account"])
    depth = deepcopy(before["depth"])
    if buy:
        account["held_minor"] -= old["price_ticks"] * old["remaining"]
        require(0 <= account["held_minor"] <= account["cash_minor"] - price * qty)
    else:
        account["reserved"][i] -= old["remaining"]
        require(0 <= account["reserved"][i] <= account["shares"][i] - qty)
    require(not any(o["remaining"] and o["instrument_id"] == symbol and o["side"] != old["side"]
                    and (o["price_ticks"] <= price if buy else o["price_ticks"] >= price)
                    for o in before["orders"]))

    own, opposite = ("bids", "asks") if buy else ("asks", "bids")
    levels = dict(depth[i][own])
    levels[old["price_ticks"]] -= old["remaining"]
    require(levels[old["price_ticks"]] >= 0)
    other = depth[i][opposite]
    left = qty
    trades = []
    # The practice book seeds one maker per price. No other trader can
    # add a maker. The self-trade check covers the whole new limit.
    while left and other:
        px, available = other[0]
        if (buy and px > price) or (not buy and px < price):
            break
        size = min(left, available)
        left -= size
        if size == available:
            other.pop(0)
        else:
            other[0][1] -= size
        seq = len(trades) + 1
        name = f"C-{symbol}-{new}-{seq}"
        trades.append(dict(id=name, instrument_id=symbol, price_ticks=px, qty_units=size, side=old["side"]))
        account["cash_minor"] += (-1 if buy else 1) * px * size
        account["shares"][i] += size if buy else -size
    require(len(record["trades"]) == len(trades) and after["trades"] == trades[::-1] + before["trades"])
    if buy:
        account["held_minor"] += price * left
    else:
        account["reserved"][i] += left
    levels[price] = levels.get(price, 0) + left
    depth[i][own] = [[p, n] for p, n in sorted(levels.items(), reverse=buy) if n]
    replaced = dict(old, remaining=0, status="REPLACED", replaced_by=new)
    fresh = dict(instrument_id=symbol, order_id=new, key=ticket["key"], side=old["side"],
                 qty_units=qty, filled_units=qty-left, remaining=left, price_ticks=price,
                 status="OPEN" if left == qty else "PARTIAL" if left else "FILLED", replaces=old["order_id"])
    require(after["orders"] == [fresh] + [replaced if o is old else o for o in before["orders"]])
    require(account == after["account"] and depth == after["depth"])


def presets(symbols, limits, before):
    """Offer two finite alternatives to each initial working order."""
    old, = before["orders"]
    i = symbols.index(old["instrument_id"])
    buy = old["side"] == "BUY"
    remaining, px = old["remaining"], old["price_ticks"]
    lot, tick = limits["lot"], limits["tick"]
    # One choice lowers exposure or moves a single lot away from the touch.
    # The other trades as much of the current remainder as the best level allows.
    passive = (px, remaining-lot) if remaining > lot else (px-tick if buy else px+tick, lot)
    best, available = before["depth"][i]["asks" if buy else "bids"][0]
    size = min(remaining, available)
    if buy:
        size = min(size, before["account"]["cash_minor"] // best // lot * lot)
    for label, (price, qty) in (("rest", passive), ("cross", (best, size))):
        yield dict(head=before["head"], action="AMEND", key=f'{label}-{old["key"]}', side=old["side"],
                   instrument_id=old["instrument_id"], price_ticks=price, qty_units=qty,
                   target_order=old["order_id"])
