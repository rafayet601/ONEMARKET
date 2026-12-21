"""Exercise multi-book load and compare real journal flush policies on one host."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

from bench_pipeline import pipeline
from assess_scale import CPP, FIX, LABEL, NS, digest, host, read, require

# Wave size, per-instrument capacity, 70/10/10/10 skew, cancel cycle, random gaps.
PROFILES = {
    "steady": (1, 64, 0, 0, 0),
    "poisson": (1, 64, 1, 0, 1),
    "broad": (200, 64, 0, 0, 0),
    "hot": (200, 256, 1, 0, 0),
    "overload": (200, 64, 1, 0, 0),
    "cancel50": (1, 256, 0, 2, 0),
    "cancel90": (1, 256, 0, 10, 0),
    "cancel99": (1, 256, 0, 100, 0),
}
PACK = FIX / "sim/syn-book.r1.json"
GAPS = FIX / "sim/arrival-gaps.json"
MARKET = FIX / "sim/multi.json"
TARGETS = {"p50": 10000, "p99": 50000, "p99.9": 150000}


def market():
    pack = read(PACK)
    scenario = read(MARKET)
    pin = digest(json.dumps(pack, sort_keys=True, separators=(",", ":")).encode())
    require(scenario["label"] == pack["label"] == LABEL and
            pack["effective_from"] <= scenario["business_date"] and
            not pack["requires"] and not pack["blocked_by"] and
            "sha256:" + pin == scenario["rule_set_id"] == read(FIX / "sim/session.json")["rule_set_id"],
            "unrecognized or inactive market")
    bounds = [pack["rules"][k] for k in ("min_price_ticks", "max_price_ticks", "tick", "lot", "max_qty_units")]
    return scenario, bounds


def latency(row):
    count, median, tail, extreme, maximum = row
    require(count >= 0 and 0 <= median <= tail <= extreme <= maximum, "invalid histogram")
    return dict(count=count, p50=median, p99=tail, **{"p99.9": extreme}, max=maximum)


def summarize(rows, ids, name, rate, seconds):
    wave, depth, skew, cycle, random = PROFILES[name]
    n, window, elapsed, peak, fills, canceled, closed = rows[0]
    done, refused, lag, active = map(latency, rows[1:5])
    require(lag["count"] == n // wave and active["count"] == done["count"] and
            all(active[k] <= done[k] for k in TARGETS), "invalid wave timing")
    expected_full = n * 38 // 100 if name == "overload" else 0
    require(n == rate * seconds and 0 < window <= elapsed and
            (random or window == seconds * NS) and 0 < peak <= wave and
            done["count"] + refused["count"] == n and refused["count"] == expected_full,
            "invalid schedule or unaccounted commands")
    if cycle:
        require((fills, canceled, closed) == (0, n // cycle, n - 2 * (n // cycle)),
                "missing cancellation or unexpected order state")
    else:
        require((fills, canceled, closed) == (done["count"] // 2, 0, 0), "unexpected trade count")
    require([r[0] for r in rows[5:]] == ids, "missing or reordered instrument results")
    lanes = {}
    for instrument, full, *times in rows[5:]:
        hot = instrument == ids[0]
        offered = (n * (7 if hot else 1) // 10) if skew else n // 4
        response = latency(times)
        require(full == (expected_full if hot else 0) and response["count"] + full == offered,
                "unexpected refusal or starvation")
        lanes[str(instrument)] = dict(offered=offered, full=full, response_ns=response)
    return dict(profile=name, target_per_s=rate, offered=n, offered_per_s=n * NS // window,
                achieved_per_s=done["count"] * NS // elapsed, sessions=n // 4000,
                elapsed_ns=elapsed, window_ns=window, drain_ns=elapsed-window,
                burst=wave, queue_slots=depth, peak_pending=peak, fills=fills,
                canceled=canceled, already_closed=closed, instruments=lanes,
                response_ns=done, refusal_ns=refused, wave_lag_ns=lag, from_wave_start_ns=active,
                above_objective=[k for k, limit in TARGETS.items() if done[k] > limit])


def measure(profile, rate, seconds, binary=CPP / "bench/sim-load"):
    cfg, bounds = market()
    wave, depth, skew, cycle, random = PROFILES[profile]
    ids = cfg["instruments"]
    request = [*bounds, depth, *ids, cfg["master_seed"], rate, seconds, wave, skew, cycle, random]
    if random:
        request.extend(read(GAPS))
    out = subprocess.check_output([binary, "load"], timeout=seconds * 5 + 20,
                                  input=(" ".join(map(str, request)) + "\n").encode())
    return summarize([list(map(int, row.split())) for row in out.splitlines()], ids, profile, rate, seconds)


def journal(folder, repeats):
    """Use full syncs. Compare files, state, stream, replay and per-run counters."""
    sim = CPP / "exchange_sim/exchange-sim"
    script = read(FIX / "sim/session.json")
    # Reuse the two compatible same-price templates, with fresh IDs.
    maker = script["commands"][1]
    script["commands"] = [dict(maker, command_id=i, order_id=i, action="SELL" if i % 2 else "BUY")
                          for i in range(1, 257)]
    source = folder / "journal-input.json"
    source.write_text(json.dumps(script, sort_keys=True))
    policies = (1, 4, 16, 64)
    samples = {value: [] for value in policies}
    reference = None
    for repeat in range(repeats):
        # Rotate the first policy to reduce ordering bias on repeated runs.
        for group in policies[repeat:] + policies[:repeat]:
            with tempfile.TemporaryDirectory(dir=folder) as tmp:
                target = Path(tmp) / "journal"
                before = time.monotonic_ns()
                result = subprocess.run([sim, "run", source, PACK, target, "--events",
                                         f"--commit-groups={group}", "--journal-stats"],
                                        capture_output=True, check=True, timeout=90)
                wall = time.monotonic_ns() - before
                stats = json.loads(result.stderr)
                report = json.loads(result.stdout)
                require(stats["schema"] == "onemarket.journal.stats.v1" and stats["label"] == LABEL
                        and stats["groups"] == report["commands"] == 256 and stats["commit_groups"] == group
                        and report["trades"] == 128 and report["resting_units"] == 0
                        and report["executed_units"] == 128 * maker["qty_units"]
                        and 0 < stats["persist_ns"] <= wall, "invalid journal measurement")
                replay = subprocess.check_output([sim, "replay", "-", PACK, target, "--events"], timeout=60)
                files = {f.name: digest(f.read_bytes()) for f in target.iterdir()}
                require(result.stdout == replay, "journal replay changed")
                if reference is None:
                    reference = (replay, files)
                require(reference == (replay, files), "flush policy changed durable evidence")
                samples[group].append(dict(stats, wall_ns=wall))
    require(samples[1][0]["commits"] == 257 and samples[16][0]["commits"] < 257,
            "grouped commit did not reduce flushes")
    return dict(commands=256, trades=128, journal_hash=report["journal_hash"],
                state_hash=report["state_hash"], runs=samples,
                median_persist_ns={g: statistics.median(x["persist_ns"] for x in values)
                                   for g, values in samples.items()})


def main():
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", default=os.getenv("BENCH_SECONDS", "5"), type=int, help="scheduled seconds per profile (1 to 300)")
    parser.add_argument("--rate", default=os.getenv("BENCH_RATE", "200000"), type=int, help="4000 to 2000000 in steps of 4000")
    parser.add_argument("--profile", choices=PROFILES, action="append")
    parser.add_argument("--journal-runs", type=int, choices=(0, 1, 3), default=os.getenv("BENCH_JOURNAL_RUNS", "3"))
    args = parser.parse_args()
    require(1 <= args.seconds <= 300 and 4000 <= args.rate <= 2000000 and args.rate % 4000 == 0,
            "invalid duration or rate")
    require(args.journal_runs in (0, 1, 3), "expected 0, 1 or 3 journal trials")
    cfg, _ = market()
    base = Path("build/bench")
    base.mkdir(exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=base, prefix="local."))
    report = dict(schema="onemarket.bench.local.v3", label=LABEL, informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=host(),
                  seed=cfg["master_seed"], date=cfg["business_date"], market=cfg["rule_set_id"],
                  gap_table_sha256=digest(GAPS.read_bytes()), sim_load_sha256=digest((CPP / "bench/sim-load").read_bytes()),
                  objectives_ns=TARGETS, load=[])
    report["host"]["topology"] = "local host, one router thread, four independent books, separate journal trials"
    print("SYNTHETIC_REFERENCE | single-thread router | durations in ns |", folder, flush=True)
    for profile in args.profile or PROFILES:
        row = measure(profile, args.rate, args.seconds)
        report["load"].append(row)
        print(profile, "offered/s", row["offered_per_s"], "completed/s", row["achieved_per_s"],
              "refused", row["refusal_ns"]["count"], "latency", row["response_ns"],
              "wave lag p99", row["wave_lag_ns"]["p99"], "over target", row["above_objective"], flush=True)
    if args.journal_runs:
        report["journal"] = journal(folder, args.journal_runs)
        print("Durable journal median ns by max group count", report["journal"]["median_persist_ns"])
    if not args.profile:
        report["pipeline"] = pipeline(folder)
        for row in report["pipeline"]["profiles"]:
            print(row["profile"], "offered/s", row["offered_per_s"], "completed/s", row["achieved_per_s"],
                  "latency", row["response_ns"], "after window", row["after_window"])
    (folder / "report.json").write_text(json.dumps(report, sort_keys=True, indent=2) + "\n")
    print("Verified", folder / "report.json")


if __name__ == "__main__":
    main()
