"""Single-operator SYNTHETIC_REFERENCE practice. Local SIM only."""
from collections import Counter
from contextlib import ExitStack, suppress
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import select
import struct
import subprocess
import tempfile
import time

if __package__:
    from . import amendment, halt
    from .market import _opening_hash, practice
    from .storage import Store
else:
    import amendment
    import halt
    from market import _opening_hash, practice
    from storage import Store


ROOT = Path(__file__).resolve().parents[1]
CONTROLLER = ROOT / "build/tools/sessionctl"
LABEL = "SYNTHETIC_REFERENCE"
HOST = "127.0.0.1"
MAX_BODY = 2048
CONTROLLER_TIMEOUT = 15
ENGINE_ERRORS = (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError,
                 TypeError, AttributeError, OverflowError, struct.error, RecursionError)


class PracticeError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def _require_sim():
    if os.environ.get("ONEMARKET_ENV") != "SIM":
        raise PracticeError(403, "Practice requires ONEMARKET_ENV=SIM.")


def _encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")).encode()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("duplicate field")
    return obj


def _invalid_number(_):
    raise ValueError("integers required")


def _decode(raw):
    return json.loads(raw.decode("utf-8"), object_pairs_hook=_unique,
                      parse_float=_invalid_number, parse_constant=_invalid_number)


def _check(ok):
    if not ok:
        raise ValueError("unverified practice record")


def _instruction(ticket, instruments):
    numbers = {"instrument_id", "price_ticks", "qty_units", "target_order"}
    amend = type(ticket) is dict and ticket.get("action") == "AMEND"
    keys = numbers | {"head", "key", "action"} | ({"side"} if amend else set())
    if (type(ticket) is not dict or set(ticket) != keys
            or type(ticket["head"]) is not str or not re.fullmatch("[0-9a-f]{64}", ticket["head"])
            or type(ticket["key"]) is not str or not re.fullmatch("[a-zA-Z0-9_.:-]{1,128}", ticket["key"])
            or ticket["action"] not in ("BUY", "SELL", "CANCEL", "AMEND")
            or any(type(ticket[k]) is not int or not 0 <= ticket[k] < 2**53 for k in numbers)
            or ticket["instrument_id"] not in instruments):
        raise PracticeError(400, "Invalid practice ticket.")
    if amend:
        if (ticket["side"] not in ("BUY", "SELL") or not ticket["target_order"]
                or not ticket["price_ticks"] or not ticket["qty_units"]):
            raise PracticeError(400, "Amendment requires a side, order number, price and open quantity.")
        return dict(account="TRADER", automated=False, instrument_id=ticket["instrument_id"],
                    key=ticket["key"], action=ticket["side"], price_ticks=ticket["price_ticks"],
                    qty_units=ticket["qty_units"], target_order=0, replaces=ticket["target_order"])
    if ticket["action"] == "CANCEL":
        if ticket["price_ticks"] or ticket["qty_units"] or not ticket["target_order"]:
            raise PracticeError(400, "Cancel requires an order number and zero price and quantity.")
    elif ticket["target_order"] or not ticket["price_ticks"] or not ticket["qty_units"]:
        raise PracticeError(400, "A limit order needs a positive price and quantity.")
    return dict(account="TRADER", automated=False, **{k: v for k, v in ticket.items() if k != "head"})


def _apply_fill(fill, orders, executions):
    """Resolve both sides by instrument and order. An execution ID is opaque."""
    symbol, execution = fill["instrument_id"], fill["id"]
    bid, ask = fill["buy_order_id"], fill["sell_order_id"]
    price, qty = fill["price_ticks"], fill["qty_units"]
    _check(type(execution) is str and execution and execution not in executions
           and all(type(v) is int and v > 0 for v in (symbol, bid, ask, price, qty)))
    buy, sell = orders.get((symbol, bid)), orders.get((symbol, ask))
    _check(buy and sell and buy["side"] == "BUY" and sell["side"] == "SELL"
           and buy["account"] != sell["account"] and buy["price_ticks"] >= price >= sell["price_ticks"]
           and price == (buy if bid < ask else sell)["price_ticks"]
           and qty == min(buy["remaining"], sell["remaining"]))
    executions.add(execution)
    trader = None
    for order in (buy, sell):
        order["filled_units"] += qty
        order["remaining"] -= qty
        order["status"] = "PARTIAL" if order["remaining"] else "FILLED"
        if order["account"] == "TRADER":
            trader = order
    return trader


