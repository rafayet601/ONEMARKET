"""Internal SYNTHETIC_REFERENCE archive writer and historical reader."""
import argparse
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
PACK = ROOT / "tests/fixtures/sim/syn-book.r1.json"
GRANT = ROOT / "tests/fixtures/md/entitlements.json"
SQL = ROOT / "db/clickhouse/migrations/0001_synthetic_ticks.sql"
BIN = ROOT / "build/release/cpp"
LABEL = "SYNTHETIC_REFERENCE"
MAX_HISTORY = 16 << 20
# Match the finite stream and getline buffer of cpp/md_reconstructor.
MAX_TICKS = 4096 * 3 + 1
MAX_LINE = 2048  # includes LF
UUID7 = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}")
CLOCK = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{9}Z")


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def authorize(principal, scope):
    # Trusted local test identity only. The caller cannot supply a grant file.
    path = ROOT / "tests/fixtures/mvp/entitlement.json" if principal == "sim-mvp-audit" else GRANT
    grant = json.loads(path.read_bytes())
    require(grant == dict(label=LABEL, principal=principal, permission="INTERNAL_REPLAY",
                          instrument_id=scope["instrument_id"], business_date=scope["business_date"],
                          rule_set_id=scope["rule_set_id"]) and scope["label"] == LABEL,
            "replay access denied")


@contextmanager
def _archive_file(path, limit):
    # Check the descriptor used for reading. Never follow an archive or
    # member symlink, or block on a FIFO in place of a regular file.
    try:
        parent = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
        finally:
            os.close(parent)
    except OSError as exc:
        raise ValueError(f"missing or unsafe {path.name}") from exc
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_size <= limit, f"invalid or oversized {path.name}")
        with os.fdopen(fd, "rb", closefd=False) as stream:
            yield stream
    finally:
        os.close(fd)


def checked_file(path, pin, limit):
    with _archive_file(path, limit) as stream:
        data = stream.read(limit + 1)
    require(len(data) <= limit and digest(data) == pin, f"changed {path.name}")
    return data


