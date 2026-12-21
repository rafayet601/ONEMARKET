"""Restore the SIM desk from its independent receipt and controller archive.

There is no implicit resubmission: a committed suffix must match the retained
intent exactly, while an uncommitted request is returned for operator review.
"""
from contextlib import contextmanager
import fcntl
from hashlib import sha256
import os
import re
import subprocess
import time

if __package__:
    from . import practice as api
else:
    import practice as api


def pointer(me, folder, session_id, sequence, head, last, pending):
    data = dict(schema="onemarket.sim.desk.v1", label=api.LABEL, generation=folder.name,
                session_id=session_id, sequence=sequence, head=head, last=last, pending=pending,
                market=me._market_digest, opening=me._opening_digest)
    return api._encode(dict(data=data, sha256=sha256(api._encode(data)).hexdigest()))


def _request(me, ticket, records, head):
    me._validate(ticket)
    api._check(ticket["head"] == head)
    return me._wave(ticket, records)


def _validate_last(me, ticket, records, head):
    if len(records) == 1:
        api._check(ticket is None)
        return
    prior, last = records[:-1], records[-1]
    expected = _request(me, ticket, prior, last["previous"])
    api._check(api._encode(last["wave"]) == api._encode(expected))
    me._verify_control(ticket, prior, last, api._snapshot(me.instruments, records, head))


def _read_chain(me, folder, n, confirmed, pending):
    files = sorted((folder / "archive").glob("*.json"))
    api._check(len(files) == n or (pending is not None and len(files) == n + 1))
    records, previous = [], "GENESIS"
    for i, path in enumerate(files, 1):
        raw = path.read_bytes()
        record = api._decode(raw)
        api._check(path.name == f"{i:08d}.json" and raw == api._encode(record)
                   and record["previous"] == previous and record["sequence"] == i
                   and record["label"] == api.LABEL and record["schema"] == "onemarket.sim.portfolio.v1"
                   and record["opening_sha256"] == me._opening_digest and record["wave"]["close"] is False
                   and record["killed"] is record["wave"]["kill"]
                   and (not record["killed"] or i == len(files)))
        if i == 1:
            api._check(api._encode(record["wave"]) == api._encode(me.seed))
        else:
            api._check(all(q["account"] == "TRADER" and q["automated"] is False
                           for q in record["wave"]["requests"]))
        previous = sha256(raw).hexdigest()
        if i == n:
            api._check(previous == confirmed)
        records.append(record)
    return records, previous


@contextmanager
def _stable_archive(folder):
    # An orphaned controller may still be completing its last append after
    # the desk process died. Wait for its writer lock before counting files.
    fd = os.open(folder / "archive", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        deadline = time.monotonic() + api.CONTROLLER_TIMEOUT
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("archive writer still active")
                time.sleep(0.01)
        yield
    finally:
        os.close(fd)


def reopen(me, raw):
    data = api._decode(raw)["data"]
    folder = me._store.folder(data["generation"])
    session_id, n, confirmed = data["session_id"], data["sequence"], data["head"]
    last, pending = data["last"], data["pending"]
    api._check(type(n) is int and 1 <= n <= 1023 and re.fullmatch("[0-9a-f]{32}", session_id)
               and re.fullmatch("[0-9a-f]{64}", confirmed)
               and raw == pointer(me, folder, session_id, n, confirmed, last, pending))
    opening = folder / "opening.json"
    with _stable_archive(folder):
        me._store.check_generation(folder)
        api._check(opening.read_bytes() == api._encode(me.opening))
        records, head = _read_chain(me, folder, n, confirmed, pending)
    _validate_last(me, last, records[:n], confirmed)
    extra = len(records) > n
    if extra:
        _validate_last(me, pending, records, head)
        last, pending = pending, None
    elif pending is not None:
        _request(me, pending, records, confirmed)

    # Both controller paths replay all committed decisions and compare the
    # rebuilt book, account and risk records before acknowledging this head.
    if me._streaming and not records[-1]["killed"] and pending is None:
        me._worker = api._Worker(folder, head)
    else:
        response = subprocess.check_output(
            [api.CONTROLLER, opening, folder / "archive", head], cwd=api.ROOT, env={"ONEMARKET_ENV": "SIM"},
            stdin=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=api.CONTROLLER_TIMEOUT)
        api._check(api._encode(api._decode(response)) == api._encode(dict(head=head, record=records[-1])))
    if extra:
        me._persist(folder, session_id, len(records), head, last, None)
    me._folder, me.session_id, me._records, me._head = folder, session_id, records, head
    me._last, me._pending = last, pending
