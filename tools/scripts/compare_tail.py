"""Compare two local sim-load executables on an identical open-loop schedule."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from statistics import median
import tempfile

from bench_local import CPP, LABEL, TARGETS, digest, host, market, measure, require


def compare(baseline, candidate, seconds, rounds, rate):
    binaries = {"baseline": baseline.resolve(), "candidate": candidate.resolve()}
    pins = {key: digest(path.read_bytes()) for key, path in binaries.items()}
    require(pins["baseline"] != pins["candidate"], "identical binaries")
    cfg, _ = market()
    report = dict(schema="onemarket.sim.comparison.v1", label=LABEL, informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=host(), sha256=pins,
                  objectives_ns=TARGETS, date=cfg["business_date"], seed=cfg["master_seed"],
                  market=cfg["rule_set_id"], seconds=seconds, rounds=rounds, target_per_s=rate,
                  trials=[], median_of_run_percentiles_ns={})
    report["host"]["topology"] = "one local process at a time, four books on one router thread"
    for profile in ("hot", "broad", "steady"):
        runs = {name: [] for name in binaries}
        for i in range(rounds):
            for name in (list(binaries) if i % 2 == 0 else list(reversed(binaries))):
                path = binaries[name]
                require(digest(path.read_bytes()) == pins[name], "benchmark binary changed")
                row = measure(profile, rate, seconds, path)
                require(digest(path.read_bytes()) == pins[name], "benchmark binary changed")
                runs[name].append(row)
                report["trials"].append(dict(binary=name, **row))
                print(profile, name, row["achieved_per_s"], row["response_ns"], flush=True)
        report["median_of_run_percentiles_ns"][profile] = {
            name: {metric: {k: median(trial[metric][k] for trial in trials) for k in TARGETS}
                   for metric in ("response_ns", "from_wave_start_ns", "wave_lag_ns")}
            for name, trials in runs.items()
        }
    return report


def main():
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline", type=Path, help="trusted sim-load executable saved before the change")
    parser.add_argument("--seconds", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=4)
    parser.add_argument("--rate", type=int, default=200000)
    args = parser.parse_args()
    require(1 <= args.seconds <= 60 and 2 <= args.rounds <= 10 and args.rounds % 2 == 0 and
            4000 <= args.rate <= 2000000 and args.rate % 4000 == 0, "invalid schedule")
    result = compare(args.baseline, CPP / "bench/sim-load", args.seconds, args.rounds, args.rate)
    base = Path("build/bench")
    base.mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(dir=base, prefix="comparison.")) / "report.json"
    output.write_text(json.dumps(result, sort_keys=True, indent=2) + "\n")
    print("Verified", output)


if __name__ == "__main__":
    main()
