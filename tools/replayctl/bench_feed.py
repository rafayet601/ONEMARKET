"""Compare Python replay staging on two verified, deterministic SIM archives."""
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import tracemalloc

if __package__:
    from . import replayctl as ctl, subscribers
else:
    import replayctl as ctl
    import subscribers

ENGINE = ctl.BIN / "exchange_sim/exchange-sim"
READER = ctl.BIN / "md_reconstructor/md-reconstructor"
USER = "sim-analyst"


def fixture(count):
    """Repeat two partial fills and two cancels. Each cycle ends flat."""
    ctl.require(type(count) is int and 8 <= count <= 4096 and count % 8 == 0, "invalid command count")
    script = json.loads((ctl.ROOT / "tests/fixtures/sim/session.json").read_bytes())
    commands = []
    for i in range(1, count+1, 8):
        for target, action, px, qty in (
                (i, "BUY", 995, 100), (i, "REPLACE", 1000, 100),
                (i+2, "SELL", 1000, 60), (i, "CANCEL", 0, 0),
                (i+4, "SELL", 1020, 100), (i+4, "REPLACE", 1005, 100),
                (i+6, "BUY", 1005, 40), (i+4, "CANCEL", 0, 0)):
            commands.append(dict(command_id=len(commands)+1, order_id=target, action=action,
                                 price_ticks=px, qty_units=qty))
    return ctl.canonical(dict(script, commands=commands))


def peak(fn):
    tracemalloc.start()
    try:
        fn()
        return tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()


def run(directory, count):
    ctl.require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    directory.mkdir(mode=0o700)
    session = directory / "session.json"
    session.write_bytes(fixture(count))
    journal, archive = directory / "journal", directory / "history"
    subprocess.run([ENGINE, "run", session, ctl.PACK, journal, "--commit-groups=32"],
                   check=True, stdout=subprocess.DEVNULL, timeout=120)
    pin = ctl.capture(journal, archive, False)
    meta = ctl.read_manifest(archive, pin, USER)
    cycles = count // 8
    full = ctl.replay(archive, pin, USER)
    b = full["book"]
    ctl.require(b["trades"] == 2*cycles and b["executed_units"] == 100*cycles
                and not b["bids"] and not b["asks"] and b["closed"] is True
                and meta["ticks"] == 10*cycles+1 and full["live_valid"] is False, "generated session mismatch")

    size = (archive / "ticks.ndjson").stat().st_size

    def materialized():
        # Comparison only. Reproduce the prior byte buffer, line list and join.
        raw = (archive / "ticks.ndjson").read_bytes()
        ctl.require(ctl.digest(raw) == meta["history_hash"], "baseline digest mismatch")
        lines = raw.splitlines(keepends=True)
        ctl.require(len(lines) == meta["ticks"] and b"".join(lines) == raw, "corrupt baseline")

    def streamed():
        with ctl.verified_history(archive, meta) as stream:
            ctl.require(stream.seek(0, os.SEEK_END) == size, "wrong verified byte count")

    before = peak(materialized)
    after = peak(streamed)
    trial = subscribers.exercise(archive, pin, USER, capacity=32)
    ctl.require(trial["primary_hash"] == trial["recovered_hash"] == full["state_hash"]
                and trial["missing"] == 33 and trial["refused"] == meta["ticks"]-32, "wrong queue result")
    return dict(commands=count, history_bytes=size, history_hash=meta["history_hash"], trades=b["trades"],
                executed_units=b["executed_units"], materialized_peak_bytes=before,
                streamed_peak_bytes=after, subscribers=trial)


def main():
    ctl.require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    parent = ctl.ROOT / "build/md"
    parent.mkdir(exist_ok=True, parents=True)
    folder = Path(tempfile.mkdtemp(prefix="subscribers.", dir=parent))
    print("Feed exercise in", folder, flush=True)
    def pins():
        return {p.name: ctl.digest(p.read_bytes()) for p in (ENGINE, READER)}
    binary = pins()
    samples = [run(folder.joinpath(str(n)), n) for n in (256, 4096)]
    ctl.require(binary == pins(), "workers changed during measurement")
    report = dict(schema="onemarket.sim.feed-staging.v1", informational=True, label=ctl.LABEL,
                  environment="SIM", host=dict(system=platform.system(), arch=platform.machine(),
                  python=platform.python_version()), binaries=binary, samples=samples,
                  method="Peak Python allocations during verified file staging only. No C++ memory, disk, "
                         "warehouse or capture costs. Separate primary and recovery wall times from local pipes.")
    (folder / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    for sample in samples:
        print(sample["commands"], "commands", sample["subscribers"]["offered"], "ticks",
              sample["materialized_peak_bytes"], "materialized bytes", sample["streamed_peak_bytes"], "streamed bytes")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        sys.exit(f"feed exercise refused: {error}")
