"""Traceability and evidence for the simulator. Never signs or releases artifacts."""
import csv
import io
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from policy import LABEL, PROFILE, ROOT, admit, digest, encode, identity, parse, read, require
from journey import GOLDEN, write
from campaign import BOUNDARIES

MATRIX = ROOT / "manifests/traceability.csv"
SPEC = ROOT / "docs/spec/onemarket-technical-handoff.md"
HOLDS = {"REQ-PROD-001": "BLOCKED", "REQ-SC-001": "STOP-LINE", "REQ-DR-001": "BLOCKED-STAKEHOLDER"}
SUITES = ("cpp", "go", "acceptance", "replica", "incident")
# A filtered CTest run renumbers its totals, so check coverage by name.
CPP_REQUIRED = {
    "common_environment_test", "common_envelope_test", "common_fixed_point_test", "common_hash_test",
    "common_json_test", "common_prng_test", "common_uuid_test", "common_fixed_point_property_test",
    "common_json_property_test", "common_prng_property_test", "common_text_property_test", "router_unit",
    "book_unit", "book_property", "exchange_recovery", "continuous_session", "md_unit", "md_replay",
    "load_probe", "md_load_probe",
}
# Pin the coverage of the two chaos tests referenced by the matrix. A test
# command, diagnostic or partial detection count is not a passing observation.
CPP_EVIDENCE = {
    "tests/chaos/simulator.py": ("exchange_recovery", "Verified independent journal decoding, bounded commits, "
                                 "segment rollover, 27 kills, corruption and negative cases"),
    "tests/chaos/market_data.py": ("md_replay", "Detected 105/105 loss intervals and 13 adjacent reorders"),
}
CPP_PASS = re.compile(r"^[ \t]*([1-9][0-9]*)/([1-9][0-9]*) Test +#([1-9][0-9]*): (\S+) +\.+"
                      r" +Passed +[0-9]+(?:\.[0-9]+)? sec$", re.MULTILINE)


def validate(rows, spec=None):
    ids = [r["requirement_id"] for r in rows]
    required = set(re.findall(r"`(REQ-[A-Z]+-[0-9]{3})`", SPEC.read_text() if spec is None else spec))
    required.update(f"RI-{i:02d}" for i in range(1, 11))
    require(set(ids) == required and len(ids) == len(required), "missing, duplicate or unknown requirement")
    for row in rows:
        key = row["requirement_id"]
        require(row["status"] == HOLDS.get(key, "REVIEW"), f"{key}: review boundary changed")
        require(all(row.values()) and row["suite"] in SUITES, f"{key}: incomplete verification")
        for column in ("test_path", "evidence"):
            path = (ROOT / row[column]).resolve()
            require(ROOT in path.parents and path.is_file(), f"{key}: missing {column}")
        if key == "REQ-SC-001":
            require((row["test_path"], row["evidence"]) ==
                    ("docs/incidents/STOPLINE-1.md", "docs/incidents/STOPLINE-2.md"),
                    "supply-chain trace must cover both service and tool holds")
        test = (ROOT / row["test_path"]).read_text()
        name = row["check"]
        require(name in test and ((row["suite"] == "incident") == (key == "REQ-SC-001")),
                f"{key}: test reference missing or invalid")
    return rows


def load(raw=None, spec=None):
    source = MATRIX.read_bytes() if raw is None else raw
    return validate(list(csv.DictReader(io.StringIO(source.decode("utf-8"), newline=""))), spec)


def inputs():
    # Bind the report to the bytes we actually parsed, even on a shared checkout.
    result = {}
    for path in (MATRIX, PROFILE, GOLDEN, SPEC):
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 8 << 20,
                f"invalid certification input {path.name}")
        result[path] = path.read_bytes()
    return result


def observed_journey(output, previous, golden):
    lines = [line for line in output.splitlines() if line.startswith("Verified ")]
    match = re.fullmatch(r"Verified (\{.+\}) in (build/mvp/journey\.[a-z0-9_]+)", lines[0]) if len(lines) == 1 else None
    require(match, "missing or ambiguous journey witness")
    directory = ROOT.joinpath(match[2])
    require(directory not in previous and directory.resolve() == directory, "reused or redirected journey")
    witness = read(directory / "verified.json")
    expected = dict(label=LABEL, seed=golden["seed"], journal_hash=golden["journal_hash"],
                    state_hash=identity(golden))
    require(encode(witness) == match[1].encode() == encode(expected), "journey witness mismatch")
    for name in ("first", "repeat"):
        state = directory.joinpath(name, "state.json")
        require(state.resolve() == state and identity(read(state)) == witness["state_hash"],
                "journey state differs from witness")
    return witness["state_hash"]


