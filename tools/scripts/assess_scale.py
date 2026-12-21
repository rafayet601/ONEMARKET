"""Short, correctness-gated SIM measurements. Never a production capacity claim."""
import hashlib
import json
import os
import platform
import shlex
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

FIX = Path("tests/fixtures")
CPP = Path("build/release/cpp")
NS = 1_000_000_000
COUNT = 4000
REPEATS = 5
LABEL = "SYNTHETIC_REFERENCE"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def quantiles(values):
    values = sorted(values)
    return {name: values[(rank * len(values) - 1) // 1000]
            for name, rank in (("p50", 500), ("p99", 990), ("p99.9", 999), ("max", 1000))}


def summarize(runs, count, rate, burst):
    service, wait, response = [], [], []
    window = count * NS // rate
    elapsed = late = 0
    for samples in runs:
        require(len(samples) == count, "missing or extra book result")
        prev = 0
        for i, (due, start, finish) in enumerate(samples):
            require(due == i // burst * burst * NS // rate, "arrival schedule changed")
            require(max(due, prev) <= start <= finish, "invalid monotonic sample")
            prev = finish
            wait.append(start - due)
            service.append(finish - start)
            response.append(finish - due)
            late += finish > window
        elapsed += max(window, prev)
    n = count * len(runs)
    return dict(offered_per_s=rate, burst=burst, sessions=len(runs), completed=n,
                achieved_per_s=n * NS // elapsed, after_window=late,
                drain_ns=elapsed - window * len(runs), service_ns=quantiles(service),
                wait_ns=quantiles(wait), response_ns=quantiles(response))


def book_profiles(batch):
    pack = read(FIX / "sim/syn-book.r1.json")
    pin = "sha256:" + digest(json.dumps(pack, sort_keys=True, separators=(",", ":")).encode())
    require(pin == batch["Rules"]["market_rule_set_id"] and pack["label"] == LABEL
            and pack["effective_from"] <= batch["Date"] and not pack["blocked_by"]
            and not pack["requires"], "market pack is inactive or changed")
    keys = ("min_price_ticks", "max_price_ticks", "tick", "lot", "max_qty_units")
    bounds = " ".join(str(pack["rules"][key]) for key in keys)
    for mix, rate, burst in (("match", 100_000, 1), ("match", 1_000_000, 1),
                             ("match", 1_000_000, 500), ("match", 10_000_000, 1),
                             ("cancel", 1_000_000, 1), ("reject", 1_000_000, 1)):
        runs = []
        for _ in range(REPEATS):
            raw = subprocess.check_output([CPP / "bench/book-probe"], timeout=10,
                                          input=f"{bounds} {rate} {burst} {mix}\n".encode())
            runs.append([tuple(map(int, row.split())) for row in raw.splitlines()])
        yield dict(mix=mix, **summarize(runs, COUNT, rate, burst))


def timed(args):
    before = time.monotonic_ns()
    out = subprocess.check_output(args, timeout=60)
    return out, time.monotonic_ns() - before


def pipeline(root, pairs):
    batch = read(FIX / "sim/batch.json")
    sell, buy = batch["Requests"][:2]
    buy["Qty"] = sell["Qty"]
    batch["Rules"]["attempt_limit"] = pairs
    batch["Accounts"]["B"]["Shares"] = pairs * sell["Qty"]
    batch["Accounts"]["A"]["Cash"] = pairs * buy["Price"] * buy["Qty"]
    batch["Requests"] = [dict(req, Key=req["Key"] + str(i))
                         for i in range(pairs) for req in (sell, buy)]
    source, session, history = root / "batch.json", root / "session", root / "history"
    session.mkdir()
    source.write_text(json.dumps(batch))
    result, oms = timed(["build/tools/omsrun", source, session])
    broker = json.loads(result)
    trades = broker["Trades"]
    require(len(trades) == pairs and len(broker["Orders"]) == 2 * pairs and
            all(o["Status"] == "FILLED" for o in broker["Orders"]), "incomplete broker batch")
    ctl = [sys.executable, "tools/replayctl/replayctl.py"]
    pin, capture = timed(ctl + ["capture", session / "journal", history])
    replay_args = ctl + ["replay", history, pin.decode().strip(), "sim-analyst"]
    full, replay = timed(replay_args)
    recovered, recovery = timed(replay_args + ["--recover"])
    meta = read(history / "manifest.json")
    require(meta["journal_hash"] == broker["JournalHash"] and meta["snapshot_seq"] > 0 and
            full == recovered and not json.loads(full)["live_valid"], "archive replay mismatch")
    ticks = map(json.loads, (history / "ticks.ndjson").read_bytes().splitlines())
    prints = [e["payload"] for e in ticks if e["payload"]["kind"] == "TRADE"]
    require(len(prints) == pairs, "wrong public trade count")
    for i, (trade, tick) in enumerate(zip(trades, prints)):
        expected = (sell["Instrument"], sell["Price"], sell["Qty"])
        require((trade["Sell"], trade["Buy"]) == (2*i+1, 2*i+2) and
                (trade["Instrument"], trade["Price"], trade["Qty"]) == expected and
                (tick["instrument_id"], tick["price_ticks"], tick["qty_units"]) == expected,
                "unexpected execution or print")

    scenario = read(FIX / "posttrade/clean.json")
    scenario["intent_hash"] = digest((session / "intent.json").read_bytes())
    scenario["journal_hash"] = broker["JournalHash"]
    scenario["receipts"] = [dict(r, trade_id=t["ID"]) for t in trades for r in scenario["receipts"]]
    scenario_file, output = root / "scenario.json", root / "ledger.json"
    scenario_file.write_text(json.dumps(scenario))
    _, posttrade = timed(["build/tools/posttrade", session, scenario_file, output])
    report = read(output)
    ledger = report["state"]["ledger"]
    require(ledger["settled"] == pairs and ledger["reconciled"] and not ledger["exceptions"]
            and sorted(o["trade"]["trade_id"] for o in ledger["obligations"]) ==
            sorted(t["ID"] for t in trades), "unexpected settlement result")
    return dict(broker_ns=oms, capture_ns=capture, replay_ns=replay, recovery_ns=recovery,
                posttrade_ns=posttrade), dict(journal=broker["JournalHash"],
                                               feed=meta["state_hash"], ledger=report["state_hash"])


def batch_profile(folder, pairs):
    runs = []
    pins = read(FIX / "sim/scale-hashes.json")
    require(pins["label"] == LABEL, "unexpected scale baseline")
    expected = pins["batches"][str(2*pairs)]
    for _ in range(3):
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            elapsed, hashes = pipeline(Path(tmp), pairs)
        require(hashes == expected, "unrecognized journal, history or ledger for scaled fixture")
        runs.append(elapsed)
    return dict(requests=2*pairs, trades=pairs, hashes=expected, runs=runs,
                median={k: statistics.median(row[k] for row in runs) for k in runs[0]})


def host():
    def sysctl(name):
        return subprocess.check_output(["sysctl", "-n", name], text=True, stderr=subprocess.DEVNULL).strip()

    cpu = platform.processor() or "unknown"
    microcode = numa = ram = "unknown"
    if sys.platform == "darwin":
        try:
            cpu, ram = sysctl("machdep.cpu.brand_string"), int(sysctl("hw.memsize"))
        except (OSError, subprocess.CalledProcessError):
            cpu = os.environ.get("PROBE_CPU", cpu)
            ram = int(os.environ["PROBE_RAM_BYTES"]) if "PROBE_RAM_BYTES" in os.environ else ram
    elif sys.platform == "linux":
        info = dict(line.split(":", 1) for line in Path("/proc/cpuinfo").read_text().splitlines() if ":" in line)
        info = {k.strip(): v.strip() for k, v in info.items()}
        cpu, microcode = info.get("model name", cpu), info.get("microcode", microcode)
        ram = int(Path("/proc/meminfo").read_text().split()[1]) * 1024
        nodes = Path("/sys/devices/system/node/online")
        if nodes.exists():
            numa = nodes.read_text().strip()
    compile_cmd = next(c["command"] for c in read(Path("build/release/compile_commands.json"))
                       if c["file"].endswith("/order_book.cpp"))
    compiler = shlex.split(compile_cmd)[0]
    return dict(cpu=cpu, microcode=microcode, logical_cpus=os.cpu_count(), ram_bytes=ram,
                ram_speed="unknown", numa=numa, affinity="OS scheduled", kernel=platform.release(),
                os=platform.system(), arch=platform.machine(), bios_power="uncontrolled",
                irq_affinity="unknown", nic_firmware="no network", ptp="unused, monotonic clock",
                topology="local host, single book thread, sequential offline processes",
                compiler=subprocess.check_output([compiler, "--version"], text=True).splitlines()[0],
                compile_command=compile_cmd.replace(str(Path.cwd()), "."))


def main():
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    batch = read(FIX / "sim/batch.json")
    folder = Path("build/scale")
    folder.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=folder, prefix="assessment."))
    report = dict(label=LABEL, schema="prototype-scale.v1", informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=host(),
                  seed=batch["Seed"], instrument=batch["Rules"]["instrument_id"],
                  market=batch["Rules"]["market_rule_set_id"], date=batch["Date"],
                  book=list(book_profiles(batch)), batches=[batch_profile(run, n) for n in (4, 32, 128)])
    (run / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print("SYNTHETIC_REFERENCE | local diagnostic |", run / "report.json")
    print(json.dumps(report["host"], sort_keys=True))
    for row in report["book"]:
        print(json.dumps(row, sort_keys=True))
    for row in report["batches"]:
        print(row["requests"], "requests, median batch durations", row["median"], row["hashes"])


if __name__ == "__main__":
    main()
