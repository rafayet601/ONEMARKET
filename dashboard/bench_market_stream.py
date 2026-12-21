"""Emit JSON for bounded, unpaced SIM projection and prefix recovery on stdout."""
from hashlib import sha256
import json
import os
import platform
from time import monotonic_ns

if __package__:
    from . import market, market_stream as stream
else:
    import market
    import market_stream as stream

RESUME = (1, 239, 240, 241, 360, 600, 719, 720)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def run(bursts=64):
    if os.environ.get("ONEMARKET_ENV") != "SIM" or type(bursts) is not int or not 1 <= bursts <= 128:
        raise ValueError("SIM and 1..128 bursts required")
    source = market.build_market()
    start = monotonic_ns()
    tape = stream.project(source)
    projection_ns = monotonic_ns() - start

    # Derive the expected messages directly from the controller's verified trades.
    items, head = source["instruments"], source["head"]
    frames = [[fills[0]["minute"]*60 + fills[0]["second"],
               *[[t["price"], t["qty"], t["side"]] for t in fills]]
              for fills in zip(*(item["tape"] for item in items))]
    depth = [dict(bids=s["bids"], asks=s["asks"]) for s in items]
    symbols = [dict(symbol=s["symbol"], name=s["name"], previous=s["previous"]) for s in items]
    final = dict(kind="snapshot", schema="onemarket.sim.markets.v1", label="SYNTHETIC_REFERENCE",
                 date=source["date"], head=head, symbols=symbols, sequence=720, frames=frames, depth=depth)
    target = digest(final)
    expected = digest([dict(kind="tick", head=head, sequence=i, frame=frame, depth=depth if i == 720 else None)
                       for i, frame in enumerate(frames, 1)])
    timings = []
    for i in range(bursts):
        n = RESUME[i % len(RESUME)]
        start = monotonic_ns()
        batch = [stream.tick(tape, j) for j in range(1, 721)]
        ticks_ns = monotonic_ns() - start
        if digest(batch) != expected:
            raise ValueError("burst differs from verified trades")
        start = monotonic_ns()
        prefix = stream.snapshot(tape, n)
        snapshot_ns = monotonic_ns() - start
        if digest(prefix) != digest(dict(final, sequence=n, frames=frames[:n], depth=depth if n == 720 else None)):
            raise ValueError("incorrect prefix")
        for update in batch[n:]:
            prefix["frames"].append(update["frame"])
            prefix.update(sequence=update["sequence"], depth=update["depth"])
        if digest(prefix) != target:
            raise ValueError("resumed snapshot diverged")
        timings.append(dict(resume_at=n, snapshot_ns=snapshot_ns, ticks_ns=ticks_ns))
        del batch, prefix

    elapsed = sum(row["ticks_ns"] for row in timings)
    return dict(schema="onemarket.sim.market-load.v1", environment="SIM", label=source["label"], informational=True,
                host=[platform.system(), platform.machine(), platform.python_version()], head=head,
                ticks_sha256=expected, final_snapshot_sha256=target, frames_per_burst=720,
                offered=bursts*720, completed=bursts*720, projection_ns=projection_ns, samples=timings,
                elapsed_ticks_ns=elapsed, ticks_per_s=bursts*720*1_000_000_000//elapsed,
                method="Serial unpaced 720-tick lists, five prints per tick. Separate projection and snapshot clocks. "
                       "Each snapshot plus the burst suffix matched the full result. Timings exclude SIM generation, "
                       "JSON output checks, suffix assembly, sockets, pacing and rendering.")


if __name__ == "__main__":
    print(json.dumps(run(), sort_keys=True, indent=2))
