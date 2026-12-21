"""Crash the fault-only exchange between real OMS dispatch and downstream replay."""
import os
from pathlib import Path
import shutil
import signal
import struct
import subprocess
import tempfile

from journey import GOLDEN, PACK, compare, execute, files, write
from policy import BIN, LABEL, PROFILE, ROOT, admit, environment, identity, read, require

# The first two commands produce a fill ending at 6. The actual broker
# group bound also flushes at snapshots 27 and 51. Verify the prior durable
# record rather than treating every preallocated byte as accepted.
BOUNDARIES = (
    ("before-sync-6", 2, 1),
    ("after-sync-6", 2, 1),
    ("after-mark-6", 2, 6),
    ("before-sync-27", 64, 1),
    ("after-mark-27", 64, 27),
    ("after-mark-51", 64, 51),
)


def interrupt(original, target, point, groups, expected):
    session = target / "broker"
    session.mkdir()
    # Restore only the durable pre-dispatch prefix. Do not copy the result,
    # the journal or any post-trade files from the reference.
    for name in ("intent.json", "receipts.json", "orders.json", "dispatched"):
        shutil.copyfile(original / "broker" / name, session / name)
    journal = session / "journal"
    env = environment("sim-broker", "broker")
    env["SIM_TEST_CRASH"] = point
    killed = subprocess.run([BIN / "sim-fault-test", "run", session / "orders.json", PACK, journal,
                             "--events", f"--commit-groups={groups}"], capture_output=True, env=env, timeout=30)
    require(killed.returncode == -signal.SIGKILL and not killed.stdout
            and not (session / "result.json").exists(), "exchange escaped the crash boundary")
    mark = (journal / "durable.mark").read_bytes()
    require(len(mark) == 64 and struct.unpack_from("<Q", mark, 16)[0] == expected,
            "wrong pre-restart commit mark")


def main():
    profile = admit(read(PROFILE))
    os.umask(0o077)
    base = ROOT / "build/mvp"
    base.mkdir(exist_ok=True)
    root = Path(tempfile.mkdtemp(dir=base, prefix="crash."))
    reference = root / "reference"
    seed = profile["master_seed"]
    expected = execute(reference, profile, seed)
    compare(expected, read(GOLDEN))
    results = []
    for point, groups, seq in BOUNDARIES:
        def prepare(target):
            interrupt(reference, target, point, groups, seq)

        directory = root / point
        recovered = execute(directory, profile, seed, prepare)
        compare(expected, recovered)
        for subdir in ("broker", "broker/journal", "vault", "series"):
            require(files(reference / subdir) == files(directory / subdir), "different recovery files")
        for file in ("settlement.json", "history/ticks.ndjson", "history/manifest.json"):
            require((directory / file).read_bytes() == (reference / file).read_bytes(), "different recovery data")
        results.append(dict(kill=point, durable_record=seq, recovered_records=recovered["market"]["records"],
                            journal_hash=recovered["journal_hash"], state_hash=identity(recovered)))
        print(point, "durable", seq, "restored", results[-1]["recovered_records"], flush=True)
    write(root / "verified.json", dict(label=LABEL, seed=seed, crashes=results))
    print("Verified crash campaign in", root.relative_to(ROOT))


if __name__ == "__main__":
    main()
