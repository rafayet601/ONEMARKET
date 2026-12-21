"""Independent worker checks across two command-window rotations."""
import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import sys

BIN, FIX = map(Path, sys.argv[1:])
RULES = json.loads((FIX / "syn-book.r1.json").read_bytes())["rules"]
A = json.loads((FIX / "session.json").read_bytes())["instrument_id"]
B = A + 1
BOUNDS = tuple(RULES[k] for k in ("min_price_ticks", "max_price_ticks", "tick", "lot", "max_qty_units"))
HEADER = "SYNTHETIC_REFERENCE 2\n" + "".join(
    " ".join(map(str, (symbol, *BOUNDS))) + "\n" for symbol in (B, A))


def check(ok, message):
    if not ok:
        raise AssertionError(message)


def run(frames, valid=True, env="SIM"):
    result = subprocess.run([BIN], input=frames.encode(), capture_output=True, timeout=30,
                            env=dict(os.environ, ONEMARKET_ENV=env))
    check(result.returncode == (0 if valid else 1), (result.returncode, result.stderr))
    return result.stdout.decode().splitlines()


def initial_hash():
    # Independent encoding after the first SELL. Lane A precedes B in the
    # digest even though the configuration gives them in the other order.
    h = hashlib.sha256(b"onemarket.continuous-book.v1")

    def put(*fields):
        h.update(struct.pack("<" + "q" * len(fields), *fields))

    put(2, A, *BOUNDS, 1, 30, 0, 0, 0, 1)
    put(1, 1, 1000, 30, 4)
    h.update(b"SELL")
    put(1, 1, 1000, 30, 1, 0)
    put(B, *BOUNDS, 0, 0, 0, 0, 0, 0, 0)
    return "CHECK " + h.hexdigest()


def continuity():
    frames, expected = [], ["READY"]

    def send(n, order, action, price, qty, status="ACCEPTED", fills=(), symbol=A):
        frames.append(f"{symbol} {n} {order} {action} {price} {qty}")
        expected.append(f"{symbol} {n} {status} {len(fills)}" + "".join(
            f" {buy} {sell} {p} {q}" for buy, sell, p, q in fills))

    def checkpoint():
        frames.append("CHECK")
        expected.append(None)
        return len(expected) - 1

    def exposure(*rows):
        frames.append("OPEN")
        digest = hashlib.sha256(b"onemarket.open.v1")
        for row in rows:
            digest.update(struct.pack("<5Q", *row))
        expected.append("OPEN " + digest.hexdigest())

    def churn(first, end):
        for i in range(first, end, 2):
            send(i, i, "BUY", 995, 10)
            send(i + 1, i, "CANCEL", 0, 0, "CANCELED")

    send(1, 1, "SELL", 1000, 30)
    initial = checkpoint()
    send(1, 1, "BUY", 1000, 10, symbol=B)
    send(2, 2, "SELL", 1000, 20)
    send(3, 1, "REPLACE", 1000, 30, "REPLACED")
    churn(4, 4096)
    send(4096, 4096, "SELL", 1000, 10)
    before = checkpoint()
    send(4096, 4096, "SELL", 1000, 10, "DUPLICATE")
    send(4096, 4096, "SELL", 1000, 20, "ID_CONFLICT")
    send(4098, 4098, "BUY", 1000, 10, "GAP")
    send(4097, 4, "BUY", 1000, 10, "INVALID")
    send(4097, 1, "CANCEL", 1, 0, "INVALID")
    send(1, 1, "BUY", 1000, 10, "UNKNOWN", symbol=B + 1)
    unchanged = checkpoint()
    send(4097, 4097, "SELL", 1000, 10)
    send(1, 1, "SELL", 1000, 30, "STALE")
    send(4096, 4096, "BUY", 1000, 10, "STALE")
    send(4097, 4097, "SELL", 1000, 10, "DUPLICATE")
    send(4098, 1, "REPLACE", 1000, 30, "REPLACED")
    send(4099, 4099, "BUY", 1000, 30, fills=((4099, 2, 1000, 20), (4099, 4096, 1000, 10)))
    exposure((A, 1, 0, 1000, 30), (A, 4097, 0, 1000, 10), (B, 1, 1, 1000, 10))
    send(2, 2, "SELL", 1000, 10, fills=((1, 2, 1000, 10),), symbol=B)
    churn(4100, 10000)
    send(10000, 10000, "BUY", 1000, 40, fills=((10000, 4097, 1000, 10), (10000, 1, 1000, 30)))
    exposure()
    send(10001, 4, "CANCEL", 0, 0, "NOT_OPEN")
    send(10002, 10002, "SELL", 1001, 10, "PRICE_REJECT")
    send(10003, 10003, "BUY", 1000, 1, "QTY_REJECT")
    send(3, 3, "SELL", 995, 50, symbol=B)
    send(4, 4, "BUY", 1000, 30, fills=((4, 3, 995, 30),), symbol=B)
    exposure((B, 3, 0, 995, 20))
    final = checkpoint()
    body = HEADER + "\n".join(frames) + "\n"
    lines = run(body)
    check(lines == run(body), "replay divergence")
    check(len(lines) == len(expected), "missing command results")
    for i, value in enumerate(expected):
        if value is not None:
            check(lines[i] == value, (i, lines[i], value))
    check(lines[initial] == initial_hash(), "state digest disagrees with independent encoder")
    check(lines[before] == lines[unchanged] and lines[final] != lines[before], "receipt mutation")


def saturation():
    rows = [f"{A} {i} {i} BUY 1000 10" for i in range(1, 4097)]
    rows += [f"{A} 4097 4097 BUY 1000 10", f"{A} 4097 1 CANCEL 0 0",
             f"{A} 4098 4098 SELL 1000 20", "CHECK"]
    got = run(HEADER + "\n".join(rows) + "\n")
    check(got[-4:-1] == [f"{A} 4097 FULL 0", f"{A} 4097 CANCELED 0",
                         f"{A} 4098 ACCEPTED 2 2 4098 1000 10 3 4098 1000 10"], "capacity rollover")


def invalid():
    for header in ("SYNTHETIC_REFERENCE 0\n", HEADER.replace("SYNTHETIC_REFERENCE", "OTHER"),
                   HEADER.replace(str(A), str(B)), "SYNTHETIC_REFERENCE 1025\n",
                   "SYNTHETIC_REFERENCE 1\n1 100 100 0 10 20\n"):
        check(not run(header, valid=False), "ready on invalid configuration")
    for env in ("PROD", "sim", ""):
        check(not run(HEADER, valid=False, env=env), "environment bypass")
    for suffix in ("CHECK", "CHECK\x00\n", "X" * 513 + "\n", "\n", "CHECK extra\n",
                   "1 1 1 BUY 1000 10 extra\n", "1 1 1 BUY 1000 9223372036854775808\n"):
        check(run(HEADER + suffix, valid=False) == ["READY"], "response to malformed frame")


continuity()
saturation()
invalid()
print("Verified 10,003 commands on one lane, isolated second book, priority, replay and refusals")