def _snapshot(instruments, records, head):
    """Project only committed outcomes. Order numbers are instrument-local."""
    orders, trades, rejections = {}, [], []
    events, executions, latest = [], set(), {}

    def event(kind, order, sequence, **details):
        if order["account"] == "TRADER":
            events.append(dict(kind=kind, instrument_id=order["instrument_id"],
                               order_id=order["order_id"], sequence=sequence, **details))

    for index, rec in enumerate(records, 1):
        sequence = rec["sequence"]
        _check(type(sequence) is int and sequence == index
               and len(rec["wave"]["requests"]) == len(rec["decisions"]))
        fills, cursor = rec["trades"], 0
        for q, d in zip(rec["wave"]["requests"], rec["decisions"]):
            _check(type(d["retry"]) is bool)
            if d["retry"]:
                continue
            key = q["instrument_id"], d["order_id"]
            if d["status"] in ("ROUTED", "REPLACED"):
                changed = d["status"] == "REPLACED"
                _check(type(key[0]) is int and key[0] in instruments
                       and type(key[1]) is int and key[1] > latest.get(key[0], 0)
                       and q["action"] in ("BUY", "SELL") and ("replaces" in q) == changed)
                latest[key[0]] = key[1]
                orders[key] = dict(account=q["account"], key=q["key"], instrument_id=key[0], order_id=key[1],
                                   side=q["action"], price_ticks=q["price_ticks"], qty_units=q["qty_units"],
                                   filled_units=0, remaining=q["qty_units"], status="OPEN")
                if changed:
                    old = orders.get((key[0], q["replaces"]))
                    _check(old and type(q["replaces"]) is int and old["account"] == q["account"]
                           and old["side"] == q["action"] and old["remaining"] > 0 and old["order_id"] < key[1])
                    old.update(status="REPLACED", remaining=0, replaced_by=key[1])
                    orders[key]["replaces"] = old["order_id"]
                    event("AMEND", orders[key], sequence, replaces=old["order_id"])
                else:
                    event("OPEN", orders[key], sequence)

                # The newer exchange ID is the incoming order. Consume its
                # executions before another request can cancel or amend it.
                while cursor < len(fills):
                    fill = fills[cursor]
                    if (fill["instrument_id"], max(fill["buy_order_id"], fill["sell_order_id"])) != key:
                        break
                    trader = _apply_fill(fill, orders, executions)
                    if trader:
                        event("FILL", trader, sequence, execution_id=fill["id"])
                        trades.append(dict(id=fill["id"], instrument_id=fill["instrument_id"],
                                           price_ticks=fill["price_ticks"], qty_units=fill["qty_units"],
                                           side=trader["side"]))
                    cursor += 1
            elif d["status"] == "CANCELED":
                order = orders.get(key)
                _check(order and q["action"] == "CANCEL" and type(q["target_order"]) is int
                       and type(key[1]) is int and q["target_order"] == key[1]
                       and order["account"] == q["account"] and order["remaining"] > 0)
                order.update(status="CANCELED", remaining=0)
                event("CANCEL", order, sequence)
            elif q["account"] == "TRADER" and q["action"] in ("BUY", "SELL"):
                rejections.append(dict(instrument_id=q["instrument_id"], side=q["action"],
                                       price_ticks=q["price_ticks"], qty_units=q["qty_units"], status=d["status"]))
        _check(cursor == len(fills))

    # Reproduce the controller's open-order commitment before exposing depth.
    digest = sha256(b"onemarket.open.v1")
    levels = {i: {"BUY": Counter(), "SELL": Counter()} for i in instruments}
    live = 0
    for (instrument, number), order in sorted(orders.items()):
        qty, side, price = order["remaining"], order["side"], order["price_ticks"]
        if qty:
            live += 1
            digest.update(struct.pack("<5Q", instrument, number, int(side == "BUY"), price, qty))
            levels[instrument][side][price] += qty
    last = records[-1]
    _check(live == last["live_orders"] and digest.hexdigest() == last["open_sha256"])
    account, = [a for a in last["accounts"] if a["account"] == "TRADER"]
    own = [{k: v for k, v in o.items() if k != "account"}
           for o in reversed(orders.values()) if o["account"] == "TRADER"]
    depth = [dict(bids=[[p, q] for p, q in sorted(book["BUY"].items(), reverse=True)],
                  asks=[[p, q] for p, q in sorted(book["SELL"].items())]) for book in levels.values()]
    balance = dict(cash_minor=account["cash_minor"], held_minor=account["held_minor"],
                   shares=list(account["shares"]), reserved=list(account["reserved"]))
    snapshot = dict(head=head, account=balance, orders=own, trades=trades[::-1],
                    rejections=rejections[::-1], depth=depth, order_events=events)
    if len(records) > 1:
        decisions = last["decisions"]
        if last["killed"]:
            _check(last["wave"]["kill"] and all(d["status"] == "CANCELED" and not d["retry"] for d in decisions))
            snapshot.update(halted=True, decision=dict(status="HALTED", count=len(decisions), retry=False))
        elif len(decisions) == 1:
            snapshot["decision"] = {k: decisions[0][k] for k in ("status", "order_id", "retry")}
        else:
            _check(decisions and all(d["status"] == "CANCELED" and not d["retry"] for d in decisions))
            snapshot["decision"] = dict(status="CANCELED", count=len(decisions), retry=False)
    return snapshot


