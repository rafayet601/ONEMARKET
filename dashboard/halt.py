"""Atomic SIM halt for a single local practice portfolio."""
from collections import Counter
from hashlib import sha256
import struct


def _practice():
    # Practice imports this module when it accepts the desk's HALT action.
    if __package__:
        from . import practice
    else:
        import practice
    return practice


def _current(me, history, head):
    api = _practice()
    api._require_sim()
    if (not history or history[0]["wave"] != me.seed or history[-1]["killed"]
            or history[-1]["wave"]["close"] or sha256(api._encode(history[-1])).hexdigest() != head):
        raise api.PracticeError(409, "Halt requires the current active practice receipt.")
    # The controller reserves wave 1024 for a true close with no live orders.
    if len(history) > 1022:
        raise api.PracticeError(409, "No nonclosing wave remains for a halt.")
    return api._snapshot(me.instruments, history, head)


def _wave(state):
    targets = sorted((o["instrument_id"], o["order_id"]) for o in state["orders"] if o["remaining"])
    if len(targets) > 512:
        raise _practice().PracticeError(409, "Halt cannot exceed 512 working orders.")
    # Slashes are excluded from user keys. The same receipt always generates
    # identical cancellation keys, including when the first reply is lost.
    requests = [dict(account="TRADER", key=f"halt/{state['head']}/{i}", instrument_id=symbol,
                     action="CANCEL", price_ticks=0, qty_units=0, target_order=number, automated=False)
                for i, (symbol, number) in enumerate(targets)]
    return dict(requests=requests, kill=True, close=False)


def build(me, history, head):
    """Latch the portfolio kill and cancel only the trader's live residuals."""
    return _wave(_current(me, history, head))


def before(me, history, head):
    """Attach private verification evidence to a fresh pre-halt snapshot."""
    state = _current(me, history, head)
    maker, = [a for a in history[-1]["accounts"] if a["account"] == "MAKER"]
    # Practice seeds all maker orders once. Reconstruct the residual maker
    # book from their identities and the fills already committed. A trader
    # order can share a price with a maker, so compare order IDs as well.
    quotes, rules = {}, {}
    for q, d in zip(me.seed["requests"], history[0]["decisions"]):
        symbol = q["instrument_id"]
        rules[symbol] = d["rule_set_id"]
        quotes[symbol, d["order_id"]] = [q["action"], q["price_ticks"], q["qty_units"]]
    for record in history:
        for fill in record["trades"]:
            for side in ("buy_order_id", "sell_order_id"):
                key = fill["instrument_id"], fill[side]
                if key in quotes:
                    quotes[key][2] -= fill["qty_units"]

    digest = sha256(b"onemarket.open.v1")
    levels = {i: {"bids": Counter(), "asks": Counter()} for i in me.instruments}
    live = 0
    for (symbol, order), (side, price, qty) in sorted(quotes.items()):
        if qty < 0:
            raise ValueError("invalid maker remainder")
        if qty:
            digest.update(struct.pack("<5Q", symbol, order, side == "BUY", price, qty))
            levels[symbol]["bids" if side == "BUY" else "asks"][price] += qty
            live += 1
    depth = [{side: [[p, qty] for p, qty in sorted(prices.items(), reverse=side == "bids")]
              for side, prices in book.items()} for book in levels.values()]
    state.update(_maker=maker, _rules=rules, _depth=depth, _live=live, _open=digest.hexdigest(),
                 _sequence=history[-1]["sequence"])
    return state


def verify(before_snapshot, record, after_snapshot):
    """Reject any extra disposition, fill, collateral change or lost quote."""
    api = _practice()
    prior = before_snapshot
    wave = _wave(prior)
    decisions = [dict(status="CANCELED", order_id=q["target_order"], retry=False,
                      rule_set_id=prior["_rules"][q["instrument_id"]]) for q in wave["requests"]]
    account = dict(prior["account"], held_minor=0, reserved=[0] * len(prior["_depth"]))
    sequence = prior["_sequence"] + 1
    expected = dict(killed=True, previous=prior["head"], sequence=sequence, trades=[], wave=wave, decisions=decisions,
                    accounts=[prior["_maker"], dict(account="TRADER", **account)],
                    live_orders=prior["_live"], open_sha256=prior["_open"])
    if api._encode({k: record.get(k) for k in expected}) != api._encode(expected):
        raise ValueError("halt receipt, exposure or maker state mismatch")
    orders = [dict(o, status="CANCELED", remaining=0) if o["remaining"] else o for o in prior["orders"]]
    canceled = [dict(kind="CANCEL", instrument_id=q["instrument_id"], order_id=q["target_order"],
                     sequence=sequence) for q in wave["requests"]]
    result = dict(head=sha256(api._encode(record)).hexdigest(), halted=True, account=account,
                  decision=dict(status="HALTED", count=len(decisions), retry=False), orders=orders,
                  trades=prior["trades"], rejections=prior["rejections"], depth=prior["_depth"],
                  order_events=prior["order_events"] + canceled)
    if api._encode(after_snapshot) != api._encode(result):
        raise ValueError("halt snapshot mismatch")