def restored_journal(directory, golden):
    # The campaign records the pre-restart sequence. Files on disk must
    # contain the complete restored journal and its final commit mark.
    journal = directory.joinpath("broker/journal")
    pins = golden["market"]["journal_files"]
    require(journal.resolve() == journal and journal.is_dir() and "durable.mark" in pins
            and {p.name for p in journal.iterdir()} == set(pins), f"{directory.name}: wrong recovery files")
    for filename, sha256 in pins.items():
        path = journal.joinpath(filename)
        require(not path.is_symlink() and path.is_file() and path.stat().st_size <= 8 << 20,
                f"{directory.name}: invalid recovery file {filename}")
        data = path.read_bytes()
        require(digest(data) == sha256, f"{directory.name}: recovery file mismatch: {filename}")
        if filename == "durable.mark":
            require(len(data) == 64 and int.from_bytes(data[16:24], "little") == golden["market"]["records"]
                    and data[24:56].hex() == golden["journal_hash"], f"{directory.name}: bad final mark")


def observed_crashes(output, previous, golden, journey_hash):
    records = golden["market"]["records"]
    lines = output.splitlines()
    expected = [f"{point} durable {seq} restored {records}" for point, _, seq in BOUNDARIES]
    require(lines[:-1] == expected, "missing or inconsistent crash boundaries")
    match = re.fullmatch(r"Verified crash campaign in (build/mvp/crash\.[a-z0-9_]+)", lines[-1])
    require(match, "missing crash campaign witness")
    directory = ROOT.joinpath(match[1])
    require(directory not in previous and directory.resolve() == directory, "reused or redirected crash campaign")
    crashes = [dict(kill=point, durable_record=seq, recovered_records=records,
                    journal_hash=golden["journal_hash"], state_hash=journey_hash) for point, _, seq in BOUNDARIES]
    witness = read(directory.joinpath("verified.json"))
    require(encode(witness) == encode(dict(label=LABEL, seed=golden["seed"], crashes=crashes)),
            "crash campaign witness mismatch")
    for name in ["reference", *(point for point, _, _ in BOUNDARIES)]:
        state = directory.joinpath(name, "state.json")
        require(state.resolve() == state and identity(read(state)) == journey_hash,
                f"{name}: crash state differs from journey")
        restored_journal(state.parent, golden)


def complete_suite(key, output):
    if not output.strip() or re.search(
            r"(?mi)^[ \t]*(?:--- SKIP:|SKIPPED:)|\.\.\. skipped |\*\*\*[ \t]*(?:Skipped|Not Run)|"
            r"\b[1-9][0-9]* skipped\b|\bskipped=[1-9]|Ran 0 tests|No tests were found", output):
        return False
    if key == "cpp":
        totals = re.findall(r"^100% tests passed(?:, 0 tests failed)? out of ([1-9][0-9]*)$", output, re.MULTILINE)
        passes = CPP_PASS.findall(output)
        names = {row[3] for row in passes}
        return (totals == [str(len(passes))] and len({row[2] for row in passes}) == len(passes)
                and CPP_REQUIRED <= names and len(names) == len(passes)
                and all(i == str(n) and count == totals[0] for n, (i, count, _, _) in enumerate(passes, 1)))
    if key == "go":
        return not re.search(r"\bno tests to run\b", output, re.IGNORECASE)
    if key in ("acceptance", "replica") or key.endswith("-controls"):
        # Some tests print between the verbose test name and its 'ok', or
        # flush buffered output after unittest writes the summary to stderr.
        parts = re.split(r"^Ran ", output, flags=re.MULTILINE)
        if len(parts) != 2:
            return False
        summary = re.match(r"([1-9][0-9]*) tests? in [0-9]+(?:\.[0-9]+)?s\n\nOK(?:\n|$)", parts[1])
        tests = re.findall(r"^test\w* \([^)\n]+\)", parts[0], re.MULTILINE)
        passed = re.findall(r"^(?:.* \.\.\. )?ok$", parts[0], re.MULTILINE)
        return bool(summary and summary[1] == str(len(tests)) and len(set(tests)) == len(tests) == len(passed))
    return True


def verify_check(row, output):
    name = re.escape(row["check"])
    suite = row["suite"]
    if suite == "incident":
        return "HELD"
    result = "LOCAL_ONLY" if row["requirement_id"] in HOLDS else "VERIFIED_SIM"
    if suite == "go":
        pattern = rf"^--- PASS: {name} \([0-9]+(?:\.[0-9]+)?s\)$"
    elif suite == "cpp":
        test, message = CPP_EVIDENCE.get(row["test_path"], ("", ""))
        observed = list(re.finditer(rf"^([1-9][0-9]*): {re.escape(message)}$", output, re.MULTILINE))
        passed = [m for m in CPP_PASS.finditer(output) if m[4] == test]
        require(row["check"] in message and len(observed) == len(passed) == 1
                and observed[0][1] == passed[0][3] and observed[0].end() < passed[0].start(),
                "missing or ambiguous CTest observation for " + row["requirement_id"])
        return result
    else:
        pattern = rf"^{name} \(.*\) \.\.\. ok$"
    require(re.search(pattern, output, re.MULTILINE), "missing passing evidence for " + row["requirement_id"])
    return result