def _cancel_requests(instruments, history, previous):
    # Derive the entire scope under the same receipt as the displayed account.
    # A slash keeps internal keys separate from every legal single-ticket key.
    before = _snapshot(instruments, history, previous)
    targets = sorted((o["instrument_id"], o["order_id"]) for o in before["orders"] if o["remaining"])
    if not targets or len(targets) > 512:
        raise PracticeError(409, "Cancel all requires 1 to 512 working orders.")
    return [dict(account="TRADER", automated=False, instrument_id=instrument, action="CANCEL",
                 price_ticks=0, qty_units=0, target_order=number, key=f"cancel/{previous}/{n}")
            for n, (instrument, number) in enumerate(targets)]


class _Worker:
    """One private archive writer. Only one ticket may be outstanding."""

    def __init__(self, folder, head):
        self.process = subprocess.Popen(
            [CONTROLLER, folder / "opening.json", folder / "archive", head, "--stream"],
            cwd=ROOT, env={"ONEMARKET_ENV": "SIM"}, bufsize=0,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        try:
            _check(self._read() == {"ready": head})
        except BaseException:
            self.close()
            raise

    def _read(self):
        # Never block on readline after receiving only a fragment.
        deadline = time.monotonic() + CONTROLLER_TIMEOUT
        line = bytearray()
        pipe = self.process.stdout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([pipe], [], [], remaining)[0]:
                raise TimeoutError("SIM response timeout")
            chunk = os.read(pipe.fileno(), 65536)
            if not chunk:
                raise BrokenPipeError("SIM stream closed")
            line.extend(chunk)
            _check(len(line) <= 8 << 20)
            if b"\n" in chunk:
                break
        _check(line.endswith(b"\n") and line.count(b"\n") == 1)
        return _decode(line)

    def submit(self, head, wave):
        # Keep each write within the size guaranteed writable after select
        # on a POSIX pipe, even when a wave spans several such writes.
        frame = memoryview(_encode(dict(previous=head, wave=wave)) + b"\n")
        _check(len(frame) <= (1 << 20) + 1)
        pipe = self.process.stdin
        deadline = time.monotonic() + CONTROLLER_TIMEOUT
        while frame:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [pipe], [], remaining)[1]:
                raise TimeoutError("SIM request timeout")
            n = os.write(pipe.fileno(), frame[:select.PIPE_BUF])
            if not n:
                raise BrokenPipeError("incomplete SIM frame")
            frame = frame[n:]
        return self._read()["ack"]

    def close(self):
        # EOF lets sessionctl reap its book and spare risk worker. The file
        # retry must wait for the old process to release the archive lock.
        p = self.process
        for pipe in (p.stdin, p.stdout):
            with suppress(OSError):
                pipe.close()
        try:
            p.wait(timeout=2)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


