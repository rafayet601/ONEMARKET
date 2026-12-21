"""Independent disk decoder and process-death campaign for the fixture profile."""
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile

BIN, FAULT, FIXTURES = map(Path, sys.argv[1:])
SCRIPT, PACK = FIXTURES / "session.json", FIXTURES / "syn-book.r1.json"
GOLDEN = json.loads((FIXTURES / "expected.json").read_bytes())


def check(value, msg):
    if not value:
        raise AssertionError(msg)


def invoke(folder, mode="run", capacity=4096, crash=None, reject=False,
           env="SIM", script=SCRIPT, pack=PACK, verbose=True, flags=()):
    variables = dict(os.environ, ONEMARKET_ENV=env)
    argv = [FAULT if crash else BIN, mode, script, pack, folder, str(capacity)]
    if crash:
        variables["SIM_TEST_CRASH"] = crash
    if verbose:
        argv.append("--events")
    argv.extend(flags)
    out = subprocess.run(argv, capture_output=True, env=variables, timeout=30)
    expected = -signal.SIGKILL if crash else (1 if reject else 0)
    check(out.returncode == expected, (argv, crash, out.returncode, out.stderr))
    if expected:
        check(not out.stdout, "published before durable acceptance")
        check(b"onemarket.journal.stats" not in out.stderr, "success stats on failure")
    else:
        check(json.loads(out.stdout) == GOLDEN, "golden report drift")
    return out.stderr


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


def crc32c(data):
    value = 0xffffffff
    for b in data:
        value ^= b
        for _ in range(8):
            value = (value >> 1) ^ (0x82f63b78 if value & 1 else 0)
    return struct.pack("<I", value ^ 0xffffffff)


