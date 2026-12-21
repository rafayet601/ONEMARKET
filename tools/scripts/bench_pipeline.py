"""Measure independent OMS decisions and market data on fixed arrival schedules."""
import json
import os
import subprocess

from assess_scale import CPP, FIX, digest, read, require, summarize


def summary(name, rows, count, rate, burst):
    require(count >= 1000 and rate > 0 and burst > 0 and len(rows) == count,
            "invalid probe dimensions")
    report = summarize([rows], count, rate, burst)
    report.update(profile=name, offered=count)
    if name in ("oms_risk", "oms_warm", "md_tick"):
        report["p99_objective_ns"] = 250000
        report["above_objective"] = report["response_ns"]["p99"] > 250000
    return report


def pipeline(folder):
    go = os.getenv("GO", "go")
    probes = []
    output = subprocess.check_output(
        [go, "test", "-count=1", "-v", "-run", "^TestOpenLoopRisk$", "./go/oms"],
        env=dict(os.environ, ONEMARKET_PROBE="samples"), timeout=90)
    expected = {"oms_risk": 2000, "oms_warm": 2000, "opening_burst": 2000, "risk_reject": 0,
                "reconnect_retry": 1, "risk_outage": 0}
    raw = {}
    for line in output.splitlines():
        if not line.startswith(b"SAMPLES "):
            continue
        _, name, rate, burst, routed, setup, samples = line.decode().split(" ", 6)
        require(name in expected and int(routed) == expected.pop(name), "risk probe routing mismatch")
        raw[name] = json.loads(samples)
        probes.append(dict(summary(name, raw[name], 2000, int(rate), int(burst)), routed=int(routed), warmup_ns=int(setup)))
    require(not expected, "missing risk profiles")

    feed = (FIX / "md/expected.ndjson").read_bytes()
    golden = read(FIX / "md/expected.json")
    require(digest(feed) == golden["history_hash"], "changed market data tape")
    data = subprocess.check_output([CPP / "bench/md-load", FIX / "sim/syn-book.r1.json", golden["state_hash"]],
                                   input=feed, timeout=60)
    lines = iter(data.decode().splitlines())
    for name, rate, count in (("md_tick", 20000, 2800), ("md_recovery", 2000, 1000)):
        require(next(lines, "") == f"{name} {rate} {count}", "unexpected probe schedule")
        raw[name] = [list(map(int, next(lines, "").split())) for _ in range(count)]
        probes.append(summary(name, raw[name], count, rate, 1))
    require(next(lines, None) is None, "unaccounted samples")
    # Store the schedule, actual start and completion separately for every request.
    log = json.dumps(raw, separators=(",", ":"), sort_keys=True).encode()
    (folder / "samples.json").write_bytes(log)
    return dict(profiles=probes, samples_hash=digest(log), feed_hash=golden["history_hash"],
                risk_binary_hash=digest((CPP / "risk_gateway/risk-gateway").read_bytes()),
                feed_binary_hash=digest((CPP / "bench/md-load").read_bytes()),
                go=subprocess.check_output([go, "version"], text=True).strip(),
                topology="one Go session, private risk child on routed orders, separate C++ feed reader")