def publish(path, data):
    with path.open("xb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def reconstruct(ticks, mode, *extra):
    source = dict(input=ticks) if isinstance(ticks, bytes) else dict(stdin=ticks)
    raw = subprocess.check_output([BIN / "md_reconstructor/md-reconstructor", PACK, mode, *extra],
                                  **source)
    return raw.removesuffix(b"\n")


def warehouse(path, ticks=None):
    # The embedded engine needs neither a server nor a Docker image.
    from chdb.session import Session
    require("?" not in str(path.resolve()) and not path.is_symlink(), "invalid warehouse path")
    if ticks is None:
        require(path.is_dir(), "missing warehouse")
    with Session(str(path.resolve())) as db:
        if ticks is not None:
            db.query(SQL.read_text())
            lines = ticks.splitlines()
            for i in range(0, len(lines), 100):
                values = ",".join(f"(unhex('{line.hex()}'))" for line in lines[i:i+100])
                db.query("INSERT INTO synthetic_ticks (raw) VALUES " + values)
        return db.query("SELECT raw FROM synthetic_ticks ORDER BY source_seq LIMIT 12290",
                        "TabSeparatedRaw").bytes()


def verify_prints(ticks, events):
    # Equal aggregate volumes can conceal a changed price or swapped fills.
    def identity(event):
        p = event["payload"]
        return (event["business_date"], event["rule_set_id"], event["occurred_at"],
                event["correlation_id"], p["instrument_id"], p["price_ticks"], p["qty_units"])

    prints = [identity(e) for e in ticks if e["payload"]["kind"] == "TRADE"]
    fills = [identity(e) for e in events if e["schema"] == "onemarket.trade.executed.v1"]
    require(prints == fills, "ordered trade evidence differs from exchange")


def capture(journal, directory, clickhouse):
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    sim = [BIN / "exchange_sim/exchange-sim", "replay", "-", PACK, journal]
    ticks = subprocess.check_output([*sim, "--feed"])
    require(len(ticks) <= MAX_HISTORY, "oversized stream")
    state = reconstruct(ticks, "replay")
    book = json.loads(state)
    # Compare the aggregate projection with the actual order-level result.
    exchange = json.loads(subprocess.check_output([*sim, "--events"]))
    for side in ("bids", "asks"):
        levels = {}
        for order in exchange["state"]["orders"]:
            if order["buy"] == (side == "bids") and order["qty_units"]:
                p = order["price_ticks"]
                levels[p] = levels.get(p, 0) + order["qty_units"]
        expected = [dict(price_ticks=p, qty_units=levels[p]) for p in sorted(levels, reverse=side == "bids")]
        require(book[side] == expected, "depth differs from exchange")
    for key in ("trades", "executed_units"):
        require(book[key] == exchange[key], "trade totals differ from exchange")
    lines = ticks.splitlines(keepends=True)
    verify_prints(map(json.loads, lines), exchange["events"])
    cut = len(lines) // 2
    snapshot = reconstruct(b"".join(lines[:cut]), "checkpoint") if cut else b""
    manifest = {key: book[key] for key in ("label", "business_date", "rule_set_id", "instrument_id", "source")}
    manifest.update(schema="onemarket.md.archive.v1", journal_hash=exchange["journal_hash"],
                    history_hash=digest(ticks), state_hash=digest(state), ticks=len(lines),
                    snapshot_seq=cut, snapshot_hash=digest(snapshot))
    # Reserving a fresh directory fences concurrent writers. The manifest
    # is published last. An interrupted capture is never reused.
    directory.mkdir(mode=0o700)
    sync_directory(directory.parent)
    publish(directory / "ticks.ndjson", ticks)
    if cut:
        publish(directory / "snapshot.json", snapshot)
    if clickhouse:
        require(warehouse(directory / "warehouse", ticks) == ticks, "warehouse mismatch")
    sync_directory(directory)
    raw = canonical(manifest)
    publish(directory / "manifest.json", raw)
    sync_directory(directory)
    return digest(raw)


def _document(raw):
    def invalid_number(_):
        raise ValueError("integer fields required")

    try:
        value = json.loads(raw, parse_float=invalid_number, parse_constant=invalid_number)
        require(isinstance(value, dict) and canonical(value) == raw, "noncanonical archive document")
    except RecursionError as exc:
        raise ValueError("invalid archive nesting") from exc
    return value


def read_manifest(directory, pin, principal):
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    meta = _document(checked_file(directory / "manifest.json", pin, 4096))
    hashes = {"history_hash", "state_hash", "journal_hash", "snapshot_hash"}
    fields = {"schema", "source", "instrument_id", "label", "business_date", "rule_set_id", "ticks", "snapshot_seq"}
    require(meta.keys() == fields | hashes and meta["schema"] == "onemarket.md.archive.v1", "unknown archive")
    require(all(isinstance(meta[k], str) and re.fullmatch("[a-f0-9]{64}", meta[k]) for k in hashes)
            and isinstance(meta["source"], str) and re.fullmatch("md-[a-f0-9]{60}", meta["source"]),
            "invalid archive identity")
    count, cut = meta["ticks"], meta["snapshot_seq"]
    require(type(count) is int and 1 <= count <= MAX_TICKS and type(cut) is int and 0 <= cut < count
            and (cut > 0 or meta["snapshot_hash"] == digest(b"")), "invalid archive bounds")
    authorize(principal, meta)
    return meta


def _check_tick(line, meta, seq, previous, rules):
    # Also check envelopes outside the requested slice. The C++ reader
    # applies the book transitions for the selected records.
    tick = _document(line[:-1])
    payload = tick.get("payload")
    clock = tick.get("occurred_at")
    require(len(tick) == 9 and tick.get("schema") == "onemarket.md.tick.v1"
            and type(tick.get("source_seq")) is int and tick["source_seq"] == seq
            and all(tick.get(k) == meta[k] for k in ("source", "rule_set_id", "business_date"))
            and all(isinstance(tick.get(k), str) and UUID7.fullmatch(tick[k]) for k in ("event_id", "correlation_id"))
            and isinstance(clock, str) and CLOCK.fullmatch(clock) and clock[:10] == meta["business_date"]
            and clock >= previous and isinstance(payload, dict) and len(payload) == 6
            and payload.get("instrument_id") == meta["instrument_id"] and payload.get("label") == LABEL,
            "invalid tick envelope or sequence")
    kind, side = payload.get("kind"), payload.get("side")
    price, qty = payload.get("price_ticks"), payload.get("qty_units")
    require(type(price) is int and type(qty) is int, "invalid tick values")
    if seq == meta["ticks"]:
        require((kind, side, price, qty) == ("CLOSE", "NONE", 0, 0), "missing or invalid CLOSE")
    else:
        require(kind in ("ADD", "REMOVE", "TRADE") and side in ("BID", "ASK")
                and rules["min_price_ticks"] <= price <= rules["max_price_ticks"] and price % rules["tick"] == 0
                and 0 < qty <= rules["max_qty_units"] and qty % rules["lot"] == 0, "invalid depth tick")
    return clock


@contextmanager
def verified_history(directory, meta, *, after=0, through=None):
    """Yield (after, through] from a read_manifest result only after checking every line."""
    end = meta["ticks"] if through is None else through
    require(type(after) is int and type(end) is int and 0 <= after < end <= meta["ticks"] <= MAX_TICKS,
            "invalid replay position")
    pack = json.loads(PACK.read_bytes())
    require("sha256:" + digest(canonical(pack)) == meta["rule_set_id"], "rule pack mismatch")
    history = hashlib.sha256()
    total = count = 0
    clock = ""
    # Keep only one capped record in memory. The private, seekable copy
    # remains stable if the archive is changed before the reader starts.
    with tempfile.TemporaryFile() as selected:
        with _archive_file(directory / "ticks.ndjson", MAX_HISTORY) as source:
            while line := source.readline(MAX_LINE + 1):
                total += len(line)
                count += 1
                require(total <= MAX_HISTORY and count <= meta["ticks"], "oversized history or wrong tick count")
                require(len(line) <= MAX_LINE and line.endswith(b"\n"), "oversized or truncated tick")
                clock = _check_tick(line, meta, count, clock, pack["rules"])
                history.update(line)
                if after < count <= end:
                    selected.write(line)
        require(count == meta["ticks"], "wrong tick count")
        require(history.hexdigest() == meta["history_hash"], "changed ticks.ndjson")
        selected.seek(0)
        yield selected


def replay(directory, pin, principal, recover=False, clickhouse=False, at=None):
    meta = read_manifest(directory, pin, principal)
    end = meta["ticks"] if at is None else at
    require(type(end) is int and 1 <= end <= meta["ticks"] and not (recover and at is not None),
            "invalid replay position")
    cut = meta["snapshot_seq"] if recover else 0
    if clickhouse:
        ticks = warehouse(directory / "warehouse")
        require(len(ticks) <= MAX_HISTORY and digest(ticks) == meta["history_hash"], "warehouse mismatch")
        lines = ticks.splitlines(keepends=True)
        require(len(lines) == meta["ticks"], "wrong tick count")
        source = nullcontext(b"".join(lines[cut:end]))
    else:
        source = verified_history(directory, meta, after=cut, through=end)
    with source as selected:
        if cut:
            # The CLI accepts a path. Give it a private copy of exactly
            # what was verified, and the same pin to check independently.
            with tempfile.NamedTemporaryFile() as snapshot:
                snapshot.write(checked_file(directory / "snapshot.json", meta["snapshot_hash"], 1 << 20))
                snapshot.flush()
                state = reconstruct(selected, "recover", snapshot.name, meta["snapshot_hash"])
        else:
            state = reconstruct(selected, "replay" if end == meta["ticks"] else "checkpoint")
    if end == meta["ticks"]:
        require(digest(state) == meta["state_hash"], "state mismatch")
    book = json.loads(state)
    authorize(principal, book)
    require(book["source"] == meta["source"] and book["last_local_seq"] == end, "stream mismatch")
    return dict(book=book, state_hash=digest(state), live_valid=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    writer = actions.add_parser("capture")
    writer.add_argument("journal", type=Path)
    reader = actions.add_parser("replay")
    for action in (reader, writer):
        action.add_argument("directory", type=Path)
        action.add_argument("--clickhouse", action="store_true")
    reader.add_argument("pin", help="independently retained SHA-256 of manifest.json")
    reader.add_argument("principal")
    mode = reader.add_mutually_exclusive_group()
    mode.add_argument("--recover", action="store_true")
    mode.add_argument("--at", type=int, help="replay through this source sequence")
    args = parser.parse_args()
    if args.action == "capture":
        print(capture(args.journal, args.directory, args.clickhouse))
    else:
        print(json.dumps(replay(args.directory, args.pin, args.principal, args.recover,
                                args.clickhouse, args.at), sort_keys=True, indent=2))


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, ImportError, subprocess.CalledProcessError) as exc:
        sys.exit(f"replayctl refused: {exc}")