def decode(folder):
    chain, events, inputs, seq, previous = None, [], [], 0, 0
    for index, path in enumerate(sorted(folder.glob("*.journal"))):
        data = path.read_bytes()
        check(len(data) == 4096 and data[:8] == b"OMJRNL01", "segment")
        check(data[124:128] == crc32c(data[:124]), "header CRC")
        if not index:
            config = data[64:96]
            chain = hashlib.sha256(b"onemarket.journal.v1\0" + config).digest()
        check(data[32:96] == chain + config, "chain discontinuity")
        check(struct.unpack_from("<QQ", data, 16) == (index, seq + 1), "segment sequence")
        pos = 128
        while any(data[pos:]):
            length, kind, codec, number, time, epoch = struct.unpack_from("<IHHQqI", data, pos)
            seq += 1
            check((codec, number, epoch) == (1, seq, 1) and time >= previous, "header")
            previous = time
            end = pos + 32 + length
            body = data[pos+32:end]
            check(data[pos+28:pos+32] == crc32c(data[pos:pos+28] + body), "record CRC")
            chain = hashlib.sha256(chain + data[pos:end]).digest()
            payload = json.loads(body)
            if kind == 1:
                check(seq == 1 and hashlib.sha256(body).digest() == config, "genesis")
            elif kind == 2:
                inputs.append(payload["payload"])
            else:
                check(kind == 3 and payload["source_seq"] == len(events)+1, "event sequence")
                events.append(payload)
            pos = (end + 7) & ~7
            check(not any(data[end:pos]), "padding")
    check(events == GOLDEN["events"] and inputs == json.loads(SCRIPT.read_bytes())["commands"], "journal content")
    check(chain.hex() == GOLDEN["journal_hash"] and seq == GOLDEN["records"], "journal hash")
    check(hashlib.sha256(json.dumps(GOLDEN["state"], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
          == GOLDEN["state_hash"], "state hash")
    mark = (folder / "durable.mark").read_bytes()
    check(mark[16:56] == struct.pack("<Q", seq) + chain and mark[60:] == crc32c(mark[:60]), "durability")


def storage_barrier(root):
    # Stall immediately before the data flush or mark publication. No sleep
    # or wall-clock threshold determines whether publishing is permitted.
    for point in ("before-sync-21", "after-sync-21"):
        for fail in (False, True):
            folder = root / f"pause-{point}-{fail}"
            argv = [FAULT, "run", SCRIPT, PACK, folder, "--events",
                    "--commit-groups=16", "--journal-stats"]
            env = dict(os.environ, ONEMARKET_ENV="SIM", SIM_TEST_PAUSE=point)
            with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, env=env) as p:
                try:
                    check(select.select([p.stderr], [], [], 15)[0] and
                          p.stderr.readline() == f"paused {point}\n".encode(),
                          "writer did not pause")
                    check(not select.select([p.stdout], [], [], 0)[0], "early publication")
                    mark = (folder / "durable.mark").read_bytes()
                    check(struct.unpack_from("<Q", mark, 16)[0] == 1 and
                          not list(folder.glob("*.omsnap")), "early mark or checkpoint")
                    invoke(folder, "resume", capacity=65536, reject=True)
                    out, err = p.communicate(b"fail\n" if fail else b"continue\n", timeout=15)
                finally:
                    if p.poll() is None:
                        p.kill()
                        p.wait()
                if fail:
                    check(p.returncode == 1 and not out and b"injected persistence failure" in err
                          and (folder / "durable.mark").read_bytes() == mark, "failed storage accepted")
                    invoke(folder, "resume", capacity=65536, flags=("--commit-groups=16",))
                else:
                    check(p.returncode == 0 and json.loads(out) == GOLDEN and
                          json.loads(err)["commits"] == 3, "release after pause")
            check(files(folder) == files(root / "single"), "storage barrier recovery")


def interrupted_mark_rename(root):
    # The final rename is visible but the writer died before directory sync.
    folder = root / "renamed"
    invoke(folder, capacity=65536, crash="after-mark-rename-38",
           flags=("--commit-groups=16",))
    before = files(folder)
    check(before["durable.mark"] == files(root / "single")["durable.mark"],
          "final mark rename missing")
    for mode, script in (("replay", "-"), ("resume", SCRIPT)):
        env = dict(os.environ, ONEMARKET_ENV="SIM", SIM_TEST_PAUSE="before-reopen-dirsync-38")
        out = subprocess.run([FAULT, mode, script, PACK, folder, "--events"],
                             env=env, input=b"fail\n", capture_output=True, timeout=15)
        check(out.returncode == 1 and not out.stdout and b"injected persistence failure" in out.stderr
              and files(folder) == before, "used visible mark before stabilizing directory")
    invoke(folder, "replay", script="-", capacity=65536)
    check(files(folder) == before, "replay modified interrupted journal")
    invoke(folder, "resume", capacity=65536)
    check(files(folder) == files(root / "single"), "missing final checkpoint after recovery")


def segment_rollover(root, prior):
    golden = files(root / "0")
    old, new, later = sorted(name for name in golden if name.endswith(".journal"))[:3]
    pending = new + ".tmp"
    segment = golden[new]
    size = len(segment)
    header = segment[:128].ljust(size, b"\0")
    first, = struct.unpack_from("<Q", segment, 24)
    marked, = struct.unpack_from("<Q", prior, 16)
    # The first rollover interrupts the multi-fill command just after INPUT.
    check(first == marked + 2 and struct.unpack_from("<Q", segment, 136)[0] == first,
          "fixture no longer rolls inside the command")

    def evidence(folder):
        # Do not follow links. Detect deletion and recreation even at equal bytes.
        result = {}
        for path in folder.iterdir():
            st = path.lstat()
            data = os.readlink(path) if path.is_symlink() else path.read_bytes()
            result[path.name] = (st.st_ino, st.st_nlink, st.st_mode, st.st_mtime_ns, data)
        return result

    def refuse(folder, mode, script=SCRIPT):
        before = evidence(folder)
        invoke(folder, mode, script=script, reject=True)
        check(evidence(folder) == before, (folder.name, mode, "changed interrupted journal"))

    def recover(folder):
        refuse(folder, "replay")
        refuse(folder, "replay", script="-")
        stats = json.loads(invoke(folder, "resume", flags=("--commit-groups=2", "--journal-stats")))
        check(stats["groups"] == GOLDEN["commands"] - 3, "lost or repeated a command on rollover")
        check(files(folder) == golden, (folder.name, "rollover recovery changed files"))
        invoke(folder, "replay", script="-")
        decode(folder)

    def stage(label):
        folder = root.joinpath("roll-" + label)
        folder.mkdir()
        folder.joinpath(old).write_bytes(golden[old])
        (folder / "durable.mark").write_bytes(prior)
        folder.joinpath(pending).write_bytes(header)
        return folder

    for point, name, data in (("create", pending, b""), ("allocate", pending, bytes(size)),
                              ("sync", pending, header), ("install", new, header)):
        folder = root.joinpath("death-" + point)
        invoke(folder, crash=f"after-segment-{point}-{first}",
               flags=("--commit-groups=64", "--journal-stats"))
        check(files(folder) == {old: golden[old], "durable.mark": prior, name: data},
              (point, "wrong watermark, staging or installed segment"))
        recover(folder)

    # A close failure can follow an incomplete group prefix or the final
    # durable mark. Neither writer may report success, even in the latter case.
    folder = root / "segment-close"
    for mode, seq, expected in (("run", first - 1, {old: golden[old], "durable.mark": prior}),
                                ("resume", GOLDEN["records"], golden)):
        point = f"after-segment-close-{seq}"
        env = dict(os.environ, ONEMARKET_ENV="SIM", SIM_TEST_PAUSE=point)
        out = subprocess.run([FAULT, mode, SCRIPT, PACK, folder, str(size), "--events",
                              "--commit-groups=64", "--journal-stats"],
                             env=env, input=b"fail\n", capture_output=True, timeout=15)
        check(out.returncode == 1 and not out.stdout and f"paused {point}\n".encode() in out.stderr
              and b"injected persistence failure" in out.stderr and b"onemarket.journal.stats" not in out.stderr,
              (mode, "ignored segment close failure"))
        check(files(folder) == expected, (mode, "wrong bytes after segment close failure"))
        if mode == "run":
            refuse(folder, "replay")
    stats = json.loads(invoke(folder, "resume", flags=("--journal-stats",)))
    check(stats["groups"] == stats["commits"] == stats["write_ns"] == 0, "repeated durable work after close")
    invoke(folder, "replay", script="-")
    check(files(folder) == golden, "segment close recovery changed journal")
    decode(folder)

    @contextmanager
    def paused_writer(folder):
        point = f"after-segment-sync-{first}"
        argv = [FAULT, "run", SCRIPT, PACK, folder, str(size), "--events",
                "--commit-groups=64", "--journal-stats"]
        env = dict(os.environ, ONEMARKET_ENV="SIM", SIM_TEST_PAUSE=point)
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, env=env) as writer:
            try:
                check(select.select([writer.stderr], [], [], 15)[0] and
                      writer.stderr.readline() == f"paused {point}\n".encode(), "missed install barrier")
                refuse(folder, "resume")
                yield writer
            finally:
                if writer.poll() is None:
                    writer.kill()
                    writer.wait()

    # Race a non-cooperating creator against the install itself. A check
    # before staging cannot protect a name that appears after the file sync.
    folder = root / "roll-collision"
    with paused_writer(folder) as writer:
        with folder.joinpath(new).open("xb") as contender:
            contender.write(b"occupied")
        before = evidence(folder)
        out, err = writer.communicate(b"continue\n", timeout=15)
        check(writer.returncode == 1 and not out and b"onemarket.journal.stats" not in err
              and evidence(folder) == before, "overwrote or accepted a competing segment")
    refuse(folder, "resume")

    # The lock and all subsequent writes must follow the directory inode.
    # Leave an identical, separately locked run at the original pathname.
    folder, moved = root / "roll-rename", root / "roll-moved"
    with paused_writer(folder) as writer:
        folder.rename(moved)
        refuse(moved, "resume")
        shutil.copytree(moved, folder)
        lock = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            check(files(folder) == files(moved), "replacement journal differs before release")
            before = evidence(folder)
            out, err = writer.communicate(b"continue\n", timeout=15)
            check(evidence(folder) == before, "writer modified a separately locked replacement")
            check(writer.returncode == 0 and json.loads(out) == GOLDEN and
                  json.loads(err)["groups"] == GOLDEN["commands"], "writer lost its locked directory")
        finally:
            os.close(lock)
    check(files(moved) == golden, "renamed journal differs from uninterrupted run")
    invoke(moved, "replay", script="-")
    decode(moved)

    # A partial zero allocation can be short. Header writes start only after
    # full allocation, so the remainder of the segment must still be zero.
    for length in (1, 127, size - 1):
        folder = stage(f"allocated-{length}")
        folder.joinpath(pending).write_bytes(bytes(length))
        recover(folder)
    for length in (1, 63, 127):
        folder = stage(f"header-{length}")
        folder.joinpath(pending).write_bytes(header[:length].ljust(size, b"\0"))
        recover(folder)

    # A stale mark can lag behind verified records and their snapshots.
    # Keep both the damaged midpoint snapshot and the valid final one.
    snapshot = min(name for name in golden if name.endswith(".omsnap"))
    checkpoint, = struct.unpack_from("<Q", golden[snapshot], 16)
    check(first <= checkpoint < GOLDEN["records"], "fixture needs a later midpoint snapshot")
    folder = root / "roll-stale-mark"
    shutil.copytree(root / "0", folder)
    (folder / "durable.mark").write_bytes(prior)
    folder.joinpath(snapshot).write_bytes(golden[snapshot][:-1])
    before = evidence(folder)
    refuse(folder, "replay")
    err = invoke(folder, "resume", flags=("--commit-groups=2",))
    check(b"Ignoring invalid snapshot" in err, "missing damaged snapshot diagnostic")
    after = evidence(folder)
    check((folder / "durable.mark").read_bytes() == golden["durable.mark"], "stale mark not advanced")
    del before["durable.mark"], after["durable.mark"]
    check(after == before, "resume replaced an existing snapshot or journal")
    check(b"Ignoring invalid snapshot" in invoke(folder, "replay", script="-"),
          "replay lost damaged snapshot evidence")
    decode(folder)

    # Even a valid candidate is premature if the preceding segment still
    # lacks its final planned record. Keep the old mark valid in this case.
    pos = 128
    for _ in range(marked):
        length, = struct.unpack_from("<I", golden[old], pos)
        pos += 32 + ((length + 7) & ~7)
    check(struct.unpack_from("<Q", golden[old], pos + 8)[0] == first - 1, "missing final INPUT")
    cases = {
        "short-header": (pending, header[:128]),
        "oversized": (pending, bytes(size + 1)),
        "wrong-header": (pending, golden[later][:128].ljust(size, b"\0")),
        "hole": (pending, header[:1] + b"\0" + header[2:]),
        "record": (pending, segment),
        "tail": (pending, header[:-1] + b"x"),
        "extra": (later + ".tmp", b""),
        "bad-prefix": (old, b"x" + golden[old][1:]),
        "early": (old, golden[old][:pos].ljust(size, b"\0")),
        "ahead-mark": ("durable.mark", golden["durable.mark"]),
        # The same midpoint snapshot is illegal when the journal ends before it.
        "ahead-snapshot": (snapshot, golden[snapshot]),
    }
    for label, (name, data) in cases.items():
        folder = stage(label)
        folder.joinpath(name).write_bytes(data)
        refuse(folder, "replay")
        refuse(folder, "resume")
    for label in ("wrong-name", "missing-mark", "symlink", "hardlink"):
        folder = stage(label)
        path = folder.joinpath(pending)
        if label == "wrong-name":
            path.rename(folder.joinpath(later + ".tmp"))
        elif label == "missing-mark":
            (folder / "durable.mark").unlink()
        else:
            outside = root.joinpath("outside-" + label)
            path.rename(outside)
            if label == "symlink":
                path.symlink_to(outside)
            else:
                os.link(outside, path)
        refuse(folder, "replay")
        refuse(folder, "resume")
        if label in ("symlink", "hardlink"):
            check(outside.read_bytes() == header, "modified linked candidate")


