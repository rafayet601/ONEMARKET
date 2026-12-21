"""Real embedded ClickHouse persistence, ordered replay and tamper test."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/replayctl"))
import replayctl as ctl
from chdb.session import Session


def verify(folder):
    script = ROOT / "tests/fixtures/sim/session.json"
    journal = folder / "journal"
    archive = folder / "history"
    subprocess.check_output([ctl.BIN / "exchange_sim/exchange-sim", "run", script, ctl.PACK, journal])
    pin = ctl.capture(journal, archive, True)
    if pin != ctl.digest((ROOT / "tests/fixtures/md/expected.json").read_bytes()):
        raise AssertionError("unexpected manifest")
    expected = ctl.replay(archive, pin, "sim-analyst")
    database = archive / "warehouse"
    with Session(str(database)) as db:
        totals = db.query("SELECT count(), uniqExact(source_seq), countIf(kind='TRADE'), "
                          "sumIf(qty_units, kind='TRADE') FROM synthetic_ticks", "CSV").bytes()
        if totals.strip() != b"14,14,5,140":
            raise AssertionError(totals)
    # Reopen from another process after removing the file fallback from view.
    (archive / "ticks.ndjson").rename(folder / "saved.ndjson")
    args = [sys.executable, ctl.__file__, "replay", archive, pin, "sim-analyst", "--clickhouse"]
    for flags in ([], ["--recover"]):
        if json.loads(subprocess.check_output(args + flags)) != expected:
            raise AssertionError("ClickHouse diverged")
    with Session(str(database)) as db:
        db.query("INSERT INTO synthetic_ticks (raw) SELECT raw FROM synthetic_ticks WHERE source_seq=1")
    result = subprocess.run(args, capture_output=True)
    if result.returncode != 1 or result.stdout or b"warehouse mismatch" not in result.stderr:
        raise AssertionError(result)
    # The broker batch ends with all open remainders canceled. Its replay
    # must have exactly one fill and no resting depth.
    batch = folder / "batch"
    batch.mkdir()
    subprocess.check_output([ROOT / "build/tools/omsrun", script.with_name("batch.json"), batch], cwd=ROOT)
    pin = ctl.capture(batch / "journal", batch / "history", True)
    final = ctl.replay(batch / "history", pin, "sim-analyst", recover=True, clickhouse=True)
    book = final["book"]
    if book["trades"] != 1 or book["executed_units"] != 60 or book["asks"] or book["bids"]:
        raise AssertionError("broker journal differs from feed")
    print("Embedded ClickHouse verified full replay, snapshot suffix and duplicate-row refusal")


with tempfile.TemporaryDirectory() as tmp:
    verify(Path(tmp))
