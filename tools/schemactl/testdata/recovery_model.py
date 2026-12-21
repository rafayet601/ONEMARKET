#!/usr/bin/env python3
"""Exhaustive model of the durability and recovery rules of ADR-0005 sections 7, 8.

It is a check of the design, not an implementation. A journal is a list of
records. Each is OK, BAD (present but invalid) or ZERO (never reached the disk).
A power loss lets any subset of the unsynced writes survive, whole or torn.

Checked for every schedule, crash point and surviving subset:
  1. recovery never continues without every acknowledged record;
  2. one crash never causes a refusal, except the two cases that section 8
     names: a torn mark, and a later record surviving an earlier one;
  3. after a crash, damage to any acknowledged record causes a refusal.
The same model with the mark synced after the acknowledgement must break rule 3.
"""
import itertools
import sys

OK, BAD, ZERO = "ok", "bad", "zero"
TORN = "torn"


def recover(records, mark):
    """Apply section 8. Return ("refuse", reason) or ("continue", records kept)."""
    if not isinstance(mark, int):
        return "refuse", "mark"
    k = next((i for i, r in enumerate(records, 1) if r != OK), len(records) + 1)
    if k <= mark:
        return "refuse", "lost"
    if OK in records[k:]:
        return "refuse", "hole"
    return "continue", k - 1


def schedule(groups, mark_before_ack):
    """Yield (synced records, unsynced records, possible marks, acknowledged)."""
    done = 1  # GENESIS and its mark exist before the journal gets its final name
    acked = 1
    old = [1]  # every value the mark may hold after a power loss
    for size in groups:
        for written in range(1, size + 1):
            yield done, written, old, acked
        last = done
        done += size
        yield done, 0, old, acked  # records synced, mark not yet written
        if mark_before_ack:
            yield done, 0, [last, done, TORN], acked  # mark written, not synced
            old = [done]
            yield done, 0, old, acked  # mark synced, not acknowledged
            acked = done
        else:
            acked = done  # the rejected design: acknowledge, sync the mark later
            old = [last, done, TORN]
        yield done, 0, old, acked


def run(mark_before_ack):
    crashes = damages = 0
    broken = {1: 0, 2: 0, 3: 0}
    for groups in itertools.chain.from_iterable(itertools.product((1, 2, 3), repeat=n) for n in (1, 2, 3)):
        for synced, unsynced, marks, acked in schedule(groups, mark_before_ack):
            for tail in itertools.product((OK, BAD, ZERO), repeat=unsynced):
                for mark in marks:
                    crashes += 1
                    records = [OK] * synced + list(tail)
                    verdict, detail = recover(records, mark)
                    if verdict == "continue" and detail < acked:
                        broken[1] += 1
                    if verdict == "refuse" and not (mark == TORN and detail == "mark" or detail == "hole"):
                        broken[2] += 1
                    # Damage acknowledged records after the crash: one, or all from some point on.
                    for at in range(acked):
                        for kind in (BAD, ZERO):
                            for end in (at + 1, len(records)):
                                damages += 1
                                hurt = records[:at] + [kind] * (end - at) + records[end:]
                                if recover(hurt, mark)[0] != "refuse":
                                    broken[3] += 1
    return crashes, damages, broken


def main():
    crashes, damages, broken = run(True)
    _, _, control = run(False)
    print("recovery_model: %d crash states, %d damage cases, violations %s" % (crashes, damages, list(broken.values())))
    print("recovery_model: control, mark synced after acknowledgement, violations %s" % list(control.values()))
    return 0 if not any(broken.values()) and control[3] else 1


if __name__ == "__main__":
    sys.exit(main())