def larger_batch(root):
    # Exercise the CLI form used by the OMS across multiple segments, without
    # overriding the default segment size. Verify every synthetic fill.
    batch = json.loads(SCRIPT.read_bytes())
    pair = batch["commands"][1], batch["commands"][3]
    batch["commands"] = [dict(pair[i % 2], command_id=i+1, order_id=i+1, qty_units=10)
                         for i in range(512)]
    source, journal = root / "many.json", root / "many"
    source.write_text(json.dumps(batch))
    env = dict(os.environ, ONEMARKET_ENV="SIM")
    run = subprocess.run([BIN, "run", source, PACK, journal, "--events",
                          "--commit-groups=16", "--journal-stats"], check=True,
                         capture_output=True, timeout=30, env=env)
    stats = json.loads(run.stderr)
    check(stats["groups"] == 512 and 33 <= stats["commits"] < 513 and
          stats["segments"] > 1, "large batch commit counts")
    report = json.loads(run.stdout)
    fills = [e["payload"] for e in report["events"] if e["schema"] == "onemarket.trade.executed.v1"]
    check(report["trades"] == 256 and len(fills) == 256 and report["resting_units"] == 0,
          "large batch outcome")
    for i, fill in enumerate(fills):
        check((fill["sell_order_id"], fill["buy_order_id"], fill["qty_units"], fill["price_ticks"]) ==
              (f"O-{2*i+1}", f"O-{2*i+2}", 10, pair[0]["price_ticks"]), "unexpected fill")
    replay = subprocess.check_output([BIN, "replay", "-", PACK, journal, "--events"],
                                     timeout=30, env=env)
    check(run.stdout == replay, "large batch replay drift")


