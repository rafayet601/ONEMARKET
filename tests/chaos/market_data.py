"""Loss, reorder, identity, entitlement, integrity and snapshot campaign."""
import json
import os
from pathlib import Path
import random
import select
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/replayctl"))
import replayctl as ctl

ctl.BIN = Path(sys.argv[1]).resolve()
MD = ctl.BIN / "md_reconstructor/md-reconstructor"
SIM = ctl.BIN / "exchange_sim/exchange-sim"
FIX = ROOT / "tests/fixtures/md"
SCRIPT = ROOT / "tests/fixtures/sim/session.json"
USER = "sim-analyst"
os.environ["ONEMARKET_ENV"] = "SIM"


def check(ok, reason):
    if not ok:
        raise AssertionError(reason)


def reject(fn, *args, **kwargs):
    try:
        fn(*args, **kwargs)
    except (ValueError, FileExistsError):
        return
    raise AssertionError("unexpected success: " + fn.__name__)


def playback(rows, failure=None, env="SIM"):
    out = subprocess.run([MD, ctl.PACK, "replay"], capture_output=True, input=b"".join(rows),
                         timeout=15, env=dict(os.environ, ONEMARKET_ENV=env))
    if failure:
        check(out.returncode == 1 and not out.stdout and failure in out.stderr, out)
    else:
        check(out.returncode == 0, out.stderr)
        return out.stdout.rstrip(b"\n")


def observations(rows, gold):
    def diagnostic(next_seq, buffered=0, gapped=False):
        row = dict(next=next_seq, buffered=buffered, gapped=gapped, live_valid=False)
        return json.dumps(row, separators=(",", ":")).encode() + b"\n"

    command = [MD, ctl.PACK, "observe"]
    normal = [diagnostic(seq + 1) for seq in range(1, len(rows) + 1)]
    # Keep stdin open until every packet, including a duplicate CLOSE, has
    # been acknowledged. A buffered batch response would stall this exchange.
    with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, bufsize=0) as proc:
        for row, expected in zip(rows, normal):
            for _ in range(2):
                proc.stdin.write(row)
                check(select.select([proc.stdout], [], [], 10)[0], "observation not flushed")
                check(proc.stdout.readline() == expected, "unexpected progress or leaked book")
        terminal, errors = proc.communicate(timeout=15)
        check(proc.returncode == 0 and terminal == gold + b"\n", (terminal, errors))

    def refusal(packets, diagnostics, reason):
        out = subprocess.run(command, input=b"".join(packets), capture_output=True, timeout=15)
        check(out.returncode == 1 and reason in out.stderr and out.stdout == b"".join(diagnostics), out)

    # The next expected sequence freezes on single-packet loss, even for
    # CLOSE. Each following packet queues exactly once without a depth view.
    for i in range(len(rows)):
        queued = [diagnostic(i + 1, seq - i, True) for seq in range(i + 1, len(rows))]
        refusal(rows[:i] + rows[i+1:], normal[:i] + queued, b"GAP")
    # A late packet drains the queue. An identical buffered duplicate never
    # grows it, and the sticky gap still prohibits a terminal state.
    late = [rows[1], rows[1], rows[2], rows[0]] + rows[3:]
    progress = [diagnostic(1, n, True) for n in (1, 1, 2)]
    progress.extend(diagnostic(seq + 1, 0, True) for seq in range(3, len(rows) + 1))
    refusal(late, progress, b"GAP detected")
    refusal([rows[0].replace(b'"source_seq":1', b'"source_seq":34')], [], b"GAP exceeds")
    refusal(rows + [rows[0].replace(b"1010", b"1015")], normal, b"conflicting duplicate")
    refusal(rows + [b"x"*2048 + b"\n"], normal, b"oversized")
    refusal(rows[:-1] + [rows[-1].rstrip()], normal[:-1], b"truncated")
    refusal(rows[:-1] + [rows[-1].replace(b"NONE", b"ASK")], normal[:-1], b"bad close")


def campaign(rows, gold):
    # Exhaust all non-empty contiguous loss intervals, including the entire
    # stream and CLOSE alone. An unrelated error is not a gap detection.
    losses = 0
    for i in range(len(rows)):
        for j in range(i+1, len(rows)+1):
            playback(rows[:i] + rows[j:], b"GAP")
            losses += 1
        dup = rows[:i] + [rows[i]] + rows[i:]
        check(playback(dup) == gold, "duplicate changed state")
        if i:
            playback(rows[:i-1] + [rows[i], rows[i-1]] + rows[i+1:], b"GAP")
    print(f"Detected {losses}/{losses} loss intervals and {len(rows)-1} adjacent reorders")
    playback(rows, b"DEV or SIM", "PROD")
    playback(rows + [rows[0].replace(b"1010", b"1015")], b"conflicting duplicate")
    playback([rows[0].rstrip()], b"truncated")
    playback([b"x"*2048+b"\n"], b"oversized")
    playback([b"{}\n"], b"INVALID")
    for i, old, new in [
        (0, b"1010", b"1011"), (0, b'"ADD"', b'"REMOVE"'), (0, b"40", b"41"),
        (1, b"123456", b"123457"), (1, b"md-", b"ad-"),
        (1, b"sha256:9", b"sha256:8"), (1, b".002000000Z", b".000000000Z"),
        (2, b"ASK", b"BID"), (3, b"1000,", b"1010,"),
        (-1, b"NONE", b"ASK"), (-1, b'"qty_units":0', b'"qty_units":1'),
    ]:
        altered = rows.copy()
        altered[i] = altered[i].replace(old, new)
        check(altered != rows, old)
        playback(altered, b"INVALID")


