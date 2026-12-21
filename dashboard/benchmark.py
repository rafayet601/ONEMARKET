"""Local dashboard ticket benchmark. Run as python3 -m dashboard.benchmark."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import select
import subprocess
import tempfile
from time import monotonic_ns

if __package__:
    from . import market, practice
    from .storage import Store
else:
    import market
    import practice
    from storage import Store
    import sys
    sys.path.insert(0, str(market.ROOT))

from tools.scripts.assess_scale import NS, digest, host, quantiles, require

BINARIES = ("build/tools/sessionctl", "build/release/cpp/risk_gateway/risk-gateway",
            "build/release/cpp/exchange_sim/continuous-book")
# One new ticket per deadline. The final cancel follows the retry and is
# measured separately to exercise the resumed writer.
TICKETS = (
    ("partial", "BUY", 12850, 150, 0),
    ("release", "CANCEL", 0, 0, 17),
    ("sale", "SELL", 12835, 50, 0),
    ("reject", "BUY", 12855, 200, 0),
    ("passive", "SELL", 12840, 10, 0),
    ("resume", "CANCEL", 0, 0, 20),
)


def _ticket(row):
    key, action, price, qty, target = row
    return dict(key=key, instrument_id=123456, action=action,
                price_ticks=price, qty_units=qty, target_order=target)


def _verify(states):
    start, partial, release, sale, rejection, passive, resumed = states
    require(start["depth"][0]["asks"][:2] == [[12845, 80], [12850, 60]]
            and start["depth"][0]["bids"][0][0] == 12835, "unexpected NEXA seed")
    expected = (("ROUTED", 17), ("CANCELED", 17), ("ROUTED", 19), ("INSUFFICIENT_CASH", 0),
                ("ROUTED", 20), ("CANCELED", 20))
    require([s["decision"] for s in states[1:]] == [dict(status=status, order_id=i, retry=False)
                                                    for status, i in expected], "unexpected decision")
    require(partial["orders"][0]["status"] == "PARTIAL" and partial["orders"][0]["remaining"] == 10
            and release["orders"][0]["status"] == "CANCELED" and release["trades"] == partial["trades"]
            and resumed["orders"][0]["status"] == "CANCELED", "incorrect partial or cancel")
    require([(f["side"], f["price_ticks"], f["qty_units"]) for f in sale["trades"]] ==
            [("SELL", 12835, 50), ("BUY", 12850, 60), ("BUY", 12845, 80)]
            and rejection["depth"] == resumed["depth"] == sale["depth"]
            and rejection["trades"] == passive["trades"] == resumed["trades"] == sale["trades"],
            "fill or depth drift")
    for state, (cash, held, qty, reserved) in zip(states, (
        (2500000, 0, 100, 0), (701400, 128500, 240, 0), (701400, 0, 240, 0),
        (1343150, 0, 190, 0), (1343150, 0, 190, 0), (1343150, 0, 190, 10), (1343150, 0, 190, 0),
    )):
        require(state["account"] == dict(cash_minor=cash, held_minor=held, shares=[qty]+[100]*4,
                                          reserved=[reserved]+[0]*4), "practice balance drift")


def _sample(quotes, mode, pair, rate):
    if mode != "retained":
        return _exercise(quotes, mode, pair, rate)
    with tempfile.TemporaryDirectory(prefix="practice-bench-") as tmp:
        root = Path(tmp).resolve() / "desk"
        with Store(root) as store:
            states, sample = _exercise(quotes, mode, pair, rate, store)
            receipt = store.read()
        # Release both the original controller and the storage lock before
        # measuring a new desk's recovery from the on-disk receipt alone.
        start = monotonic_ns()
        with Store(root) as fresh, practice.Practice(quotes, streaming=True, store=fresh) as desk:
            restored = desk.start()
            sample["restart_ns"] = monotonic_ns() - start
            require(receipt is not None and fresh.read() == receipt and desk._worker is not None
                    and len(desk._records) == len(states)
                    and practice._encode(restored) == practice._encode(states[-1]),
                    "retained restart changed receipt or snapshot")
        return states, sample


def _exercise(quotes, mode, pair, rate, store=None):
    streaming = mode != "file"
    with practice.Practice(quotes, streaming=streaming, store=store) as client:
        start = monotonic_ns()
        states = [client.start()]
        reset = monotonic_ns() - start
        worker = client._worker
        require((worker is not None) == streaming, "wrong controller mode")
        rows = []
        timer = select.poll()
        epoch = monotonic_ns()
        for i, request in enumerate(TICKETS[:-1]):
            # Offers are pre-scheduled. A late reply cannot shift later deadlines.
            due = i * NS // rate
            ticket = dict(_ticket(request), head=states[-1]["head"])
            while (remaining := epoch + due - monotonic_ns()) > 0:
                timer.poll((remaining + 999999) // 1000000)
            sent = monotonic_ns() - epoch
            response = client.order(ticket)
            done = monotonic_ns() - epoch
            require(client._worker is worker, "unexpected file fallback in scheduled window")
            states.append(response)
            rows.append(dict(due=due, dispatch=sent, reply=done))

        # Model a lost client reply after commit. Practice must return the
        # identical receipt and restart its stream from that verified head.
        start = monotonic_ns()
        retry = client.order(ticket)
        retry_ns = monotonic_ns() - start
        require(retry == states[-1], "retry changed the committed outcome")
        resumed = client._worker
        if streaming:
            require(resumed is not None and resumed is not worker, "stream did not recover")
        next_ticket = dict(_ticket(TICKETS[-1]), head=retry["head"])
        start = monotonic_ns()
        states.append(client.order(next_ticket))
        resume_ns = monotonic_ns() - start
        require(client._worker is resumed, "unexpected fallback after restart")
        _verify(states)
        client._stop_worker()
        root = client._folder
        head = states[-1]["head"]
        start = monotonic_ns()
        raw = subprocess.check_output([market.CLI, root / "opening.json", root / "archive", head],
                                      cwd=market.ROOT, env={"ONEMARKET_ENV": "SIM"}, timeout=15)
        replay_ns = monotonic_ns() - start
        require(len(list((root / "archive").iterdir())) == len(states)
                and practice._decode(raw) == dict(head=head, record=client._records[-1]),
                "fresh replay or record count mismatch")
    return states, dict(mode=mode, pair=pair, reset_ns=reset, scheduled_ns=rows,
                        retry_ns=retry_ns, resume_ns=resume_ns, replay_ns=replay_ns)


def _summary(samples, rate):
    count = len(TICKETS) - 1
    require(samples and all(len(s["scheduled_ns"]) == count for s in samples), "incomplete ticket schedule")
    rows = [row for sample in samples for row in sample["scheduled_ns"]]
    window = count * NS // rate
    elapsed = sum(max(window, s["scheduled_ns"][-1]["reply"]) for s in samples)
    require(all(
        r["due"] == i % count * NS // rate and r["due"] <= r["dispatch"] <= r["reply"]
        and (i % count == 0 or rows[i-1]["reply"] <= r["dispatch"])
        for i, r in enumerate(rows)), "invalid scheduled timings")
    phases = ("reset_ns", "retry_ns", "resume_ns", "replay_ns")
    if samples[0].get("mode") == "retained":
        phases += ("restart_ns",)
    return dict(offered=len(samples)*count, completed=len(rows), business_rejections=len(samples),
                offered_per_s=rate, achieved_per_s=len(rows)*NS//elapsed, elapsed_ns=elapsed,
                window_ns=window*len(samples), drain_ns=elapsed-window*len(samples),
                wait_ns=quantiles([r["dispatch"]-r["due"] for r in rows]),
                service_ns=quantiles([r["reply"]-r["dispatch"] for r in rows]),
                response_ns=quantiles([r["reply"]-r["due"] for r in rows]),
                **{k: quantiles([s[k] for s in samples]) for k in phases})


def run(pairs=6, rate=100, *, retained=False):
    practice._require_sim()
    require(1 <= pairs <= 20 and 10 <= rate <= 10000, "invalid pair count or rate")
    pins = {name: digest((market.ROOT / name).read_bytes()) for name in BINARIES}
    machine = host()
    machine.update(python=platform.python_version(), topology="Local Practice.order, one writer, five SIM instruments")
    quotes = market.build_market()
    samples, baseline = [], None
    modes = ("stream", "retained") if retained else ("file", "stream")
    for i in range(pairs):
        for mode in (modes if i % 2 == 0 else reversed(modes)):
            states, sample = _sample(quotes, mode, i+1, rate)
            encoded = practice._encode(states)
            if baseline is None:
                baseline = encoded
            require(encoded == baseline, "paired snapshots or receipts diverged")
            samples.append(sample)
    require(all(digest((market.ROOT / k).read_bytes()) == v for k, v in pins.items()), "binary changed")
    summary = {m: _summary([s for s in samples if s["mode"] == m], rate) for m in modes}
    schema = "onemarket.sim.practice-retained.v1" if retained else "onemarket.sim.practice-benchmark.v1"
    restart = (" Both modes use warm streams. Retained restart spans reopening the store and creating "
               "a fresh Practice and controller through verified state readback after clean shutdown.") if retained else ""
    # Preserve the v1 snapshot fingerprint for comparison with archived
    # reports. The complete bytes, including history, must match in every
    # pair above and across retained restart in _sample.
    original = [{k: v for k, v in state.items() if k != "order_events"} for state in states]
    return dict(schema=schema, label=market.LABEL, informational=True,
                timestamp=datetime.now(timezone.utc).isoformat(), environment="SIM", host=machine,
                binary_hashes=pins, market_head=quotes["head"], head=states[-1]["head"],
                snapshots_sha256=digest(practice._encode(original)), snapshots_with_history_sha256=digest(baseline),
                pairs=pairs, summary=summary, samples=samples,
                tickets=[_ticket(row) for row in TICKETS],
                method="Five fixed deadlines per reset. Service spans Practice.order. Response includes queueing. "
                       "Completions include the cash denial. Rates include drain. Reset, exact retry after a lost "
                       "client reply, resumed cancel and fresh process replay are separate. No HTTP or browser. "
                       "Nearest-rank tails on these small samples cannot establish capacity." + restart)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pairs", type=int, default=6)
    parser.add_argument("--rate", type=int, default=100, help="scheduled tickets per second")
    parser.add_argument("--retained", action="store_true", help="compare temporary and retained SIM streams")
    parser.add_argument("--output", type=Path, help="new JSON report path, otherwise stdout")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("choose a new report path")
    data = json.dumps(run(args.pairs, args.rate, retained=args.retained), indent=2, sort_keys=True)
    if args.output:
        with args.output.open("x", encoding="utf-8") as report:
            report.write(data + "\n")
    else:
        print(data)


if __name__ == "__main__":
    main()
