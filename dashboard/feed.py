"""Build an operator exercise from independently checked M6 historical states."""
from pathlib import Path

from tools.replayctl import replayctl as ctl, subscribers

PRINCIPAL = "sim-mvp-audit"


def build(journey, verified):
    # Only the tiny pinned M6 archive gets a separate view at every sequence.
    # General archive replay streams an individual requested interval.
    path = Path(journey) / "first/history"
    exchange = verified["exchange"]
    pin = exchange["manifest_hash"]
    meta = ctl.read_manifest(path, pin, PRINCIPAL)
    ticks = verified["trading"]["ticks"]
    ctl.require(len(ticks) == meta["ticks"] == 21 and meta["state_hash"] == exchange["feed_hash"]
                and meta["journal_hash"] == verified["journal_hash"] and verified["label"] == ctl.LABEL
                and meta["instrument_id"] == verified["instrument_id"], "reference feed scope mismatch")
    frames, gaps = [], []
    depth = {"BID": {}, "ASK": {}}
    trades = volume = 0
    for seq, event in enumerate(ticks, 1):
        label, side = event["kind"], event["side"]
        price, qty = event["price_ticks"], event["qty_units"]
        ctl.require(event["seq"] == seq and (label == "CLOSE") == (seq == len(ticks)), "unexpected tick")
        if label == "TRADE":
            trades += 1
            volume += qty
        if label != "CLOSE":
            levels = depth[side]
            levels[price] = levels.get(price, 0) + (qty if label == "ADD" else -qty)
            ctl.require(levels[price] >= 0, "negative aggregate depth")
            if not levels[price]:
                del levels[price]
        checked = ctl.replay(path, pin, PRINCIPAL, at=seq)
        book = checked["book"]
        ctl.require(checked["live_valid"] is False and book["closed"] is (seq == len(ticks))
                    and book["trades"] == trades and book["executed_units"] == volume
                    and book["last_local_seq"] == seq and book["next_source_seq"] == seq+1
                    and checked["state_hash"] == ctl.digest(ctl.canonical(book)), "invalid historical frame")
        frame = dict(trades=trades, volume=volume, hash=checked["state_hash"])
        for side, name in (("BID", "bids"), ("ASK", "asks")):
            projected = [[px, depth[side][px]] for px in sorted(depth[side], reverse=side == "BID")]
            ctl.require(projected == [[r["price_ticks"], r["qty_units"]] for r in book[name]],
                        "depth does not reconcile with reference ticks")
            frame[name] = projected
        if seq == meta["snapshot_seq"]:
            ctl.require(frame["hash"] == meta["snapshot_hash"], "checkpoint differs from full replay")
        frames.append(frame)
        if seq < len(ticks):
            exercise = subscribers.exercise(path, pin, PRINCIPAL, capacity=seq)
            ctl.require(exercise["live_valid"] is False and exercise["failed_at_eof"] is True
                        and exercise["missing"] == seq+1 and exercise["refused"] == len(ticks)-seq
                        and exercise["primary_hash"] == exercise["recovered_hash"] == exchange["feed_hash"],
                        "unverified subscriber recovery")
            # Wall times and private delivery details never enter the dashboard.
            gaps.append({key: exercise[key] for key in ("missing", "detected_at", "refused", "detected", "late")})
    return dict(frames=frames, gaps=gaps, checkpoint=meta["snapshot_seq"], live_valid=False)
