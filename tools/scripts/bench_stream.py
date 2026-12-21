"""Offer fixed, simultaneous waves to the durable SIM path through a bounded local queue."""
import argparse
from bisect import bisect_left, bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import select
import subprocess
import tempfile
import threading
from time import monotonic_ns

from assess_scale import CPP, LABEL, NS, digest, host, quantiles, read, require
from bench_continuous import prepare, verify
from run_continuous import CLI, GENESIS, OPENING, canonical

PHASES = ("submit", "risk_exit", "match", "reconcile", "prelaunch", "commit")


def schedule(waves, size, rate, burst, depth):
    require(1 <= waves < 1024 and size in (8, 32, 128, 256, 512) and waves * size < 65536
            and 1 <= burst <= waves and waves % burst == 0 and 1 <= depth <= waves
            and 1 <= rate <= 2000000 and waves * size <= 120 * rate
            and burst * size <= 10 * rate, "invalid stream schedule")
    # The epoch is fixed before the first admission. No completion can move it.
    return [i // burst * burst * size * NS // rate for i in range(waves)], waves * size * NS // rate


def summarize(rows, waves, size, rate, burst, depth):
    due, window = schedule(waves, size, rate, burst, depth)
    require(len(rows) == waves, "lost wave")
    done, refused, released = [], [], []
    last_admit = peak = 0
    for i, row in enumerate(rows):
        admit = row["admission"]
        require(row["due"] == due[i] and admit >= max(last_admit, due[i]), "schedule drift")
        last_admit = admit
        if i % burst == 0:
            busy = row["pending"]
            # Release and admission are serialized. Equal clock readings
            # may occur in either order on a coarse monotonic clock.
            freed = len(done) - busy
            require(0 <= busy <= depth and bisect_left(released, admit) <= freed <= bisect_right(released, admit),
                    "invalid outstanding count")
        require(row["pending"] == busy and admit == rows[i - i % burst]["admission"], "unaccounted input")
        if busy == depth:
            require(row["outcome"] == "refused" and not {"reply", "dispatch", "release", "timing_ns"}.intersection(row), "over-admission")
            refused.append(admit - due[i])
            continue
        busy += 1
        peak = max(peak, busy)
        require(row["outcome"] == "committed" and max(admit, released[-1] if released else 0) <= row["dispatch"] <= row["reply"] <= row["release"],
                "out-of-order or missing reply")
        timing = row["timing_ns"]
        require(set(timing) == set(PHASES) and all(type(t) is int and t >= 0 for t in timing.values())
                and sum(timing.values()) <= row["reply"] - row["dispatch"], "invalid phase timing")
        done.append(row)
        released.append(row["release"])
    require(done and len(done) + len(refused) == waves, "unaccounted work")
    elapsed = max(window, released[-1], last_admit)
    completed = len(done) * size
    return dict(waves=waves, wave_size=size, burst_waves=burst, max_outstanding=depth, peak_outstanding=peak,
                offered=waves * size, completed=completed, fills=completed // 2, refused=len(refused) * size,
                offered_per_s=rate, achieved_per_s=completed * NS // elapsed,
                window_ns=window, elapsed_ns=elapsed, drain_ns=elapsed-window,
                after_window=size * sum(r["reply"] > window for r in done),
                admission_lag_ns=quantiles([r["admission"] - r["due"] for r in rows]),
                refusal_ns=quantiles(refused) if refused else None,
                client_decode_ns=quantiles([r["release"] - r["reply"] for r in done]),
                queue_ns=quantiles([r["dispatch"] - r["admission"] for r in done]),
                service_ns=quantiles([r["reply"] - r["dispatch"] for r in done]),
                response_ns=quantiles([r["reply"] - r["due"] for r in done]),
                wave_phase_ns={k: quantiles([r["timing_ns"][k] for r in done]) for k in PHASES})


def offer(child, frames, due, burst, depth):
    head = GENESIS
    rows, accepted, lines = [], [], []
    tasks = []
    released = 0
    lock = threading.Lock()
    timer = select.poll()

    def send(frame, row):
        nonlocal head, released
        row["dispatch"] = monotonic_ns() - epoch
        child.stdin.write(b'{"previous":"' + head.encode("ascii") + b'","wave":' + frame + b'}\n')
        child.stdin.flush()
        response = child.stdout.readline(8 << 20)
        require(response.endswith(b"\n"), "missing or oversized receipt")
        row["reply"] = monotonic_ns() - epoch
        message = json.loads(response)
        ack = message["ack"]
        head = ack["head"]
        row.update(timing_ns=message["timing_ns"], outcome="committed")
        lines.append(json.dumps(ack, separators=(",", ":")).encode() + b"\n")

        with lock:
            row["release"] = monotonic_ns() - epoch
            released += 1

    with ThreadPoolExecutor(max_workers=1) as sender:
        sender.submit(lambda: None).result()
        epoch = monotonic_ns()
        for first in range(0, len(frames), burst):
            while True:
                remaining = epoch + due[first] - monotonic_ns()
                if remaining <= 0:
                    break
                timer.poll((remaining + 999999) // 1000000)
            # Admit each group atomically against one capacity observation.
            # A slow dispatch or a full pipe never blocks the next offer.
            with lock:
                admission = monotonic_ns() - epoch
                for i in range(first, first + burst):
                    pending = len(accepted) - released
                    row = dict(due=due[i], admission=admission, pending=pending)
                    rows.append(row)
                    if pending == depth:
                        row["outcome"] = "refused"
                    else:
                        accepted.append(i)
                        tasks.append(sender.submit(send, frames[i], row))
        for task in tasks:
            task.result()
    close = {}
    send(canonical(dict(close=True, kill=False, requests=[])), close)
    return rows, accepted, lines, close["reply"] - close["dispatch"]


def run(waves, size, rate, burst, depth):
    require(os.getenv("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    due, _ = schedule(waves, size, rate, burst, depth)
    cfg = read(OPENING)
    require(cfg["label"] == LABEL and cfg["instruments"] == [123456, 123457], "unknown portfolio")
    root = Path("build/bench")
    root.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(dir=root, prefix="stream."))
    archive = out / "archive"
    opening, paths = prepare(out, cfg, waves, size, close_last=False)
    frames = [p.read_bytes() for p in paths]
    close = out / "close.json"
    close.write_bytes(canonical(dict(close=True, kill=False, requests=[])))
    binaries = (CLI, CPP / "exchange_sim/continuous-book", CPP / "risk_gateway/risk-gateway")
    pins = {str(p): digest(p.read_bytes()) for p in binaries}
    start = monotonic_ns()
    with subprocess.Popen([CLI, opening, archive, GENESIS, "--stream"],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as child:
        watchdog = threading.Timer(240, child.kill)
        watchdog.start()
        try:
            require(child.stdout.readline(128) == b'{"ready":"GENESIS"}\n', "stream failed to initialize")
            startup = monotonic_ns() - start
            rows, accepted, lines, close_ns = offer(child, frames, due, burst, depth)
            child.stdin.close()
            require(child.stdout.read(1) == b"" and child.wait(timeout=15) == 0, "unclean session exit")
        finally:
            watchdog.cancel()
            if child.poll() is None:
                child.kill()
            watchdog.join()
    result = summarize(rows, waves, size, rate, burst, depth)
    require(accepted == [i for i, r in enumerate(rows) if r["outcome"] == "committed"], "dispatch mismatch")
    committed = [paths[i] for i in accepted] + [close]
    head, recovery = verify(archive, opening, committed, cfg, size, lines, separate_close=True)
    require(len(list(archive.iterdir())) == len(committed) and
            all(digest(p.read_bytes()) == pins[str(p)] for p in binaries), "archive length or binary changed")
    samples = canonical(rows)
    (out / "samples.json").write_bytes(samples)
    machine = host()
    machine["topology"] = "local bounded client queue, one sessionctl, private C++ risk and book processes"
    result.update(schema="onemarket.sim.stream-load.v1", label=LABEL, informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=machine, head=head,
                  startup_ns=startup, closure_ns=close_ns, recovery_ns=recovery,
                  binary_hashes=pins, samples_sha256=digest(samples))
    (out / "report.json").write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print("Verified", out / "report.json", result["completed"], "completed,", result["refused"],
          "refused,", result["achieved_per_s"], "per second, scheduled p99", result["response_ns"]["p99"], "ns")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--waves", type=int, default=64)
    parser.add_argument("--size", type=int, default=32)
    parser.add_argument("--rate", type=int, default=3200)
    parser.add_argument("--burst", type=int, default=1)
    parser.add_argument("--depth", type=int, default=4)
    run(**vars(parser.parse_args()))
