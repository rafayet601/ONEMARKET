"""Two-site recovery drill for sealed synthetic M1 journals on a single host."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager

PROJECT = Path(__file__).resolve().parents[2]
SIM = PROJECT / "build/release/cpp/exchange_sim/exchange-sim"
PACK = PROJECT / "tests/fixtures/sim/syn-book.r1.json"
LABEL = "SYNTHETIC_REFERENCE"
OTHER = {"primary": "standby", "standby": "primary"}
MAX_BYTES = 128 << 20
MAX_SYMBOLS = 64


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def encode(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


@contextmanager
def directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        yield fd
    finally:
        os.close(fd)


def sync_dir(path):
    with directory(path) as fd:
        os.fsync(fd)


def create_file(path, data):
    with path.open("xb") as handle:
        handle.write(data)
        handle.flush()
        if sys.platform == "darwin":
            fcntl.fcntl(handle, fcntl.F_FULLFSYNC)
        else:
            os.fsync(handle.fileno())


def read_file(path, limit):
    info = path.lstat()
    require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1 and info.st_size <= limit,
            "invalid file or size")
    with path.open("rb") as f:
        data = f.read(limit + 1)
    require(len(data) == info.st_size, "file size changed")
    return data


def write_witness(root, receipt):
    with tempfile.TemporaryDirectory(dir=root, prefix=".control-") as temp:
        pending = Path(temp) / "pending"
        create_file(pending, encode(dict(receipt=receipt, sha256=digest(encode(receipt)))))
        os.replace(pending, root / "witness.json")
        sync_dir(root)


def read_witness(root):
    data = read_file(root / "witness.json", 1024)
    witness = json.loads(data)
    head = witness["receipt"]
    require(data == encode(dict(receipt=head, sha256=digest(encode(head)))) and
            set(head) == {"label", "writer", "term", "generation", "pin"} and
            head["label"] == LABEL and type(head["term"]) is int and head["term"] >= 1 and
            head["writer"] == ("primary" if head["term"] % 2 else "standby") and
            type(head["generation"]) is int and head["generation"] >= 0 and
            (re.fullmatch("[0-9a-f]{64}", head["pin"]) if head["generation"]
             else head["pin"] is None and head["term"] == 1), "invalid witness")
    return head


def journal_files(path):
    require(stat.S_ISDIR(path.lstat().st_mode), "invalid journal directory")
    for file in path.iterdir():
        if re.fullmatch(r"[0-9]{16}\.journal", file.name):
            limit = 65536
        elif re.fullmatch(r"snap-[0-9]{20}\.omsnap", file.name):
            limit = 2 << 20
        else:
            require(file.name == "durable.mark", "unexpected entry in sealed journal")
            limit = 64
        yield file.name, read_file(file, limit)


def examine(sources, generation, wanted=None, copy_to=None):
    """Pin all files and replay outputs. Optional copy stays private until reverified."""
    require(1 <= len(sources) <= MAX_SYMBOLS, "invalid instrument count")
    symbols = {}
    date = None
    total = 0
    events = None
    for symbol, path in sorted(sources.items()):
        require(re.fullmatch("[1-9][0-9]{0,18}", symbol), "invalid instrument ID")
        hashes = {}
        if copy_to:
            (copy_to / symbol).mkdir()
        for name, data in journal_files(path):
            total += len(data)
            require(total <= MAX_BYTES and len(hashes) < 2051, "oversized bundle")
            hashes[name] = digest(data)
            if copy_to:
                create_file(copy_to / symbol / name, data)
        if copy_to:
            sync_dir(copy_to / symbol)
        args = [SIM, "replay", "-", PACK, path]
        if symbol == wanted:
            args.append("--events")
        result = subprocess.run(args, capture_output=True, timeout=60, check=True)
        require(not result.stderr, "journal replay warning")
        report = json.loads(result.stdout)
        # Read the routing identity only after M1 has verified the complete journal.
        segment = read_file(path / "0000000000000000.journal", 65536)
        length = int.from_bytes(segment[128:132], "little")
        genesis = json.loads(segment[160:160 + length])
        require(report["label"] == LABEL and symbol == str(genesis["service"]["instrument_id"]),
                "instrument or label mismatch")
        date = date or genesis["business_date"]
        require(date == genesis["business_date"], "mixed business dates")
        symbols[symbol] = dict(files=hashes, journal_hash=report["journal_hash"],
                               state_hash=report["state_hash"])
        if symbol == wanted:
            events = result.stdout
    require(wanted is None or events, "instrument absent")
    bundle = dict(schema="onemarket.replica.v1", label=LABEL, generation=generation,
                  business_date=date, symbols=symbols)
    return digest(encode(bundle)), events


def verify_bundle(folder, head, wanted=None):
    require(stat.S_ISDIR(folder.parent.lstat().st_mode) and
            stat.S_ISDIR(folder.lstat().st_mode), "invalid bundle directory")
    sources = {}
    for path in folder.iterdir():
        require(len(sources) < MAX_SYMBOLS, "too many instruments")
        sources[path.name] = path
    pin, events = examine(sources, head["generation"], wanted)
    require(pin == head["pin"], "replica differs from pinned bundle")
    return sources, events


def install(site, sources, generation, expected=None):
    site.mkdir(mode=0o700, exist_ok=True)
    require(stat.S_ISDIR(site.lstat().st_mode), "invalid site")
    sync_dir(site.parent)
    with tempfile.TemporaryDirectory(dir=site, prefix=".incoming-") as staging:
        pending = Path(staging) / "bundle"
        pending.mkdir()
        pin, _ = examine(sources, generation, copy_to=pending)
        require(expected is None or pin == expected, "source changed during replication")
        sync_dir(pending)
        destination = site / pin
        # A crash after directory publication can leave a complete unreferenced
        # bundle. A retry may reuse it only if it still verifies byte for byte.
        exists = os.path.lexists(destination)
        verify_bundle(destination if exists else pending, dict(pin=pin, generation=generation))
        if not exists:
            os.rename(pending, destination)
        sync_dir(site)
    return pin


def transact(args):
    require(os.environ.get("ONEMARKET_ENV") in ("DEV", "SIM"), "DEV or SIM required")
    root = args.root
    bootstrap = (args.action == "publish" and args.site == "primary"
                 and args.term == 1 and args.previous is None)
    if bootstrap:
        root.mkdir(mode=0o700, exist_ok=True)
        sync_dir(root.parent)
    with directory(root) as fd:
        # Never lock the replaceable witness file. All commands take the same
        # stable directory lock, even while the active site's files are absent.
        fcntl.flock(fd, fcntl.LOCK_EX)
        # A process may have died between replacing the witness and syncing
        # its directory. Stabilize the visible outcome before trusting it.
        os.fsync(fd)
        if bootstrap and not any(root.iterdir()):
            write_witness(root, dict(label=LABEL, writer="primary", term=1, generation=0, pin=None))
        head = read_witness(root)
        active = head["writer"]
        if args.action == "status":
            return head
        if args.action == "publish":
            require((args.site, args.term, args.previous) == (active, head["term"], head["pin"]),
                    "writer fenced or stale previous pin")
            sources = {}
            for arg in args.journal:
                symbol, sep, path = arg.partition("=")
                require(sep and path and symbol not in sources, "invalid or duplicate journal")
                sources[symbol] = Path(path)
            if head["pin"]:
                prior, _ = verify_bundle(root / active / head["pin"], head)
                require(sources.keys() == prior.keys(), "replacement must cover the instrument set")
            head["generation"] += 1
            head["pin"] = install(root / active, sources, head["generation"])
            write_witness(root, head)
        else:
            require(head["pin"] == args.pin, "stale or wrong pin")
            if args.action == "replicate":
                sources, _ = verify_bundle(root / active / args.pin, head)
                install(root / OTHER[active], sources, head["generation"], args.pin)
            else:
                _, events = verify_bundle(root / args.site / args.pin, head,
                                          args.symbol if args.action == "replay" else None)
                if args.action == "replay":
                    return events
                if args.action == "promote":
                    require(args.site == OTHER[active] and args.term == head["term"],
                            "wrong candidate or stale fencing term")
                    # The replication process may also have died after rename.
                    sync_dir(root / args.site)
                    head.update(writer=args.site, term=head["term"] + 1)
                    write_witness(root, head)
        return head


def parse():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="action", required=True)
    for action in ("publish", "replicate", "promote", "verify", "replay", "status"):
        parser = commands.add_parser(action)
        parser.add_argument("root", type=Path)
        if action not in ("replicate", "status"):
            parser.add_argument("site", choices=tuple(OTHER))
        if action in ("publish", "promote"):
            parser.add_argument("term", type=int)
        if action == "publish":
            parser.add_argument("--journal", metavar="ID=PATH", action="append", required=True)
            parser.add_argument("--previous", metavar="PIN")
        elif action != "status":
            parser.add_argument("pin")
        if action == "replay":
            parser.add_argument("symbol")
    return cli.parse_args()


if __name__ == "__main__":
    try:
        output = transact(parse())
        sys.stdout.buffer.write(output if isinstance(output, bytes) else encode(output) + b"\n")
    except (ValueError, OSError, KeyError, TypeError, subprocess.SubprocessError) as err:
        sys.exit(f"replica drill refused: {err}")
