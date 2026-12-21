"""Time a fixed backlog of durable two-instrument SIM waves and full recovery."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import threading

from assess_scale import CPP, LABEL, NS, digest, host, quantiles, read, require
from run_continuous import CLI, GENESIS, OPENING, canonical, instruction


def prepare(folder, config, waves, size, *, close_last=True):
    # Four attempts per account per logical second. Logical time is
    # independent of elapsed time in both the backlog and scheduled runs.
    opening = folder / "opening.json"
    opening.write_bytes(canonical(dict(config, step_ns=250000000)))
    paths = []
    for w in range(waves):
        requests = []
        for _ in range(size // 8):
            for seller, symbol in zip(("B", "C"), config["instruments"]):
                for source, buyer in ((seller, "A"), ("A", seller)):
                    for account, action in ((source, "SELL"), (buyer, "BUY")):
                        key = str(w * size + len(requests) + 1)
                        requests.append(instruction(account, key, symbol, action, 10))
        path = folder / f"input-{w}.json"
        path.write_bytes(canonical(dict(kill=False, close=close_last and w+1 == waves, requests=requests)))
        paths.append(path)
    return opening, paths


def verify(folder, opening, paths, config, size, lines, *, separate_close=False):
    head = GENESIS
    expected = [dict(account=a["account"], cash_minor=a["cash_minor"], held_minor=0,
                     shares=a["shares"], reserved=[0, 0]) for a in config["accounts"]]
    require(len(lines) == len(paths) and len(paths) > int(separate_close), "missing wave")
    base = read(OPENING.parent / "risk.json")
    rules = [dict(base, instrument_id=i) for i in config["instruments"]]
    opening_pin = digest(canonical(dict(config=read(opening), rules=rules)))
    pins = {r["instrument_id"]: "sha256:" + digest(canonical(r)) for r in rules}
    for i, (line, path) in enumerate(zip(lines, paths), 1):
        reply = json.loads(line)
        record = reply["record"]
        data = (folder / f"{i:08d}.json").read_bytes()
        require(reply["head"] == digest(data) and data == canonical(record) and record["sequence"] == i
                and record["previous"] == head and record["wave"] == read(path)
                and record["opening_sha256"] == opening_pin and record["label"] == LABEL
                and record["schema"] == "onemarket.sim.portfolio.v1"
                and not record["killed"] and record["wave"]["close"] == (i == len(paths)), "unbound wave")
        head = reply["head"]
        count = 0 if separate_close and i == len(paths) else size
        require(len(record["wave"]["requests"]) == count and len(record["decisions"]) == count
                and len(record["trades"]) == count // 2
                and record["open_sha256"] == digest(b"onemarket.open.v1")
                and not record["live_orders"] and record["accounts"] == expected, "missing fills or portfolio drift")
        for j, d in enumerate(record["decisions"]):
            symbol = config["instruments"][j // 4 % 2]
            order = (i-1)*size//2 + 4*(j//8) + j%4 + 1
            require(d == dict(status="ROUTED", retry=False, order_id=order, rule_set_id=pins[symbol]),
                    "unexpected risk outcome or exchange ID")
        for j, trade in enumerate(record["trades"]):
            symbol = config["instruments"][j // 2 % 2]
            buy = (i-1)*size//2 + 4*(j//4) + 2*(j%2+1)
            require(trade == dict(id=f"C-{symbol}-{buy}-1", instrument_id=symbol, price_ticks=1000,
                                  qty_units=10, buy_order_id=buy, sell_order_id=buy-1), "bad fill")
    before = time.monotonic_ns()
    replay = subprocess.check_output([CLI, opening, folder, head], timeout=180)
    recovery = time.monotonic_ns() - before
    require(replay == lines[-1], "recovery diverged")
    return head, recovery


def main():
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", type=int, default=64)
    parser.add_argument("--size", type=int, default=256)
    args = parser.parse_args()
    n = args.size * args.waves
    require(1 <= args.waves <= 128 and args.size in (8, 32, 128, 256, 512) and n <= 65536,
            "invalid portfolio schedule")
    config = read(OPENING)
    require(config["label"] == LABEL and config["instruments"] == [123456, 123457],
            "unexpected synthetic portfolio")
    root = Path("build/bench")
    root.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(dir=root, prefix="continuous."))
    binaries = (CLI, CPP / "exchange_sim/continuous-book", CPP / "risk_gateway/risk-gateway")
    pins = [digest(path.read_bytes()) for path in binaries]
    with tempfile.TemporaryDirectory(dir=out) as temp:
        folder = Path(temp)
        archive = folder / "archive"
        opening, paths = prepare(folder, config, args.waves, args.size)
        lines, arrivals = [], []
        start = time.monotonic_ns()
        with subprocess.Popen([CLI, opening, archive, GENESIS, *paths], stdout=subprocess.PIPE) as child:
            watchdog = threading.Timer(180, child.kill)
            watchdog.start()
            try:
                for line in child.stdout:
                    arrivals.append(time.monotonic_ns() - start)
                    lines.append(line)
                require(child.wait(timeout=15) == 0, "portfolio run failed")
            finally:
                watchdog.cancel()
                if child.poll() is None:
                    child.kill()
                watchdog.join()
        elapsed = time.monotonic_ns() - start
        head, recovery = verify(archive, opening, paths, config, args.size, lines)
        storage = sum(f.stat().st_size for f in archive.iterdir())
    require(pins == [digest(path.read_bytes()) for path in binaries], "binary changed during run")
    intervals = [end - start for start, end in zip([0] + arrivals, arrivals)]
    result = dict(schema="onemarket.sim.durable-load.v1", label=LABEL, informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=host(),
                  topology="fixed backlog, one SIM controller and private risk and book workers",
                  schedule="all offered at launch", offered=n, completed=n, fills=n//2,
                  waves=args.waves, wave_size=args.size, elapsed_ns=elapsed, achieved_per_s=n*NS//elapsed,
                  first_receipt_ns=arrivals[0], wave_interval_ns=quantiles(intervals),
                  receipt_times_ns=arrivals, recovery_ns=recovery, archive_bytes=storage,
                  head=head, binary_hashes=pins)
    result["host"]["topology"] = result.pop("topology")
    (out / "report.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print("Verified", out / "report.json", n, "requests,", result["achieved_per_s"], "per second,",
          recovery, "ns to recover")


if __name__ == "__main__":
    main()