def group_commit(root):
    single, rolled = files(root / "single"), files(root / "0")
    for n, size, commits in ((1, 65536, 17), (3, 65536, 7), (64, 65536, 3),
                             (64, 4096, 7), (64, 1024, 17)):
        folder = root / f"grouped-{n}-{size}"
        flags = (f"--commit-groups={n}", "--journal-stats")
        stats = json.loads(invoke(folder, capacity=size, flags=flags))
        check(stats["schema"] == "onemarket.journal.stats.v1" and
              stats["label"] == "SYNTHETIC_REFERENCE" and
              stats["groups"] == GOLDEN["commands"] and
              stats["commit_groups"] == n and stats["commits"] == commits and
              stats["segments"] == len(list(folder.glob("*.journal"))), "commit stats")
        times = [stats[k] for k in ("write_ns", "sync_ns", "mark_ns")]
        check(min(times) >= 0 and stats["persist_ns"] >= sum(times), "journal timings")
        invoke(folder, "replay", capacity=size, script="-")
        if size in (65536, 4096):
            check(files(folder) == (single if size == 65536 else rolled), "grouping changed bytes")
        done = json.loads(invoke(folder, "resume", capacity=size, flags=flags))
        check(done["groups"] == done["commits"] == done["write_ns"] == 0,
              "resume repeated durable work")

    # Fast and slow paths may use different bounds on the same journal.
    # Segment 0 ends at the INPUT for the multi-fill group ending at 11.
    # The last valid mark before the next segment's commit at 15 is 7.
    for size, seq, prior, completed in ((4096, 15, 7, 6), (65536, 21, 1, 8),
                                        (65536, 38, 21, 16)):
        for point in ("before-sync", "after-sync", "after-mark"):
            folder = root / f"grouped-{point}-{seq}"
            invoke(folder, capacity=size, crash=f"{point}-{seq}",
                   flags=("--commit-groups=64", "--journal-stats"))
            marked = seq if point == "after-mark" else prior
            mark = (folder / "durable.mark").read_bytes()
            check(struct.unpack_from("<Q", mark, 16)[0] == marked and
                  mark[60:] == crc32c(mark[:60]), "wrong crash watermark")
            if marked < GOLDEN["records"]:
                invoke(folder, "replay", capacity=size, reject=True)
            resume = json.loads(invoke(folder, "resume", capacity=size,
                                       flags=("--commit-groups=2", "--journal-stats")))
            newly_marked = GOLDEN["commands"] - (completed if marked == seq else
                                                 {1: 0, 7: 3, 21: 8}[prior])
            check(resume["groups"] == newly_marked, "lost or duplicate group after crash")
            check(files(folder) == (single if size == 65536 else rolled),
                  "grouped recovery changed files")
            invoke(folder, "replay", capacity=size, script="-")

    for value in ("", "0", "01", "65", "-1", "+4", "2x", "2.5", "9" * 30):
        invoke(root / "forbidden", reject=True, flags=(f"--commit-groups={value}",))
    for flag in ("--commit-groups=2", "--journal-stats"):
        invoke(root / "forbidden", reject=True, flags=(flag, flag))
        invoke(root / "0", "replay", reject=True, flags=(flag,))
    check(not (root / "forbidden").exists(), "invalid settings created a journal")