def generated(folder):
    # Independent projection check in capture compares every final price
    # level with exchange order quantities, including an all-reject script.
    rng = random.Random(20261212)
    for trial in range(4):
        script = json.loads(SCRIPT.read_bytes())
        commands = []
        for i in range(1, 251 if trial else 2):
            action = rng.choice(["BUY", "SELL", "BUY", "SELL", "CANCEL", "REPLACE"])
            order = rng.randint(1, i) if action in ("CANCEL", "REPLACE") else i
            price = 0 if action == "CANCEL" else rng.randint(190, 210)*5
            qty = 0 if action == "CANCEL" else rng.randint(1, 8)*10
            commands.append(dict(action=action, command_id=i, order_id=order,
                                 price_ticks=price, qty_units=qty if trial else 0))
        script["commands"] = commands
        path = folder / f"script-{trial}.json"
        path.write_bytes(ctl.canonical(script))
        journal, history = folder / f"j{trial}", folder / f"h{trial}"
        subprocess.check_output([SIM, "run", path, ctl.PACK, journal])
        pin = ctl.capture(journal, history, False)
        full = ctl.replay(history, pin, USER)
        check(ctl.replay(history, pin, USER, recover=True) == full, "generated snapshot mismatch")
        if not trial:
            check(full["book"]["last_local_seq"] == 1, "empty session")


def verify(folder):
    journal = folder / "journal"
    history = folder / "history"
    subprocess.check_output([SIM, "run", SCRIPT, ctl.PACK, journal])
    pin = ctl.capture(journal, history, False)
    check(pin == ctl.digest((FIX / "expected.json").read_bytes()), "golden manifest changed")
    rows = (FIX / "expected.ndjson").read_bytes().splitlines(keepends=True)
    check((history / "ticks.ndjson").read_bytes() == b"".join(rows), "golden feed changed")
    for n in range(2):
        check(ctl.capture(journal, folder / f"copy{n}", False) == pin, "capture drift")
    reject(ctl.capture, journal, history, False)
    reject(ctl.replay, history, pin, "outsider")
    reject(ctl.replay, history, "0"*64, USER)
    reject(ctl.replay, history, pin, USER, at=0)
    reject(ctl.replay, history, pin, USER, at=len(rows)+1)
    full = ctl.replay(history, pin, USER)
    check(not full["live_valid"] and full == ctl.replay(history, pin, USER, recover=True), "recovery")
    for key, bad in [("instrument_id", 999), ("business_date", "2026-12-13"), ("rule_set_id", "other")]:
        reject(ctl.authorize, USER, {**full["book"], key: bad})
    early = ctl.replay(history, pin, USER, at=3)
    check(not early["live_valid"] and early["book"]["asks"] == [
        {"price_ticks": 1000, "qty_units": 110}, {"price_ticks": 1010, "qty_units": 40}], "early depth")
    gold = playback(rows)
    check(ctl.digest(gold) == full["state_hash"], "golden reconstruction")
    observations(rows, gold)
    for cut in range(1, len(rows)):
        snap = ctl.reconstruct(b"".join(rows[:cut]), "checkpoint")
        path = folder / "prefix.json"
        path.write_bytes(snap)
        state = ctl.reconstruct(b"".join(rows[cut:]), "recover", path, ctl.digest(snap))
        check(state == gold, f"snapshot divergence at {cut}")
    for name in ("snapshot.json", "ticks.ndjson", "manifest.json"):
        path = history / name
        data = path.read_bytes()
        path.write_bytes(data[:-1])
        reject(ctl.replay, history, pin, USER, recover=True)
        path.write_bytes(data)
    (journal / "durable.mark").write_bytes(b"")
    out = subprocess.run([SIM, "replay", "-", ctl.PACK, journal, "--feed"], capture_output=True)
    check(out.returncode == 1 and not out.stdout, "published unverified journal")
    events = json.loads((ROOT / "tests/fixtures/sim/expected.json").read_bytes())["events"]
    for field in ("price_ticks", "qty_units"):
        changed = list(map(json.loads, rows))
        prints = [t["payload"] for t in changed if t["payload"]["kind"] == "TRADE"]
        prints[0][field] += 10
        prints[1][field] -= 10
        reject(ctl.verify_prints, changed, events)
    campaign(rows, gold)
    generated(folder)


with tempfile.TemporaryDirectory() as tmp:
    verify(Path(tmp))
