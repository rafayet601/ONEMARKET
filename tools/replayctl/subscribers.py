"""Local, finite, two-subscriber SIM loss and recovery exercise.

The reliable reader paces the publisher. The paused reader has only a bounded
delivery queue. Once that queue overflows, it refuses the entire suffix until
explicit recovery. Only the diagnostic probe can send packets to that reader.
"""
import argparse
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic_ns

if __package__:
    from . import replayctl as ctl
else:
    import replayctl as ctl


class Delivery:
    """A single bounded FIFO. The first refusal latches until replacement."""

    def __init__(self, capacity):
        ctl.require(type(capacity) is int and 1 <= capacity <= 512, "invalid queue capacity")
        self.capacity = capacity
        self.queue = deque()
        self.refused = 0
        self.offered = 0
        self.lost = None

    def offer(self, line):
        ctl.require(type(line) is bytes and 0 < len(line) <= ctl.MAX_LINE and line.endswith(b"\n"),
                    "invalid delivery frame")
        self.offered += 1
        if self.lost is None and len(self.queue) == self.capacity:
            self.lost = self.offered
        if self.lost is not None:
            self.refused += 1
            return False
        self.queue.append(line)
        return True

    def pop(self):
        return self.queue.popleft()


@asynccontextmanager
async def observer():
    # Keep stdout and stderr separate. The reader's final line can contain a
    # full depth snapshot, while an individual observation is under 100 bytes.
    proc = await asyncio.create_subprocess_exec(
        ctl.BIN / "md_reconstructor/md-reconstructor", ctl.PACK, "observe",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        env={"ONEMARKET_ENV": "SIM"}, limit=1 << 20)
    try:
        yield proc
    finally:
        if not proc.stdin.is_closing():
            proc.stdin.close()
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await proc.wait()


async def deliver(proc, line, expected, buffered=0, gap=False):
    proc.stdin.write(line)
    await proc.stdin.drain()
    row = await proc.stdout.readline()
    ctl.require(0 < len(row) <= 200 and row.endswith(b"\n"), "missing reader observation")
    observation = json.loads(row)
    # Canonical comparison distinguishes zero from false and rejects extra data.
    want = dict(next=expected, buffered=buffered, gapped=gap, live_valid=False)
    ctl.require(ctl.canonical(observation) == ctl.canonical(want)
                and json.dumps(observation, separators=(",", ":")).encode() + b"\n" == row,
                "unexpected reader observation")
    return observation


async def finish(proc, lost_tail=None):
    proc.stdin.close()
    final = await proc.stdout.readline()
    ctl.require(not await proc.stdout.read(1), "unexpected secondary terminal result")
    reason = await proc.stderr.read(512)
    code = await proc.wait()
    if lost_tail is None:
        ctl.require(code == 0 and not reason and final.endswith(b"\n"), "primary reader rejected history")
        return final[:-1]
    refusal = (b"INVALID: GAP missing close or invalid checkpoint\n" if lost_tail
               else b"INVALID: GAP detected, explicit recovery required\n")
    ctl.require(code == 1 and not final and reason == refusal, "loss did not invalidate reader")


async def distribute(stream, meta, capacity):
    lag = Delivery(capacity)
    ctl.require(capacity < meta["ticks"], "choose a capacity smaller than the history")
    async with observer() as reliable, observer() as paused:
        started = monotonic_ns()
        for seq, raw in enumerate(stream, 1):
            # One subscriber observes each sequence. No write to the paused
            # reader is allowed on this path, even after it falls behind.
            lag.offer(raw)
            await deliver(reliable, raw, seq+1)
        terminal = await finish(reliable)
        primary_ns = monotonic_ns()-started
        ctl.require(ctl.digest(terminal) == meta["state_hash"] and lag.offered == meta["ticks"],
                    "primary state or count mismatch")
        missing = lag.lost
        ctl.require(missing == capacity+1 and lag.refused+capacity == lag.offered, "missing overflow")
        for seq in range(1, missing):
            await deliver(paused, lag.pop(), seq+1)
        tail = missing == lag.offered
        detected = late = None
        if not tail:
            # Negative diagnostic only. Probe the stale reader with the
            # following packet and then redeliver the missing packet. Even if
            # the entire suffix arrives, the original reader must fail.
            stream.seek(0)
            for _ in range(missing):
                dropped = stream.readline()
            detected = await deliver(paused, stream.readline(), missing, 1, True)
            late = await deliver(paused, dropped, missing+2, 0, True)
            for seq, raw in enumerate(stream, missing+2):
                await deliver(paused, raw, seq+1, 0, True)
        await finish(paused, tail)
        return dict(primary_ns=primary_ns, primary_hash=ctl.digest(terminal), offered=lag.offered,
                    capacity=capacity, queued=capacity, refused=lag.refused, missing=missing,
                    detected_at=None if tail else missing+1, detected=detected, late=late,
                    failed_at_eof=True, live_valid=False)


def exercise(directory, pin, principal, capacity=4):
    ctl.require(os.getenv("ONEMARKET_ENV") == "SIM", "SIM required")
    meta = ctl.read_manifest(directory, pin, principal)
    with ctl.verified_history(directory, meta) as stream:
        result = asyncio.run(asyncio.wait_for(distribute(stream, meta, capacity), timeout=60))
    started = monotonic_ns()
    fresh = ctl.replay(directory, pin, principal, recover=True)
    elapsed = monotonic_ns()-started
    ctl.require(fresh["live_valid"] is False and fresh["state_hash"] == result["primary_hash"]
                and fresh["book"]["closed"] is True, "recovery diverged")
    return dict(schema="onemarket.sim.subscribers.v1", label=ctl.LABEL, manifest_hash=pin,
                checkpoint=meta["snapshot_seq"], recovered_hash=fresh["state_hash"],
                recovery_ns=elapsed, **result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("pin")
    parser.add_argument("principal")
    parser.add_argument("--capacity", type=int, default=4)
    args = parser.parse_args()
    try:
        print(json.dumps(exercise(args.directory, args.pin, args.principal, args.capacity), indent=2))
    except (OSError, ValueError, KeyError, asyncio.TimeoutError, subprocess.SubprocessError) as error:
        sys.exit(f"subscriber exercise refused: {error}")