def campaign(root):
    for i in range(3):
        run = root / str(i)
        invoke(run)
        invoke(run, "replay", script="-")
        decode(run)
        check(files(run) == files(root/"0"), "non-deterministic bytes")
    base = root/"0"
    invoke(base, reject=True)
    invoke(root/"single", capacity=65536)
    invoke(root/"single", "replay", capacity=65536)
    group_commit(root)
    storage_barrier(root)
    interrupted_mark_rename(root)
    larger_batch(root)
    # Multi-fill group ends at 11. Group 21 also publishes the first snapshot.
    for seq in (3, 11, 21, 38):
        for point in ("before-sync", "after-sync", "after-mark"):
            folder = root / (point + str(seq))
            invoke(folder, crash=f"{point}-{seq}")
            invoke(folder, "resume")
            invoke(folder, "replay", script="-")
            decode(folder)
    # Recover after a complete INPUT and only part of its event group.
    # Use a real earlier mark and zero all bytes after each record boundary.
    early = root/"early"
    invoke(early, capacity=65536, crash="after-mark-7")
    segment_rollover(root, (early / "durable.mark").read_bytes())
    for last in (8, 9, 10):
        partial = root/f"partial-{last}"
        shutil.copytree(early, partial)
        name = "0000000000000000.journal"
        data = (root/"single"/name).read_bytes()
        pos = 128
        for _ in range(last):
            size, = struct.unpack_from("<I", data, pos)
            pos += 32 + ((size+7) & ~7)
        (partial/name).write_bytes(data[:pos] + bytes(len(data)-pos))
        invoke(partial, "replay", capacity=65536, reject=True)
        invoke(partial, "resume", capacity=65536)
        check(files(partial) == files(root/"single"), "partial group recovery")
        batched = root/f"partial-batch-{last}"
        shutil.copytree(early, batched)
        (batched/name).write_bytes(data[:pos] + bytes(len(data)-pos))
        invoke(batched, "resume", capacity=65536, flags=("--commit-groups=64",))
        check(files(batched) == files(root/"single"), "grouped partial recovery")
    # Restore a proven earlier boundary with a malformed nonzero tail.
    torn = root/"torn"
    shutil.copytree(early, torn)
    (torn/name).write_bytes(data[:pos+7] + bytes(len(data)-pos-7))
    before = files(torn)
    invoke(torn, "resume", capacity=65536, reject=True)
    check(files(torn) == before, "torn write must be preserved")
    lock = os.open(base, os.O_RDONLY)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        invoke(base, "resume", reject=True)
    finally:
        os.close(lock)
    for name, offset in [("durable.mark", None), ("durable.mark", 26), ("0000000000000000.journal", 100),
                         ("0000000000000000.journal", 155), ("0000000000000001.journal", 222),
                         ("0000000000000004.journal", 4095), ("0000000000000002.journal", None)]:
        folder = root / (name+str(offset))
        shutil.copytree(base, folder)
        p = folder/name
        if offset is None:
            p.unlink()
        else:
            data = bytearray(p.read_bytes())
            data[offset] ^= 1
            p.write_bytes(data)
        before = files(folder)
        invoke(folder, "replay", script="-", reject=True)
        invoke(folder, "resume", reject=True)
        check(before == files(folder), "corrupt evidence changed")
    snap = root/"snapshot"
    shutil.copytree(base, snap)
    # Alter the body and recompute both checksums. A self-consistent forgery
    # still fails the comparison against the independently computed prefix.
    for path in snap.glob("*.omsnap"):
        b = bytearray(path.read_bytes())
        at = b.index(b'"submitted_units":') + len(b'"submitted_units":')
        b[at] = ord("8")
        b[88:120] = hashlib.sha256(b[136:]).digest()
        b[132:136] = crc32c(b[:132])
        path.write_bytes(b)
    check(invoke(snap, "replay", script="-").count(b"Ignoring invalid snapshot") == 2, "snapshot validation")
    for p in snap.glob("*.omsnap"):
        p.unlink()
    invoke(snap, "replay", script="-")
    for env in ("PROD", "sim", ""):
        invoke(root/"forbidden", reject=True, env=env)
    for key, value in (("label","OTHER"), ("step_ns",0), ("step_ns",1000000001),
                       ("start_time_ns",2**63-1), ("master_seed",42), ("rule_set_id","sha256:"+"0"*64)):
        script = root/"changed.json"
        script.write_text(json.dumps(dict(json.loads(SCRIPT.read_bytes()), **{key:value})))
        invoke(base, "resume", script=script, reject=True)
    changed = root/"rules.json"
    altered = json.loads(PACK.read_bytes())
    altered["rules"]["netting"] = True
    changed.write_text(json.dumps(altered))
    altered_script = json.loads(SCRIPT.read_bytes())
    digest = hashlib.sha256(json.dumps(altered, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    altered_script["rule_set_id"] = "sha256:" + digest
    script.write_text(json.dumps(altered_script))
    invoke(root/"forbidden", script=script, pack=changed, reject=True)
    check(not (root/"forbidden").exists(), "created run for invalid input")


with tempfile.TemporaryDirectory(prefix="sim recovery ") as tmp:
    campaign(Path(tmp))
print("Verified independent journal decoding, bounded commits, segment rollover, 27 kills, corruption and negative cases")