class Practice:
    """One private controller session. Use as a context manager."""

    def __init__(self, market, streaming=False, store=None):
        _require_sim()
        self.opening, self.seed = practice(market)
        self._opening_digest = _opening_hash(self.opening)
        self.instruments = self.opening["instruments"]
        self._store = store
        self._market_digest = sha256(_encode(market)).hexdigest() if store is not None else None
        self._fenced = False
        self._folder = None
        self._temp = None
        self.session_id = None
        self._streaming = streaming
        self._worker = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self._stop_worker()
        if self._temp is not None:
            self._temp.cleanup()
            self._temp = None
        self._folder = self.session_id = None

    def _available(self):
        _require_sim()
        if self._fenced:
            raise PracticeError(503, "Storage uncertain. Stop the server and verify the retained session.")
        if self._store is not None and self._folder is not None:
            try:
                self._store.verify_pointer()
            except (OSError, ValueError) as err:
                self._fenced = True
                self._stop_worker()
                raise PracticeError(503, "Retained metadata changed. Preserve the directory.") from err

    def start(self):
        """Open only a fresh directory or a fully replayed retained session."""
        self._available()
        if self._folder is not None:
            raise PracticeError(409, "Session already started.")
        if self._store is not None:
            try:
                raw = self._store.read()
                if raw is not None:
                    if __package__:
                        from .recovery import reopen
                    else:
                        from recovery import reopen
                    reopen(self, raw)
                    return self.current()
            except (PracticeError,) + ENGINE_ERRORS as err:
                self._fenced = True
                self._stop_worker()
                raise PracticeError(503, "Retained session failed verification. Preserve the directory.") from err
        return self.reset()

    def _persist(self, folder, generation, sequence, head, last, pending):
        if self._store is None:
            return
        if __package__:
            from .recovery import pointer
        else:
            from recovery import pointer
        try:
            self._store.commit(pointer(self, folder, generation, sequence, head, last, pending))
        except ENGINE_ERRORS:
            # A failed directory sync can leave either the old or new pointer
            # on disk. Never run another command against our in-memory guess.
            self._fenced = True
            self._stop_worker()
            raise

    def _stop_worker(self):
        if self._worker is not None:
            self._worker.close()
            self._worker = None

    def _reap_idle(self):
        if self._worker is not None and self._worker.process.poll() is not None:
            self._stop_worker()

    def current(self):
        """Refresh a tab without resetting its portfolio or submitting a ticket."""
        self._available()
        if self._folder is None:
            raise PracticeError(409, "Start a practice session first.")
        try:
            archive = self._folder / "archive"
            current = archive / f"{len(self._records):08d}.json"
            _check(sha256(current.read_bytes()).hexdigest() == self._head)
            snapshot = _snapshot(self.instruments, self._records, self._head)
            if self._pending is not None:
                snapshot["pending"] = self._pending.copy()
            return snapshot
        except ENGINE_ERRORS as err:
            raise PracticeError(503, "Cannot verify the current practice receipt.") from err

    def reset_at(self, body):
        self._available()
        if self._folder is None and not body and self._store is None:
            return self.reset()
        if set(body) != {"head"} or type(body["head"]) is not str:
            raise PracticeError(400, "Reset requires the current receipt.")
        if self._folder is None or body["head"] != self._head:
            raise PracticeError(409, "Stale receipt. Refresh before resetting.")
        return self.reset()

    def _file_submit(self, folder, previous, wave):
        # No request field selects a path, binary, account, environment or rule.
        opening = folder / "opening.json"
        archive = folder / "archive"
        path = folder / "wave.json"
        with open(
                path, "wb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW, 0o600)) as transport:
            transport.write(_encode(wave))
        result = subprocess.run([CONTROLLER, opening, archive, previous, path], cwd=ROOT,
                                env={"ONEMARKET_ENV": "SIM"}, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=CONTROLLER_TIMEOUT, check=True)
        return _decode(result.stdout)

    def _run(self, folder, previous, wave, sequence, history):
        archive = folder / "archive"
        if history and self._worker is not None:
            # The warm worker already verified the prefix at startup. Pin the
            # current tail before allowing another append.
            tail = archive / f"{sequence-1:08d}.json"
            _check(sha256(tail.read_bytes()).hexdigest() == previous)
            try:
                ack = self._worker.submit(previous, wave)
            except OSError:
                # The process may have died on either side of publication.
                self._stop_worker()
                ack = self._file_submit(folder, previous, wave)
        else:
            ack = self._file_submit(folder, previous, wave)
        head, record = ack["head"], ack["record"]
        stored = (archive / f"{sequence:08d}.json").read_bytes()
        _check(stored == _encode(record) and sha256(stored).hexdigest() == head
               and record["schema"] == "onemarket.sim.portfolio.v1" and record["label"] == LABEL
               and record["sequence"] == sequence and record["previous"] == previous
               and record["opening_sha256"] == self._opening_digest
               and record["wave"] == wave and record["killed"] is wave["kill"])
        if not history:
            _check(not record["trades"] and all(d["status"] == "ROUTED" and not d["retry"]
                                                for d in record["decisions"]))
        state = _snapshot(self.instruments, history + [record], head)
        return record, state

    def reset(self):
        self._available()
        if self._store is not None:
            if self._folder is None and self._store.read() is not None:
                raise PracticeError(409, "Resume the existing session first.")
            if self._folder is not None and self._pending is not None:
                raise PracticeError(409, "Resolve the pending ticket before resetting.")
        try:
            # An opening book is deterministic. Fence requests from a prior
            # practice run even if its public receipt hash is identical.
            generation = secrets.token_hex(16)
            with ExitStack() as rollback:
                candidate = None
                if self._store is None:
                    candidate = tempfile.TemporaryDirectory(prefix="onemarket-practice-")
                    rollback.callback(candidate.cleanup)
                    folder = Path(candidate.name)
                    (folder / "opening.json").write_bytes(_encode(self.opening))
                else:
                    folder = self._store.allocate()
                    with open(folder / "opening.json", "xb",
                              opener=lambda p, flags: os.open(p, flags, 0o600)) as opening:
                        opening.write(_encode(self.opening))
                        opening.flush()
                        os.fsync(opening.fileno())
                record, state = self._run(folder, "GENESIS", self.seed, 1, [])
                worker = _Worker(folder, state["head"]) if self._streaming else None
                if worker is not None:
                    rollback.callback(worker.close)
                # Finish fallible cleanup before advancing the retained
                # pointer. A failed close must never revive the old writer.
                self._stop_worker()
                if self._temp is not None:
                    self._temp.cleanup()
                if self._store is not None:
                    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        os.fsync(fd)
                    finally:
                        os.close(fd)
                    self._persist(folder, generation, 1, state["head"], None, None)
                self._temp, self._worker = candidate, worker
                self._folder = folder
                rollback.pop_all()
        except ENGINE_ERRORS as err:
            raise PracticeError(503, "Could not initialize the local SIM controller.") from err
        self._records = [record]
        self.session_id = generation
        self._head = state["head"]
        self._pending = self._last = None
        return state

    def _validate(self, ticket):
        if type(ticket) is dict and ticket.get("action") in ("CANCEL_ALL", "HALT"):
            if (set(ticket) != {"head", "action"} or type(ticket["head"]) is not str or
                    not re.fullmatch("[0-9a-f]{64}", ticket["head"])):
                raise PracticeError(400, "Batch control takes only the previous receipt.")
        else:
            _instruction(ticket, self.instruments)

    def _wave(self, ticket, history):
        if history[-1]["killed"]:
            raise PracticeError(409, "Practice session halted. Start a new session to trade.")
        if ticket["action"] == "HALT":
            return halt.build(self, history, ticket["head"])
        # Preserve a dedicated halt frame and the controller's final closure
        # slot. One controller frame can cancel up to 512 working orders.
        if len(history) >= 1022:
            raise PracticeError(409, "Session capacity reached. Halt trading to release orders.")
        if ticket["action"] == "CANCEL_ALL":
            requests = _cancel_requests(self.instruments, history, ticket["head"])
        elif ticket["action"] == "AMEND":
            # The original receipt is part of the review. A changed head
            # must not turn a previous rejection into a second intent.
            if any(q["account"] == "TRADER" and q["key"] == ticket["key"]
                   for row in history for q in row["wave"]["requests"]):
                raise PracticeError(409, "This amendment key has already been used.")
            before = _snapshot(self.instruments, history, ticket["head"])
            old = amendment.working(before, ticket)
            if not old:
                raise PracticeError(409, "This working order no longer matches the ticket.")
            if (old["price_ticks"], old["remaining"]) == (ticket["price_ticks"], ticket["qty_units"]):
                raise PracticeError(400, "Change the price or open quantity before confirming.")
            requests = [_instruction(ticket, self.instruments)]
        else:
            if ticket["action"] != "CANCEL" and history[-1]["live_orders"] >= 512:
                before = _snapshot(self.instruments, history, ticket["head"])
                if sum(bool(o["remaining"]) for o in before["orders"]) >= 512:
                    raise PracticeError(409, "Cancel working orders before placing more.")
            requests = [_instruction(ticket, self.instruments)]
        return dict(requests=requests, kill=False, close=False)

    def _verify_control(self, ticket, history, record, state):
        if ticket["action"] == "AMEND":
            before = _snapshot(self.instruments, history, ticket["head"])
            amendment.verify(self.instruments, before, ticket, record, state)
        elif ticket["action"] == "HALT":
            halt.verify(halt.before(self, history, ticket["head"]), record, state)
        elif ticket["action"] == "CANCEL_ALL":
            _check(not record["trades"] and not any(o["remaining"] for o in state["orders"])
                   and all(d["status"] == "CANCELED" and not d["retry"] for d in record["decisions"])
                   and state["account"]["held_minor"] == 0 and not any(state["account"]["reserved"]))

    def submit_http(self, ticket):
        """Bind each browser key to one canonical request in this generation."""
        self._available()
        self._validate(ticket)
        if self._folder is None or self._pending is not None or ticket == self._last:
            return self.order(ticket)
        # Exact late redelivery may refer to a fill that was subsequently
        # canceled or to a session that is now halted. Return its disposition
        # alongside the current portfolio. Never rewind the browser's head.
        for idx, record in enumerate(self._records[1:], 1):
            wave = record["wave"]
            if ticket["action"] in ("CANCEL_ALL", "HALT"):
                if (record["previous"] != ticket["head"] or
                        wave["kill"] != (ticket["action"] == "HALT")):
                    continue
            elif not any(q["key"] == ticket["key"] for q in wave["requests"]):
                continue
            if (ticket["head"] != record["previous"] or
                    _encode(self._wave(ticket, self._records[:idx])) != _encode(wave)):
                raise PracticeError(409, "This key belongs to a different request.")
            head = sha256(_encode(record)).hexdigest()
            original = _snapshot(self.instruments, self._records[:idx+1], head)
            latest = self.current()
            latest["prior_receipt"] = dict(head=head, sequence=idx+1, decision=original["decision"])
            return latest
        return self.order(ticket)

    def order(self, ticket):
        self._available()
        self._validate(ticket)
        if self._folder is None:
            raise PracticeError(409, "Start a practice session first.")
        if self._pending is not None and self._pending != ticket:
            raise PracticeError(409, "Retry the pending ticket unchanged.")
        replay = ticket == self._last
        if ticket["head"] != self._head and not replay:
            raise PracticeError(409, "Stale practice receipt. Check the latest session.")
        history = self._records[:-1] if replay else self._records
        wave = self._wave(ticket, history)
        if replay or self._pending is not None:
            self._stop_worker()
        self._reap_idle()
        self._pending = ticket.copy()
        try:
            folder = self._folder
            if not replay:
                self._persist(folder, self.session_id, len(history), self._head, self._last, ticket)
            record, state = self._run(folder, ticket["head"], wave, len(history)+1, history)
            self._verify_control(ticket, history, record, state)
            if replay:
                _check(state["head"] == self._head)
            if state.get("halted"):
                self._stop_worker()
            elif self._streaming and self._worker is None:
                self._worker = _Worker(folder, state["head"])
            if not replay:
                self._persist(folder, self.session_id, len(history)+1, state["head"], ticket, None)
        except ENGINE_ERRORS as err:
            self._stop_worker()
            raise PracticeError(503, "Receipt unavailable. Verify and retry the same ticket.") from err
        self._head = state["head"]
        self._records = history + [record]
        self._last, self._pending = self._pending, None
        return state


def _request_key(path, body):
    if path == "/api/reset":
        return "RESET/" + str(body.get("head", ""))
    if body.get("action") in ("CANCEL_ALL", "HALT"):
        return body["action"] + "/" + str(body.get("head", ""))
    return body.get("key")


def _handler(html, session, markets_html=None):
    class Handler(BaseHTTPRequestHandler):
        # One connection per request. The server serializes access to the session.
        timeout = 5
        server_version = "OneMarket"
        sys_version = ""

        def log_message(self, *args):
            pass  # No order, receipt or browser data in logs.

        def _send(self, status, data):
            if isinstance(data, bytes):
                content_type = "text/html; charset=utf-8"
            else:
                data = _encode(data)
                content_type = "application/json; charset=utf-8"
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "same-origin")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Content-Security-Policy",
                             "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
                             "connect-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
                             "img-src 'self' data:; font-src data:")
            self.end_headers()
            self.wfile.write(data)

        def _local(self):
            authority = HOST if self.server.server_port == 80 else f"{HOST}:{self.server.server_port}"
            return (self.client_address[0] == HOST and self.headers.get_all("Host") == [authority]
                    and (self.command == "GET" and "Origin" not in self.headers
                         or self.headers.get_all("Origin") == ["http://" + authority]))

        def do_GET(self):
            if not self._local():
                self._send(403, {"error": "Local browser required."})
            elif self.path == "/Markets.html" and markets_html is not None:
                self._send(200, markets_html)
            elif self.path != "/":
                self._send(404, {"error": "Page unavailable."})
            else:
                self._send(200, html)

        def _body(self):
            if "Transfer-Encoding" in self.headers or "Content-Encoding" in self.headers:
                raise PracticeError(400, "Encoded requests are unsupported.")
            types = self.headers.get_all("Content-Type", [])
            if len(types) != 1 or not re.fullmatch(r"application/json(?:; *charset=utf-8)?", types[0], re.I):
                raise PracticeError(415, "JSON required.")
            sizes = self.headers.get_all("Content-Length", [])
            if len(sizes) != 1 or not re.fullmatch("[0-9]{1,10}", sizes[0]):
                raise PracticeError(400, "A single body length is required.")
            size = int(sizes[0])
            if size > MAX_BODY:
                raise PracticeError(413, "Request too large.")
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise PracticeError(400, "Incomplete request.")
            try:
                value = _decode(raw)
            except (ValueError, RecursionError) as err:
                raise PracticeError(400, "Malformed JSON.") from err
            if not isinstance(value, dict):
                raise PracticeError(400, "Expected a JSON object.")
            return value

        def do_POST(self):
            try:
                if not self._local():
                    raise PracticeError(403, "Local browser required.")
                if self.path not in ("/api/order", "/api/reset", "/api/session"):
                    raise PracticeError(404, "Unknown operation.")
                body = self._body()
                if self.path != "/api/session" and session.session_id is not None:
                    if self.headers.get_all("X-Practice-Session") != [session.session_id]:
                        raise PracticeError(409, "Practice was reset. Refresh the session.")
                    key = _request_key(self.path, body)
                    if not key or self.headers.get_all("Idempotency-Key") != [key]:
                        raise PracticeError(400, "One matching Idempotency-Key is required.")
                if self.path == "/api/reset":
                    snapshot = session.reset_at(body)
                elif self.path == "/api/session":
                    if body:
                        raise PracticeError(400, "Session takes no parameters.")
                    snapshot = session.current()
                else:
                    snapshot = session.submit_http(body)
            except PracticeError as err:
                body = {"error": str(err)}
                if session._fenced:
                    body["storage_fenced"] = True
                self._send(err.status, body)
            else:
                self._send(200, dict(snapshot, session_id=session.session_id,
                                     retained=session._store is not None, sequence=len(session._records)))

    return Handler


def serve(html_bytes, market, port, retained=None, *, markets_html=None):
    """Run one trusted browser session. No files are served from disk."""
    _require_sim()
    if not isinstance(html_bytes, bytes) or type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("expected HTML bytes and a loopback port")
    with ExitStack() as stack:
        store = stack.enter_context(Store(retained)) if retained is not None else None
        session = stack.enter_context(Practice(market, streaming=True, store=store))
        server = stack.enter_context(HTTPServer((HOST, port), _handler(html_bytes, session, markets_html)))
        session.start()
        server.service_actions = session._reap_idle
        print(f"Local SIM dashboard at http://{HOST}:{server.server_port}/", flush=True)
        server.serve_forever()