def commands():
    python = sys.executable

    def controls(name):
        return [python, "-m", "unittest", "discover", "-v", "-s", "tools/scripts/tests", "-p", f"test_{name}.py"]

    return {
        "cpp": ["ctest", "--preset", "release", "--no-tests=error", "-V"],
        "go": [os.environ.get("GO", "go"), "test", "-count=1", "-v", "./..."],
        "acceptance": [python, "-m", "unittest", "discover", "-v", "-s", "tools/cert-harness"],
        "replica": [python, "-m", "unittest", "discover", "-v", "-s", "tools/recovery"],
        "inventory": [python, "tools/scripts/gen_backlog.py", "--check"],
        "contracts": ["bash", "tools/scripts/gen_contracts.sh"],
        "duplicate": ["bash", "tools/scripts/seed_synthetic.sh"],
        "sim": ["bash", "tools/scripts/run_sim.sh"],
        "broker": ["bash", "tools/scripts/run_oms.sh"],
        "feed": ["bash", "tools/scripts/run_feed.sh"],
        "warehouse": [python, "tests/integration/history.py"],
        "posttrade": ["bash", "tools/scripts/run_posttrade.sh"],
        "access": ["bash", "tools/scripts/run_access.sh"],
        "multi": [python, "tools/scripts/run_multi.py"],
        "continuous": [python, "tools/scripts/run_continuous.py"],
        "receipts": [python, "-B", "tools/scripts/check_receipts.py"],
        "durable": [python, "tools/scripts/bench_continuous.py", "--waves", "17", "--size", "512"],
        "scheduled": [python, "tools/scripts/bench_stream.py", "--waves", "12", "--size", "8",
                      "--rate", "800", "--burst", "4", "--depth", "2"],
        "plugin-controls": controls("grafana_plugin"),
        "image-controls": controls("image_scan"),
        "package-controls": controls("package_publication"),
        "tool-controls": controls("tool_replacements"),
        "native-controls": controls("secret_scan_native"),
        "kafka-controls": controls("kafka_roundtrip"),
        "postgres-controls": controls("postgres_roundtrip"),
        "review-controls": controls("review_images"),
        "kit-controls": controls("review_kit"),
        "services-controls": controls("services_roundtrip"),
        "journey": [python, "tools/cert-harness/journey.py"],
        "crashes": [python, "tools/cert-harness/campaign.py"],
        "load": [python, "tools/scripts/bench_local.py", "--seconds", "1", "--journal-runs", "1"],
    }


def certify():
    before = inputs()
    profile = admit(parse(before[PROFILE]))
    golden = parse(before[GOLDEN])
    require(golden["profile_hash"] == identity(profile) and type(golden["seed"]) is int
            and golden["seed"] == profile["master_seed"]
            and golden["label"] == LABEL, "reference journey does not match profile")
    rows = load(before[MATRIX], before[SPEC].decode("utf-8"))
    os.umask(0o077)
    base = ROOT / "build/certification"
    base.mkdir(exist_ok=True)
    run = Path(tempfile.mkdtemp(dir=base, prefix="sim."))
    print("Evidence in", run.relative_to(ROOT), flush=True)
    logs = {}
    observations = {}
    env = dict(os.environ, PYTHONPATH=str(ROOT / "build/md-python"), BENCH_RATE="200000")
    for key, cmd in commands().items():
        if key in ("journey", "crashes"):
            previous = set((ROOT / "build/mvp").glob("journey.*" if key == "journey" else "crash.*"))
        path = run / (key + ".log")
        with path.open("xb") as stream:
            p = subprocess.run(cmd, cwd=ROOT, env=env, stdout=stream, stderr=subprocess.STDOUT, timeout=420)
        raw = path.read_bytes()
        data = raw.decode("utf-8")
        require(p.returncode == 0 and complete_suite(key, data),
                f"incomplete {key} suite, see {path.relative_to(ROOT)}")
        for row in rows:
            if row["suite"] == key:
                row["result"] = verify_check(row, data)
        if key in ("journey", "crashes"):
            observations[key] = (data, previous)
        logs[key] = dict(file=path.name, sha256=digest(raw))
        print("Verified", key, flush=True)
    for row in rows:
        if row["suite"] == "incident":
            row["result"] = verify_check(row, "")
        require("result" in row, "missing execution")
    require("journey" in observations, "journey suite did not run")
    witness = observed_journey(*observations["journey"], golden)
    require("crashes" in observations, "crash campaign did not run")
    observed_crashes(*observations["crashes"], golden, witness)
    for log in logs.values():
        require(digest(run.joinpath(log["file"]).read_bytes()) == log["sha256"], "suite log changed during run")
    require(before == inputs(), "certification inputs changed during run")
    write(run / "report.json", dict(schema="onemarket.sim.certification.v1", label=LABEL,
          release_authorized=False, matrix_hash=digest(before[MATRIX]), checks=rows,
          evidence=logs, journey_hash=witness))
    print("Verified offline fixture suite and", len(rows), "traceability rows in", run.relative_to(ROOT))


if __name__ == "__main__":
    if sys.argv[1:] == ["--run"]:
        certify()
    elif not sys.argv[1:]:
        admit(read(PROFILE))
        entries = load()
        print("Traceability links validated:", len(entries), "rows. No acceptance inferred.")
    else:
        sys.exit("usage: matrix.py [--run]")
