"""Pair the 100-maker probe with a trusted earlier build of the same probe."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import tempfile

from assess_scale import COUNT, CPP, LABEL, digest, host, quantiles, read, require, summarize
from bench_local import market


# Same mixes as assess_scale.book_profiles. Only match has an incoming
# taker in the second half of every 200-command block.
CASES = (
    ("match", 100_000, 1), ("match", 1_000_000, 1),
    ("match", 1_000_000, 500), ("match", 10_000_000, 1),
    ("cancel", 1_000_000, 1), ("reject", 1_000_000, 1),
)


def build_info(pin, machine):
    commands = read(CPP.parent / "compile_commands.json")
    driver, = [c["command"] for c in commands if c["file"].endswith("/bench/book_probe.cpp")]
    return dict(sha256=pin, compiler=machine["compiler"], compile_command=machine["compile_command"],
                probe_compile_command=driver.replace(str(Path.cwd()), "."))


def save_baseline(probe, target):
    data = probe.read_bytes()
    info = build_info(digest(data), host())
    require(digest(probe.read_bytes()) == info["sha256"], "probe changed during capture")
    # Do not overwrite a prior executable or attach its metadata to a new one.
    sidecar = target.with_name(target.name + ".build.json")
    with sidecar.open("x") as out:
        try:
            with target.open("xb") as binary:
                binary.write(data)
                os.fchmod(binary.fileno(), 0o700)
        except OSError:
            sidecar.unlink()
            raise
        print(json.dumps(info, sort_keys=True, indent=2), file=out)


def baseline_info(path, pin):
    sidecar = path.with_name(path.name + ".build.json")
    if not sidecar.exists():
        return dict(sha256=pin, status="unavailable")
    info = read(sidecar)
    require(isinstance(info, dict) and info.get("sha256") == pin and
            set(info) == {"sha256", "compiler", "compile_command", "probe_compile_command"} and
            all(isinstance(value, str) and value.strip() for value in info.values()),
            "invalid or mismatched baseline metadata")
    return info


def run(path, pin, payload, rate, burst):
    require(digest(path.read_bytes()) == pin, "probe changed before execution")
    raw = subprocess.check_output([path], input=payload, timeout=10)
    require(digest(path.read_bytes()) == pin, "probe changed during execution")
    samples = [tuple(map(int, row.split())) for row in raw.splitlines()]
    # Require every response in original schedule order before partitioning.
    stats = summarize([samples], COUNT, rate, burst)
    stats["trace_sha256"] = digest(raw)
    times = [finish - start for _, start, finish in samples]
    for index, name in enumerate(("first", "second")):
        group = [ns for i, ns in enumerate(times) if i % 200 // 100 == index]
        require(len(group) == COUNT // 2, "unexpected order mix")
        stats[name + "_service_ns"] = quantiles(group)
        stats[name + "_total_ns"] = sum(group)
    return stats


def compare(baseline, candidate, rounds):
    require(2 <= rounds <= 100 and rounds % 2 == 0, "use an even number of pairs from 2 to 100")
    binaries = {"baseline": baseline.resolve(), "candidate": candidate.resolve()}
    pins = {key: digest(path.read_bytes()) for key, path in binaries.items()}
    require(pins["baseline"] != pins["candidate"], "identical probes")
    earlier = baseline_info(binaries["baseline"], pins["baseline"])
    machine = host()
    scenario, rules = market()
    report = dict(schema="onemarket.sim.book-comparison.v1", label=LABEL, informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=machine, sha256=pins,
                  builds=dict(baseline=earlier, candidate=build_info(pins["candidate"], machine)),
                  date=scenario["business_date"], market=scenario["rule_set_id"],
                  pairs_per_case=rounds, trials=[])
    report["host"]["topology"] = "one single-threaded book per process, alternating paired runs"
    for mix, rate, burst in CASES:
        payload = (" ".join(map(str, [*rules, rate, burst, mix])) + "\n").encode()
        for pair in range(rounds):
            for key in (reversed(binaries) if pair % 2 else binaries):
                stats = run(binaries[key], pins[key], payload, rate, burst)
                report["trials"].append(dict(mix=mix, pair=pair + 1, binary=key, **stats))
    return report


def main():
    require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("baseline", type=Path, help="trusted local book-probe built before the change")
    parser.add_argument("--save-baseline", action="store_true",
                        help="save the current release probe and compiler metadata instead of comparing")
    parser.add_argument("--rounds", type=int, default=24)
    args = parser.parse_args()
    probe = CPP / "bench/book-probe"
    if args.save_baseline:
        save_baseline(probe, args.baseline)
        print("Saved", args.baseline, "and its .build.json metadata")
        return
    result = compare(args.baseline, probe, args.rounds)
    base = Path("build/bench")
    base.mkdir(exist_ok=True)
    output = Path(tempfile.mkdtemp(dir=base, prefix="book.")) / "report.json"
    output.write_text(json.dumps(result, sort_keys=True, separators=(",", ":")) + "\n")
    print("Verified", output)


if __name__ == "__main__":
    main()
