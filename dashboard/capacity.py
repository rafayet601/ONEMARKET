"""Fill all 512 working slots at the retained SIM desk, replace and halt.

Reproduce with ONEMARKET_ENV=SIM python3 -B -m dashboard.capacity after make build.
This is a finite correctness exercise. No load rate or latency claim is implied.
"""
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from time import monotonic_ns

from . import market, practice


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def refuse(desk, request):
    prior = desk.current()
    try:
        desk.submit_http(request)
    except practice.PracticeError as exc:
        require(exc.status == 409 and prior == desk.current(), "unexpected refusal or changed session")
        return
    raise ValueError("desk accepted a request beyond the practice limit")


def run(quotes, root):
    ids = [s["id"] for s in quotes["instruments"]]
    require(len(ids) == 5, "wrong practice market")
    limits = quotes["limits"]
    lot, tick = limits["lot"], limits["tick"]
    # Deliberately low passive limits let one fixed practice account fund
    # the full capacity without changing its capital or the risk rules.
    price = limits["min_price_ticks"] + 70*tick
    require(all(s["bids"][0][0] > price+tick for s in quotes["instruments"]), "market drift")
    heads, targets, elapsed = [], [], {}

    def submit(request, want):
        after = desk.submit_http(request)
        require(after["decision"]["status"] == want and not after["decision"]["retry"]
                and not after["trades"], "unexpected decision or trade")
        heads.append(after["head"])
        return after

    def reprice(n, size):
        symbol, order = targets[n]
        return dict(head=state["head"], key=f"reprice-{size}-{n}", instrument_id=symbol, side="BUY",
                    action="AMEND", price_ticks=price+tick, qty_units=size, target_order=order)

    with practice.Store(root) as store, practice.Practice(quotes, streaming=True, store=store) as desk:
        initial = state = desk.start()
        heads.append(initial["head"])
        started = monotonic_ns()
        for n in range(512):
            request = dict(head=state["head"], key=f"post-{n}", action="BUY", instrument_id=ids[n % 5],
                           price_ticks=price, qty_units=lot, target_order=0)
            state = submit(request, "ROUTED")
            targets.append((request["instrument_id"], state["decision"]["order_id"]))
            require(state["account"]["held_minor"] == (n+1)*price*lot, "wrong opening hold")
        elapsed["post_512"] = monotonic_ns()-started
        require(len(set(targets)) == 512 and len(state["orders"]) == 512, "duplicate working order")
        refuse(desk, dict(request, key="overflow", head=state["head"]))
        last = state
        state = submit(reprice(0, limits["max_qty_units"]), "INSUFFICIENT_CASH")
        require(all(last[k] == state[k] for k in ("account", "depth", "orders")), "denial changed desk")
        full = state["head"]
        started = monotonic_ns()
        for n in range(508):
            request = reprice(n, lot)
            state = submit(request, "REPLACED")
            if not n:
                first = request, state["head"]
            require(state["account"]["held_minor"] == lot*(512*price+(n+1)*tick)
                    and sum(o["remaining"] > 0 for o in state["orders"]) == 512, "amendment exposure drift")
        elapsed["replace_508"] = monotonic_ns()-started
        require(len(heads) == 1022, "wrong pre-halt sequence")
        refuse(desk, reprice(508, lot))
        peak = state["account"]["held_minor"]

    started = monotonic_ns()
    with practice.Store(root) as store, practice.Practice(quotes, streaming=True, store=store) as desk:
        require(desk.start() == state, "reopen drift before halt")
        elapsed["restart_working"] = monotonic_ns()-started
        prior = desk.submit_http(first[0])
        require(prior.pop("prior_receipt")["head"] == first[1] and prior == state, "late reply changed state")
        started = monotonic_ns()
        stopped = submit(dict(head=state["head"], action="HALT"), "HALTED")
        elapsed["halt_512"] = monotonic_ns()-started
        require(stopped["halted"] and stopped["decision"]["count"] == 512 and
                stopped["account"] == initial["account"] and stopped["depth"] == initial["depth"]
                and all(not o["remaining"] for o in stopped["orders"]), "incomplete release on halt")

    started = monotonic_ns()
    with practice.Store(root) as store, practice.Practice(quotes, streaming=True, store=store) as desk:
        require(desk.start() == stopped and desk._worker is None, "halted reopen mismatch")
        elapsed["restart_halted"] = monotonic_ns()-started
    require(len(set(heads)) == 1023, "wrong final receipt count")
    return dict(posted=512, changed=508, denied=1, refused=2, canceled=512, receipts=len(heads),
                working_hold_minor=peak, released_minor=peak, full_head=full, working_head=state["head"],
                halted_head=stopped["head"], chain_sha256=sha256(practice._encode(heads)).hexdigest()), elapsed


def main():
    practice._require_sim()
    quotes = market.build_market()
    folder = Path(tempfile.mkdtemp(prefix="desk-capacity.", dir=practice.ROOT / "build"))
    print(f"SIM capacity evidence in {folder}", flush=True)
    workers = [practice.CONTROLLER, practice.ROOT / "build/release/cpp/risk_gateway/risk-gateway",
               practice.ROOT / "build/release/cpp/exchange_sim/continuous-book"]
    def hashes():
        return {w.name: sha256(w.read_bytes()).hexdigest() for w in workers}
    pins = hashes()
    report = dict(label=practice.LABEL, schema="onemarket.sim.desk-capacity.v1", informational=True,
                  binaries=pins, market=quotes["head"], runs_ns=[])
    for name in ("first", "repeat"):
        result, elapsed = run(quotes, folder.joinpath(name))
        require(pins == hashes() and report.setdefault("result", result) == result, "run diverged")
        report["runs_ns"].append(elapsed)
        print(name, result["chain_sha256"], elapsed, flush=True)
    (folder / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2)+"\n")


if __name__ == "__main__":
    main()
