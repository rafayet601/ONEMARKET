"""Pair trusted local OMS test binaries on the six open-loop SIM schedules."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

from assess_scale import CPP, FIX, LABEL, digest, host, quantiles, read, require
from bench_pipeline import summary


# Rate, burst, unique routes. TestOpenLoopRisk checks decisions and reconciles
# each session before printing its raw timestamp triples.
CASES = {
    "oms_risk": (20_000, 1, 2000),
    "oms_warm": (20_000, 1, 2000),
    "opening_burst": (20_000, 50, 2000),
    "risk_reject": (100_000, 1, 0),
    "reconnect_retry": (100_000, 1, 1),
    "risk_outage": (100_000, 1, 0),
}
COUNT = 2000


def median(values):
    # The pair count is even. Round down to integer nanoseconds.
    ordered = sorted(values)
    half = len(ordered) // 2
    return (ordered[half - 1] + ordered[half]) // 2


def parse(raw):
    lines = raw.decode().splitlines()
    require(len(lines) == len(CASES) + 3 and lines[0] == "=== RUN   TestOpenLoopRisk"
            and re.fullmatch(r"--- PASS: TestOpenLoopRisk \(\d+\.\d+s\)", lines[-2])
            and lines[-1] == "PASS", "incomplete risk test")
    profiles = {}
    for name, line in zip(CASES, lines[1:-2]):
        rate, burst, routed = CASES[name]
        header = f"SAMPLES {name} {rate} {burst} {routed} "
        require(line.startswith(header), f"wrong risk profile, schedule or route count for {name}")
        setup, data = line[len(header):].split(" ", 1)
        require(setup.isdecimal() and (int(setup) > 0) == (name == "oms_warm"), "invalid risk warmup")
        rows = json.loads(data)
        require(isinstance(rows, list) and all(isinstance(row, list) and len(row) == 3
                and all(type(v) is int for v in row) for row in rows), "invalid risk timestamps")
        stats = summary(name, rows, COUNT, rate, burst)
        if "p99_objective_ns" in stats:
            stats["responses_over_objective"] = sum(
                finish - due > stats["p99_objective_ns"] for due, _, finish in rows)
        if name == "reconnect_retry":
            # Only the first call routes. Preserve the full schedule above,
            # including the time duplicates queue behind the initial order.
            stats["first_route_service_ns"] = rows[0][2] - rows[0][1]
            stats["duplicate_service_ns"] = quantiles(finish - start for _, start, finish in rows[1:])
        stats.update(warmup_ns=int(setup), routed=routed, refused=COUNT if not routed else 0,
                     duplicate_replies=COUNT - routed if name == "reconnect_retry" else 0)
        profiles[name] = stats
    return profiles


def machine_info(binaries):
    machine = host()
    machine["topology"] = "one Go test process at a time, private C++ risk worker on routed decisions"
    commands = read(CPP.parent / "compile_commands.json")
    driver, = [c["command"] for c in commands if c["file"].endswith("/risk_gateway/main.cpp")]
    machine["compile_command"] = driver.replace(str(Path.cwd()), ".")
    builds = {}
    for key, path in binaries.items():
        text = subprocess.check_output([os.getenv("GO", "go"), "version", "-m", path], text=True)
        lines = text.splitlines()
        require("\tpath\tonemarket/go/oms.test" in lines, "expected go test -c ./go/oms")
        settings = [s.removeprefix("\tbuild\t") for s in lines if s.startswith("\tbuild\t")
                    and not s.startswith("\tbuild\tvcs")]
        builds[key] = dict(version=lines[0].rsplit(": ", 1)[-1], settings=settings)
    require(builds["baseline"] == builds["candidate"], "Go toolchain or build settings differ")
    machine["go"] = builds["baseline"]
    return machine


def compare(baseline, candidate, pairs, folder):
    require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    require(6 <= pairs <= 100 and pairs % 2 == 0, "use an even number of pairs from 6 to 100")
    binaries = {"baseline": baseline.resolve(), "candidate": candidate.resolve()}
    inputs = dict(binaries, worker=CPP / "risk_gateway/risk-gateway", batch=FIX / "sim/batch.json")

    def fingerprints():
        return {name: digest(path.read_bytes()) for name, path in inputs.items()}

    pins = fingerprints()
    require(pins["baseline"] != pins["candidate"], "identical probes")
    report = dict(schema="onemarket.sim.risk-comparison.v1", label=LABEL, informational=True,
                  timestamp=datetime.now(timezone.utc).isoformat(), host=machine_info(binaries),
                  sha256=pins, pairs=pairs, trials=[], paired_p99_ns={})
    for i in range(pairs):
        for key in (reversed(binaries) if i % 2 else binaries):
            require(fingerprints() == pins, "risk inputs changed before execution")
            raw = subprocess.check_output([binaries[key], "-test.v", "-test.run", "^TestOpenLoopRisk$"],
                                          cwd="go/oms", timeout=90,
                                          env=dict(os.environ, ONEMARKET_ENV="SIM", ONEMARKET_PROBE="samples"))
            require(fingerprints() == pins, "risk inputs changed during execution")
            profiles = parse(raw)
            log = folder / f"{i + 1:03}-{key}.log"
            with log.open("xb") as out:
                out.write(raw)
            report["trials"].append(dict(pair=i + 1, binary=key, log=log.name, sha256=digest(raw),
                                         profiles=profiles))
    for name in CASES:
        metrics = report["paired_p99_ns"][name] = {}
        for metric in ("service_ns", "response_ns"):
            values = {key: [row["profiles"][name][metric]["p99"] for row in report["trials"]
                            if row["binary"] == key] for key in binaries}
            changes = [b - a for a, b in zip(values["baseline"], values["candidate"])]
            metrics[metric] = dict(baseline_median=median(values["baseline"]),
                                   candidate_median=median(values["candidate"]),
                                   median_paired_delta=median(changes),
                                   candidate_lower_pairs=sum(x < 0 for x in changes))
    for trial in report["trials"]:
        log = folder.joinpath(trial["log"])
        require(not log.is_symlink() and digest(log.read_bytes()) == trial["sha256"],
                "risk log changed during comparison")
    return report


def main():
    require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("baseline", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--pairs", type=int, default=6)
    args = parser.parse_args()
    base = Path("build/bench")
    require(base.resolve() == base.absolute(), "redirected risk comparison directory")
    base.mkdir(parents=True, exist_ok=True)
    folder = Path(tempfile.mkdtemp(dir=base, prefix="risk-pairs."))
    result = compare(args.baseline, args.candidate, args.pairs, folder)
    output = folder / "report.json"
    with output.open("x") as out:
        print(json.dumps(result, sort_keys=True, separators=(",", ":")), file=out)
    print("Verified", output)


if __name__ == "__main__":
    main()
