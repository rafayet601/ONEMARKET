#!/usr/bin/env python3
"""Generates contracts/events/test-vectors/*.json and maintains samples/manifest.json.

  gen_vectors.py --write   rewrite the files
  gen_vectors.py --check   exit 1 if a file, or a value printed in an ADR, differs

Standard library only, and no code shared with go/ or cpp/. That independence is
the point: the Go and C++ tests check this output with their own implementations.
Inputs and expected errors are written here by hand from the ADRs. Results that
can be computed are computed.

The sample files themselves are written by hand. Only valid.trade-executed
.canonical.json is derived, from valid.trade-executed.json.

SAMPLES below defines the manifest entries for the envelope and its first event.
Entries for other events are added to manifest.json by hand. Both modes start from
the committed manifest, keep every entry in it, and recompute every sha256.
"""
import calendar
import datetime
import hashlib
import json
import os
import re
import struct
import sys
import zlib
from fractions import Fraction

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
EVENTS = os.path.join(ROOT, "contracts", "events")
LABEL = "SYNTHETIC_REFERENCE"
SEED = 20261212
NS = 10**9
INT64_MIN, INT64_MAX, INT128_MIN, INT128_MAX = -(2**63), 2**63 - 1, -(2**127), 2**127 - 1
T0 = 1797048000123456789
ENVELOPE_LIMIT = 65536

# --- Primitives --------------------------------------------------------------


def sha(data):
    return hashlib.sha256(data).hexdigest()


def le64(value):
    return struct.pack("<Q", value)


def domain(name, *parts):
    return hashlib.sha256(name.encode("ascii") + b"\0" + b"".join(parts)).digest()


def crc32c(data):
    """Bit by bit, so that no table can be wrong."""
    crc = 0xFFFFFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = crc >> 1 ^ (0x82F63B78 if crc & 1 else 0)
    return crc ^ 0xFFFFFFFF


def canonical(value):
    """OM-CJSON/1 for values that are already valid."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def occurred_at(ns):
    moment = datetime.datetime(1970, 1, 1) + datetime.timedelta(seconds=ns // NS)
    return moment.strftime("%Y-%m-%dT%H:%M:%S") + ".%09dZ" % (ns % NS)


def nanoseconds(text):
    """Any four-digit year from 1, even outside the allowed range."""
    parts = [int(p) for p in re.split(r"[-T:.Z]", text)[:7]]
    return calendar.timegm(tuple(parts[:6]) + (0, 0, 0)) * NS + parts[6]


# --- canonical-json ----------------------------------------------------------

ACCEPT = [
    ("key-order", '{"b":1,"a":2,"a_b":3,"a1":4}'),
    ("whitespace-nested", ' { "z" : [ 3 , 1 , 2 ] , "a" : { "y" : true , "x" : false } } '),
    ("integers-beyond-2p53", '{"i64_min":%d,"u64_max":%d,"p53p1":%d,"i128_max":%d,"i128_min":%d,"zero":0}'
     % (INT64_MIN, 2**64 - 1, 2**53 + 1, INT128_MAX, INT128_MIN)),
    ("escapes", r'{"s":"q\" b\\ s\/ \b\t\n\f\r \u0001 \u001F <>&"}'),
    ("unicode-raw", r'{"s":"\u09a2\u09be\u0995\u09be \u007f \u2028 \ud83d\ude00"}'),
    ("no-normalization", r'{"composed":"\u00e9","decomposed":"e\u0301"}'),
    ("empty-values", '{"a":[],"o":{},"s":""}'),
    ("depth-32-arrays", '{"a":' + "[" * 31 + "]" * 31 + "}"),
]
REJECT = [
    ("fraction", b'{"a":104.25}', "E_JSON_NUMBER_FORM"),
    ("fraction-zero", b'{"a":10425.0}', "E_JSON_NUMBER_FORM"),
    ("exponent", b'{"a":1e3}', "E_JSON_NUMBER_FORM"),
    ("minus-zero", b'{"a":-0}', "E_JSON_NUMBER_FORM"),
    ("leading-zero", b'{"a":007}', "E_JSON_NUMBER_FORM"),
    ("plus-sign", b'{"a":+1}', "E_JSON_SYNTAX"),
    ("nan", b'{"a":NaN}', "E_JSON_SYNTAX"),
    ("null", b'{"a":null}', "E_JSON_NULL"),
    ("duplicate-key", b'{"a":1,"a":1}', "E_JSON_DUP_KEY"),
    ("duplicate-key-escaped", b'{"a":1,"\\u0061":1}', "E_JSON_DUP_KEY"),
    ("uppercase-key", b'{"A":1}', "E_JSON_KEY"),
    ("non-ascii-key", b'{"\xc3\xa9":1}', "E_JSON_KEY"),
    ("lone-high-surrogate", b'{"s":"\\ud83d"}', "E_JSON_SURROGATE"),
    ("lone-low-surrogate", b'{"s":"\\ude00"}', "E_JSON_SURROGATE"),
    ("invalid-utf8", b'{"s":"\xff"}', "E_JSON_UTF8"),
    ("utf8-encoded-surrogate", b'{"s":"\xed\xa0\x80"}', "E_JSON_UTF8"),
    ("nul-escape", b'{"s":"\\u0000"}', "E_JSON_NUL"),
    ("raw-control", b'{"s":"\t"}', "E_JSON_SYNTAX"),
    ("over-i128", b'{"a":%d}' % 2**127, "E_JSON_RANGE"),
    ("trailing-comma", b'{"a":1,}', "E_JSON_SYNTAX"),
    ("trailing-data", b'{"a":1} x', "E_JSON_SYNTAX"),
    ("top-level-array", b"[1]", "E_JSON_SYNTAX"),
    ("bom", b"\xef\xbb\xbf{}", "E_JSON_SYNTAX"),
    ("depth-33", b'{"a":' * 32 + b"{}" + b"}" * 32, "E_JSON_DEPTH"),
    ("depth-33-arrays", b'{"a":' + b"[" * 32 + b"]" * 32 + b"}", "E_JSON_DEPTH"),
    ("raw-nul", b'{"s":"\0"}', "E_JSON_NUL"),
    ("under-i128", b'{"a":%d}' % (INT128_MIN - 1), "E_JSON_RANGE"),
]
# Valid ingest input that canonical mode refuses.
NOT_CANONICAL = [
    ("whitespace", b'{"a": 1}'),
    ("trailing-newline", b'{"a":1}\n'),
    ("key-order", b'{"b":1,"a":2}'),
    ("escaped-solidus", b'{"s":"\\/"}'),
    ("escaped-letter", b'{"s":"\\u0061"}'),
    ("uppercase-hex", b'{"s":"\\u001F"}'),
]


def canonical_json():
    accept = []
    for name, text in ACCEPT:
        out = canonical(json.loads(text))
        accept.append({"name": name, "input_hex": text.encode("utf-8").hex(), "input": text,
                       "canonical_hex": out.hex(), "canonical": out.decode("utf-8"), "sha256": sha(out)})
    return {
        "label": LABEL,
        "accept": accept,
        "reject": [{"name": n, "input_hex": b.hex(), "error": e} for n, b, e in REJECT],
        "not_canonical": [{"name": n, "input_hex": b.hex(), "error": "E_JSON_NOT_CANONICAL"} for n, b in NOT_CANONICAL],
    }


# --- fixed-point -------------------------------------------------------------

MODES = ("DOWN", "UP", "FLOOR", "CEILING", "HALF_UP", "HALF_EVEN")


def rounded(n, d, mode):
    """Picks a neighbour of the exact quotient by distance and sign."""
    exact = Fraction(n, d)
    low = exact.numerator // exact.denominator
    if low == exact:
        return low
    high = low + 1
    inner, outer = (low, high) if exact > 0 else (high, low)
    middle = low + Fraction(1, 2)
    if mode in ("DOWN", "UP", "FLOOR", "CEILING"):
        return {"DOWN": inner, "UP": outer, "FLOOR": low, "CEILING": high}[mode]
    if exact != middle:
        return low if exact < middle else high
    if mode == "HALF_UP":
        return outer
    return low if low % 2 == 0 else high


def fits(value, low, high):
    return value if low <= value <= high else "E_FP_OVERFLOW"


def minor_units(text, exponent):
    if not 0 <= exponent <= 18:
        return "E_FP_ARGUMENT"
    if not re.fullmatch(r"-?(0|[1-9][0-9]*)(\.[0-9]+)?", text, re.A) or re.fullmatch(r"-0(\.0+)?", text):
        return "E_FP_SYNTAX"
    if len(text.partition(".")[2]) > exponent:
        return "E_FP_PRECISION"
    return fits(int(Fraction(text) * 10**exponent), INT64_MIN, INT64_MAX)


def ticks(text, exponent, tick):
    minor = minor_units(text, exponent)
    if isinstance(minor, str):
        return minor
    return minor // tick if minor % tick == 0 else "E_FP_OFF_TICK"


def fixed_point():
    notional = []
    for price, qty, tick in [(10425, 500, 1), (10425, 500, 5), (1, 1, 1),
                             (INT64_MAX, INT64_MAX, 1), (INT64_MAX, INT64_MAX, 2), (INT64_MAX, INT64_MAX, 3),
                             (INT64_MIN, INT64_MIN, 1), (INT64_MIN, INT64_MIN, 2)]:
        exact = price * qty * tick
        notional.append({"price_ticks": price, "qty_units": qty, "tick_value_minor": tick,
                         "int128": fits(exact, INT128_MIN, INT128_MAX), "int64": fits(exact, INT64_MIN, INT64_MAX)})
    pairs = [(7, 2), (-7, 2), (5, 2), (-5, 2), (1, 3), (-1, 3), (2, 3), (-2, 3), (6, 3), (-6, 3), (0, 5),
             (1172812500, 1000000), (-1172812500, 1000000),
             (INT128_MAX, 2), (INT128_MIN, 1), (INT128_MIN, INT128_MAX), (2**126, INT128_MAX)]
    texts = [(t, 2) for t in ("104.25", "104.2", "104", "0", "0.01", "-1.50", "92233720368547758.07",
                              "92233720368547758.08", "104.250", "104.255", "-0", "-0.00", "+1", "01.00", ".5", "5.",
                              "1e2", " 1", "1,000", "")]
    texts += [("-92233720368547758.08", 2), ("7", 0), ("7.0", 0), ("9.223372036854775807", 18), ("10", 18), ("1", 19)]
    prices = [("104.25", 1), ("104.25", 5), ("104.23", 5), ("104.20", 10), ("-1.50", 5)]
    return {
        "label": LABEL,
        "notional": notional,
        "rounding": [dict([("n", n), ("d", d)] + [(m, rounded(n, d, m)) for m in MODES]) for n, d in pairs],
        "decimal": [{"text": t, "minor_exponent": e, "minor": minor_units(t, e)} for t, e in texts],
        "ticks": [{"text": t, "minor_exponent": 2, "tick_value_minor": v, "price_ticks": ticks(t, 2, v)} for t, v in prices],
        "rounding_errors": [
            {"n": 1, "d": 0, "mode": "DOWN", "error": "E_FP_ARGUMENT"},
            {"n": 1, "d": -1, "mode": "DOWN", "error": "E_FP_ARGUMENT"},
            {"n": 1, "d": 1, "mode": "half_up", "error": "E_FP_ARGUMENT"},
            {"n": 1, "d": 1, "mode": "", "error": "E_FP_ARGUMENT"},
        ],
        "currency": [{"text": t, "error": None if re.fullmatch("[A-Z]{3}", t) else "E_FP_CURRENCY"}
                     for t in ("BDT", "USD", "ZZZ", "bdt", "BD", "BDTX", "B1T", " BDT", "")],
    }


# --- uuidv7 ------------------------------------------------------------------

ID_KEY = domain("onemarket.idkey.v1", le64(SEED))


def uuid7(purpose, source, seq, ns):
    h = domain("onemarket.uuidv7.v1", ID_KEY, purpose.encode(), b"\0", source.encode(), b"\0", le64(seq))
    value = (ns // 10**6) << 80 | 7 << 76 | (seq % 4096) << 64 | 2 << 62
    value |= int.from_bytes(h[:8], "big") & (2**62 - 1)
    text = "%032x" % value
    return "-".join((text[:8], text[8:12], text[12:16], text[16:20], text[20:]))


def uuidv7():
    rows = [("event", "exchange-sim", 918233, T0), ("event", "exchange-sim", 918234, T0),
            ("event", "exchange-sim", 922329, T0), ("correlation", "exchange-sim", 918233, T0),
            ("event", "oms", 918233, T0), ("event", "exchange-sim", 1, 0),
            ("event", "exchange-sim", 2**64 - 1, T0 + 10**6)]
    return {"label": LABEL, "master_seed": SEED, "id_key_hex": ID_KEY.hex(), "vectors": [
        {"domain": d, "source": s, "seq": q, "logical_time_ns": t, "uuid": uuid7(d, s, q, t)} for d, s, q, t in rows]}


# --- prng --------------------------------------------------------------------

M64 = 2**64 - 1


class Prng:
    def __init__(self, state):
        self.s = list(state)
        self.draws = 0

    @classmethod
    def seeded(cls, purpose):
        return cls(struct.unpack("<4Q", domain("onemarket.prng.v1", purpose.encode(), b"\0", le64(SEED))))

    def next(self):
        def rotl(x, k):
            return (x << k | x >> (64 - k)) & M64
        s = self.s
        self.draws += 1
        result = rotl(s[1] * 5 & M64, 7) * 9 & M64
        t = s[1] << 17 & M64
        s[2] ^= s[0]
        s[3] ^= s[1]
        s[1] ^= s[2]
        s[0] ^= s[3]
        s[2] ^= t
        s[3] = rotl(s[3], 45)
        return result

    def bounded(self, n):
        while True:
            x = self.next()
            if x >= 2**64 % n:
                return x % n

    def range(self, low, high):
        span = high - low + 1
        if span == 2**64:
            x = self.next()
            return x - 2**64 if x > INT64_MAX else x
        return low + self.bounded(span)

    def weighted(self, weights):
        r, total = self.bounded(sum(weights)), 0
        for index, weight in enumerate(weights):
            total += weight
            if total > r:
                return index


def prng():
    core = Prng([1, 2, 3, 4])
    streams = []
    for purpose in ("fixture.orders", "workload.arrivals", "fault.injection"):
        r = Prng.seeded(purpose)
        streams.append({"master_seed": SEED, "purpose": purpose, "state_hex_words": ["%016x" % w for w in r.s],
                        "outputs": [r.next() for _ in range(5)]})

    def sample(purpose, count, arguments, draw):
        r = Prng.seeded(purpose)
        values = [draw(r) for _ in range(count)]
        return dict([("master_seed", SEED), ("purpose", purpose)] + arguments + [("values", values), ("draws_consumed", r.draws)])

    r = Prng.seeded("fixture.shuffle")
    items = list(range(10))
    for i in range(9, 0, -1):
        j = r.bounded(i + 1)
        items[i], items[j] = items[j], items[i]
    return {
        "label": LABEL,
        "core": {"state": [1, 2, 3, 4], "outputs": [core.next() for _ in range(6)]},
        "streams": streams,
        "bounded": [sample("fixture.orders", 8, [("n", n)], lambda r, n=n: r.bounded(n)) for n in (1, 6, 1000, 2**63 + 1)],
        "shuffle": {"master_seed": SEED, "purpose": "fixture.shuffle", "n": 10, "result": items},
        "range": [sample("fixture.range", 6, [("lo", a), ("hi", b)], lambda r, a=a, b=b: r.range(a, b))
                  for a, b in ((-3, 3), (5, 5), (INT64_MIN, INT64_MAX), (INT64_MIN, 0))],
        "chance": [sample("fixture.chance", 8, [("num", a), ("den", b)], lambda r, a=a, b=b: r.bounded(b) < a)
                   for a, b in ((3, 10), (0, 1), (1, 1))],
        "weighted": [sample("fixture.weighted", 8, [("weights", w)], lambda r, w=w: r.weighted(w))
                     for w in ([1, 2, 3], [0, 5, 0, 5], [2**63, 2**63 - 1])],
        "errors": [
            {"call": "bounded", "arguments": [0], "error": "E_PRNG_ARGUMENT"},
            {"call": "range", "arguments": [1, 0], "error": "E_PRNG_ARGUMENT"},
            {"call": "chance", "arguments": [0, 0], "error": "E_PRNG_ARGUMENT"},
            {"call": "chance", "arguments": [2, 1], "error": "E_PRNG_ARGUMENT"},
            {"call": "weighted", "arguments": [], "error": "E_PRNG_ARGUMENT"},
            {"call": "weighted", "arguments": [0, 0], "error": "E_PRNG_ARGUMENT"},
            {"call": "weighted", "arguments": [2**64 - 1, 1], "error": "E_PRNG_ARGUMENT"},
        ],
    }


# --- rule-pack ---------------------------------------------------------------


def pack(name, scope, effective_from, blocked_by, rules):
    return {"schema": "onemarket.rule_pack.v1", "name": name, "revision": 1, "scope": scope, "label": LABEL,
            "effective_from": effective_from, "blocked_by": blocked_by, "requires": [], "rules": rules}


PACKS = [
    pack("syn-market-base", "market", "2026-01-01", [], {
        "tick_rules": [{"tick_rule_version": "syn-tick-1", "currency": "BDT", "minor_exponent": 2,
                        "tick_value_minor": 1, "price_increment_ticks": 1}],
        "lot_rules": [{"lot_rule_version": "syn-lot-1", "lot_size_units": 1}]}),
    pack("syn-settlement-t1-inactive", "settlement", "9999-12-31", ["U-006"], {"settlement_cycle_business_days": 1}),
    pack("syn-scrip-netting-inactive", "settlement", "9999-12-31", ["U-007"], {"scrip_netting_enabled": True}),
]
BASE_PACK_ID = "sha256:" + sha(canonical(PACKS[0]))


def rule_pack():
    return {"label": LABEL, "packs": [
        {"pack": p, "canonical": canonical(p).decode(), "rule_set_id": "sha256:" + sha(canonical(p))} for p in PACKS]}


# --- journal -----------------------------------------------------------------

EPOCH = 1


def envelope(schema, source, payload, correlation):
    return {"schema": schema, "event_id": uuid7("event", source, 1, T0), "source": source, "source_seq": 1,
            "business_date": "2026-12-12", "occurred_at": occurred_at(T0), "rule_set_id": BASE_PACK_ID,
            "correlation_id": correlation, "payload": payload}


def journal():
    correlation = uuid7("correlation", "oms", 1, T0)
    start = T0 - T0 % NS
    contents = [
        (1, start, {"schema": "onemarket.run_config.v1", "label": LABEL, "source": "exchange-sim", "master_seed": SEED,
                    "start_time_ns": start, "business_date": "2026-12-12", "rule_set_ids": [BASE_PACK_ID],
                    "inputs": [], "service": {}}),
        (2, T0, envelope("onemarket.testvector.input.v1", "oms", {"note": LABEL}, correlation)),
        (3, T0, envelope("onemarket.trade.executed.v1", "exchange-sim", {
            "trade_id": "SIM-1", "instrument_id": 123456, "buy_order_id": "E-201", "sell_order_id": "E-198",
            "price_ticks": 10425, "qty_units": 500}, correlation)),
    ]
    config_id = hashlib.sha256(canonical(contents[0][2])).digest()
    chain = [domain("onemarket.journal.v1", config_id)]
    records, rows = [], []
    for seq, (kind, ns, value) in enumerate(contents, 1):
        payload = canonical(value)
        head = struct.pack("<IHHQqI", len(payload), kind, 1, seq, ns, EPOCH)
        crc = crc32c(head + payload)
        record = head + struct.pack("<I", crc) + payload
        chain.append(hashlib.sha256(chain[-1] + record).digest())
        records.append(record + bytes(-len(record) % 8))
        rows.append({"record_type": kind, "local_seq": seq, "logical_time_ns": ns, "writer_epoch": EPOCH,
                     "payload": payload.decode(), "payload_len": len(payload), "crc32c": "%08x" % crc, "record_sha256": sha(record)})

    layouts = []
    for capacity in (4096, 1024):
        segments, pending, first, used = [], list(records), 1, 0
        while pending:
            head = struct.pack("<8sHHIQQ32s32sQ20x", b"OMJRNL01", 1, 128, 0, len(segments), first, chain[first - 1], config_id, capacity)
            body = head + struct.pack("<I", crc32c(head))
            while pending and len(body) + len(pending[0]) <= capacity:
                body += pending.pop(0)
                first += 1
            used = len(body)
            full = body + bytes(capacity - used)
            segments.append({"file": "%016d.journal" % len(segments), "sha256": sha(full), "nonzero_prefix_hex": full.rstrip(b"\0").hex()})
        layouts.append({"segment_capacity": capacity, "used_bytes_in_last_segment": used,
                        "journal_hash": chain[-1].hex(), "segments": segments})

    state = canonical({"schema": "onemarket.testvector.state.v1", "last_local_seq": 3, "last_logical_time_ns": T0,
                       "next_source_seq": 2, "trades": [{"trade_id": "SIM-1", "qty_units": 500}]})
    snap = struct.pack("<8sHHIQ32s32s32sQ4x", b"OMSNAP01", 1, 136, 0, 3, chain[3], config_id,
                       hashlib.sha256(state).digest(), len(state))
    snap += struct.pack("<I", crc32c(snap)) + state
    marks = []
    for seq in (1, 3):
        mark = struct.pack("<8sHHIQ32s4x", b"OMDMRK01", 1, 64, 0, seq, chain[seq])
        marks.append({"local_seq": seq, "chain": chain[seq].hex(), "hex": (mark + struct.pack("<I", crc32c(mark))).hex()})
    return {
        "label": LABEL, "config_id": config_id.hex(), "chain": [c.hex() for c in chain], "records": rows, "layouts": layouts,
        "state": {"canonical": state.decode(), "state_hash": sha(state)},
        "snapshot": {"file": "snap-%020d.omsnap" % 3, "hex": snap.hex(), "sha256": sha(snap)},
        "durable_marks": marks,
    }


# --- durable-mark-negative ---------------------------------------------------


def durable_mark_negative():
    """Marks for the journal.v1.json stream that a reader must refuse.

    Each names its defect. All but the size and crc cases are resealed, so that the
    checksum cannot hide a missing check.
    """
    chain = [bytes.fromhex(c) for c in journal()["chain"]]

    def mark(seq=3, link=None, magic=b"OMDMRK01", version=1, length=64, zero1=0, zero2=0):
        link = chain[seq] if link is None else link
        body = struct.pack("<8sHHIQ32sI", magic, version, length, zero1, seq, link, zero2)
        return body + struct.pack("<I", crc32c(body))

    good = mark()
    body, crc = good[:60], good[60:]
    flipped = bytearray(good)
    flipped[24] ^= 1
    cases = [
        ("empty-file", "size", b""),
        ("one-byte-short", "size", good[:63]),
        ("one-byte-long", "size", good + b"\0"),
        ("snapshot-magic", "magic", mark(magic=b"OMSNAP01")),
        ("version-0", "version", mark(version=0)),
        ("version-2", "version", mark(version=2)),
        ("length-field-60", "length", mark(length=60)),
        ("length-field-0", "length", mark(length=0)),
        ("reserved-12-low", "reserved", mark(zero1=1)),
        ("reserved-12-high", "reserved", mark(zero1=1 << 31)),
        ("reserved-56-low", "reserved", mark(zero2=1)),
        ("reserved-56-high", "reserved", mark(zero2=1 << 31)),
        ("crc-bit-flipped", "crc", body + bytes([crc[0] ^ 1]) + crc[1:]),
        ("crc-big-endian", "crc", body + crc[::-1]),
        ("crc-zlib-polynomial", "crc", body + struct.pack("<I", zlib.crc32(body))),
        ("chain-bit-flipped-not-resealed", "crc", bytes(flipped)),
        ("sequence-0", "sequence", mark(0)),
        ("sequence-past-journal", "sequence", mark(4, chain[3])),
        ("sequence-uint64-max", "sequence", mark(2**64 - 1, chain[3])),
        ("sequence-2-inside-group", "boundary", mark(2)),
        ("chain-of-previous-record", "chain", mark(3, chain[2])),
        ("chain-of-genesis-at-3", "chain", mark(3, chain[1])),
    ]
    if good.hex() != journal()["durable_marks"][1]["hex"]:
        raise SystemExit("mark builder disagrees with journal.v1.json")
    return {"label": LABEL, "journal": "journal.v1.json",
            "cases": [{"name": n, "defect": d, "hex": raw.hex()} for n, d, raw in cases]}


# --- envelope-fields ---------------------------------------------------------


def envelope_fields():
    times = [("1970-01-01T00:00:00.000000000Z", None), ("2026-12-12T04:00:00.123456789Z", None),
             ("2028-02-29T23:59:59.999999999Z", None), ("2262-04-11T23:47:16.854775807Z", None),
             ("2262-04-11T23:47:16.854775808Z", "E_FIELD_RANGE"), ("9999-12-31T23:59:59.999999999Z", "E_FIELD_RANGE"),
             ("1969-12-31T23:59:59.999999999Z", "E_FIELD_RANGE"),
             ("2026-02-30T00:00:00.000000000Z", "E_FIELD_CALENDAR"), ("2100-02-29T00:00:00.000000000Z", "E_FIELD_CALENDAR"),
             ("0000-01-01T00:00:00.000000000Z", "E_FIELD_CALENDAR"),
             ("2026-13-01T00:00:00.000000000Z", "E_FIELD_FORMAT"), ("2026-12-31T23:59:60.000000000Z", "E_FIELD_FORMAT"),
             ("2026-12-12T24:00:00.000000000Z", "E_FIELD_FORMAT"), ("2026-12-12T04:00:00.123Z", "E_FIELD_FORMAT"),
             ("2026-12-12T04:00:00,123456789Z", "E_FIELD_FORMAT"), ("2026-12-12T04:00:00.123456789z", "E_FIELD_FORMAT"),
             ("2026-12-12T04:00:00.123456789+00:00", "E_FIELD_FORMAT"), ("", "E_FIELD_FORMAT")]
    for text, error in times:
        if error is None and not (0 <= nanoseconds(text) <= INT64_MAX and occurred_at(nanoseconds(text)) == text):
            raise SystemExit("bad time vector " + text)
        if error == "E_FIELD_RANGE" and 0 <= nanoseconds(text) <= INT64_MAX:
            raise SystemExit("time vector is in range " + text)
    dates = [("2026-12-12", None), ("2028-02-29", None), ("0001-01-01", None), ("9999-12-31", None),
             ("0000-01-01", "E_FIELD_CALENDAR"), ("0000-02-29", "E_FIELD_CALENDAR"), ("2026-02-30", "E_FIELD_CALENDAR"),
             ("2100-02-29", "E_FIELD_CALENDAR"), ("2026-04-31", "E_FIELD_CALENDAR"),
             ("2026-00-10", "E_FIELD_FORMAT"), ("2026-13-01", "E_FIELD_FORMAT"), ("2026-12-32", "E_FIELD_FORMAT"),
             ("2026-1-01", "E_FIELD_FORMAT"), ("20261212", "E_FIELD_FORMAT"), ("2026-12-12\n", "E_FIELD_FORMAT")]
    for text, error in dates:
        year, month, day = [int(p) for p in text.split("-")] if text.count("-") == 2 else (0, 0, 0)
        exists = year >= 1 and 1 <= month <= 12 and 1 <= day <= calendar.monthrange(year, month)[1]
        if exists != (error is None) and error != "E_FIELD_FORMAT":
            raise SystemExit("bad date vector " + text)
    empty = b'{"a":""}'
    size = ENVELOPE_LIMIT
    return {
        "label": LABEL,
        "occurred_at": [{"text": t, "ns": None if e else nanoseconds(t), "error": e} for t, e in times],
        "business_date": [{"text": t, "error": e} for t, e in dates],
        # The input is prefix, then fill repeated, then suffix.
        "envelope_size": [{"prefix": '{"a":"', "fill": "x", "fill_count": n - len(empty), "suffix": '"}', "bytes": n, "error": e}
                          for n, e in ((size, None), (size + 1, "E_JSON_SIZE"))],
    }


# --- samples -----------------------------------------------------------------

VALID, CANONICAL = "valid.trade-executed.json", "valid.trade-executed.canonical.json"
LEXICAL, SCHEMA, SEMANTIC = "lexical", "schema", "semantic"
SAMPLES = [
    (VALID, None, None, "Spec example with complete identifiers. Ingest form: not canonical, canonicalizes to the next file."),
    (CANONICAL, None, None, "Canonical bytes, no trailing newline."),
    ("valid.trade-executed.integers-beyond-2p53.canonical.json", None, None,
     "uint64 and int64 maxima. A parser that routes through double corrupts this file."),
    ("invalid.float-price.json", LEXICAL, "E_JSON_NUMBER_FORM", "price_ticks is 104.25."),
    ("invalid.float-price-integral.json", LEXICAL, "E_JSON_NUMBER_FORM",
     "price_ticks is 10425.0. JSON Schema \"integer\" accepts this; only the lexer rejects it."),
    ("invalid.exponent-quantity.json", LEXICAL, "E_JSON_NUMBER_FORM", "qty_units is 5e2. JSON Schema accepts this; the lexer rejects it."),
    ("invalid.duplicate-key.json", LEXICAL, "E_JSON_DUP_KEY", "source_seq appears twice."),
    ("invalid.null-correlation-id.json", LEXICAL, "E_JSON_NULL", "null is forbidden everywhere."),
    ("invalid.missing-source-seq.json", SCHEMA, "E_FIELD_MISSING", "source_seq is required."),
    ("invalid.source-seq-zero.json", SCHEMA, "E_FIELD_RANGE", "source_seq starts at 1."),
    ("invalid.source-seq-over-uint64.json", SCHEMA, "E_FIELD_RANGE", "source_seq is 2^64."),
    ("invalid.string-price.json", SCHEMA, "E_FIELD_TYPE", "Integers are JSON numbers, not strings."),
    ("invalid.zero-quantity.json", SCHEMA, "E_FIELD_RANGE", "An execution has qty_units of at least 1."),
    ("invalid.missing-payload-trade-id.json", SCHEMA, "E_FIELD_MISSING", "payload.trade_id is required."),
    ("invalid.bad-rule-set-id.json", SCHEMA, "E_FIELD_FORMAT", "rule_set_id digest is truncated."),
    ("invalid.uppercase-rule-set-id.json", SCHEMA, "E_FIELD_FORMAT", "rule_set_id digest must be lowercase hex."),
    ("invalid.event-id-not-v7.json", SCHEMA, "E_FIELD_FORMAT", "event_id carries version nibble 4."),
    ("invalid.occurred-at-millis.json", SCHEMA, "E_FIELD_FORMAT", "occurred_at needs exactly nine fractional digits."),
    ("invalid.occurred-at-offset.json", SCHEMA, "E_FIELD_FORMAT", "occurred_at must be UTC with Z."),
    ("invalid.unknown-field.json", SCHEMA, "E_FIELD_UNKNOWN",
     "Local monotonic receive time must not enter an envelope; the producer schema is closed."),
    ("invalid.schema-without-version.json", SCHEMA, "E_FIELD_FORMAT", "schema name lacks a major version."),
    ("invalid.business-date-impossible.json", SEMANTIC, "E_FIELD_CALENDAR", "2026-02-30 matches the pattern but is not a calendar date."),
    ("invalid.business-date-year-zero.json", SEMANTIC, "E_FIELD_CALENDAR", "0000-01-01 matches the pattern, but year 0000 is not accepted."),
    ("invalid.occurred-at-impossible.json", SEMANTIC, "E_FIELD_CALENDAR", "2026-02-30 matches the pattern but is not a calendar date."),
    ("invalid.occurred-at-before-1970.json", SEMANTIC, "E_FIELD_RANGE", "One nanosecond before 1970."),
    ("invalid.occurred-at-after-int64.json", SEMANTIC, "E_FIELD_RANGE", "One nanosecond past the largest int64 count."),
]


def read_sample(name):
    with open(os.path.join(EVENTS, "samples", name), "rb") as handle:
        return handle.read()


def manifest():
    """The committed manifest with the SAMPLES entries and every sha256 refreshed.

    Entries that SAMPLES does not define keep their text and place. A manifest that
    cannot be read stops the script: starting from nothing would drop them.
    """
    old = json.loads(read_sample("manifest.json"))
    if set(old) != {"label", "samples"} or old["label"] != LABEL:
        raise SystemExit("samples/manifest.json: want exactly label %s and samples" % LABEL)
    listed = [entry["file"] for entry in old["samples"]]
    present = {n for n in os.listdir(os.path.join(EVENTS, "samples")) if n != "manifest.json" and not n.startswith(".")}
    known = set(listed) | {sample[0] for sample in SAMPLES}
    if len(set(listed)) != len(listed) or known != present | {CANONICAL}:
        raise SystemExit("samples/manifest.json: repeated entries, or entries and files differ: %s" % sorted(known ^ present))
    entries = {entry["file"]: entry for entry in old["samples"]}
    for name, layer, error, reason in SAMPLES:
        entries[name] = {"file": name, "expect": "invalid" if layer else "valid", "rejected_by": layer, "error": error,
                         "reason": reason}
    for name, entry in entries.items():
        entry["sha256"] = sha(canonical_sample() if name == CANONICAL else read_sample(name))
    return {"label": LABEL, "samples": list(entries.values())}


def canonical_sample():
    return canonical(json.loads(read_sample(VALID)))


# --- Driver ------------------------------------------------------------------


def outputs():
    """Return {path below contracts/events: bytes}."""
    files = {"test-vectors/canonical-json.v1.json": canonical_json(), "test-vectors/fixed-point.v1.json": fixed_point(),
             "test-vectors/uuidv7.v1.json": uuidv7(), "test-vectors/prng.v1.json": prng(),
             "test-vectors/rule-pack.v1.json": rule_pack(), "test-vectors/journal.v1.json": journal(),
             "test-vectors/envelope-fields.v1.json": envelope_fields(),
             "test-vectors/durable-mark-negative.v1.json": durable_mark_negative(), "samples/manifest.json": manifest()}
    out = {name: (json.dumps(value, indent=2) + "\n").encode("ascii") for name, value in files.items()}
    out["samples/" + CANONICAL] = canonical_sample()
    return out


def adr_quotes():
    """Return {ADR file prefix: lines or values that its text must contain}.

    Only what the ADRs print. ADR-0005 section 11 leaves the segment, snapshot and
    mark bytes, the config_id and the intermediate chain values to journal.v1.json,
    which the file comparison covers.
    """
    j, cj, fp, rp, ids, p = journal(), canonical_json(), fixed_point(), rule_pack(), uuidv7(), prng()
    size = next(v["bytes"] for v in envelope_fields()["envelope_size"] if v["error"] is None)

    quotes2 = ["{:,} bytes".format(size), "%d in total" % len(cj["reject"]), ids["id_key_hex"], sha(canonical_sample())]
    for v in cj["accept"]:
        quotes2 += [v["sha256"]] + ([v["input"]] if len(v["input"]) < 250 and "[[[" not in v["input"] else [])
        if v["name"] == "unicode-raw":
            quotes2.append(v["canonical_hex"])
        elif "[[[" not in v["canonical"]:
            quotes2.append(v["canonical"])
    for v in cj["reject"]:
        quotes2.append("| %s | `%s` | `%s` |" % (v["name"], v["input_hex"], v["error"]) if len(v["input_hex"]) < 100
                       else "| %s | " % v["name"])
    quotes2 += ["| %d | `%s` | `%s` | %d | %d | `%s` |" % (i, v["domain"], v["source"], v["seq"], v["logical_time_ns"], v["uuid"])
                for i, v in enumerate(ids["vectors"], 1)]

    def cells(*values):
        return "| %s |" % " | ".join(str(v) for v in values)

    # ADR-0003 section 8 prints the first 13 rounding rows and the first 20 decimals.
    quotes3 = [cells(*v.values()) for v in fp["notional"]] + [cells(*v.values()) for v in fp["rounding"][:13]]
    spelled = {" 1": "(space)1", "": "(empty)"}
    quotes3 += [cells(spelled.get(v["text"], "`%s`" % v["text"]), v["minor"]) for v in fp["decimal"][:20]]
    quotes3 += [cells("`%s`" % v["text"], v["tick_value_minor"], v["price_ticks"]) for v in fp["ticks"]]

    quotes4 = [line for v in rp["packs"] for line in (v["canonical"], v["rule_set_id"])]

    quotes5 = ["0x%08X" % crc32c(b"123456789"), j["layouts"][0]["journal_hash"], ", ".join(map(str, p["core"]["outputs"]))]
    quotes5 += [cells(r["record_type"], r["local_seq"], r["writer_epoch"], r["payload_len"], "`0x%s`" % r["crc32c"])
                for r in j["records"]]
    quotes5 += [cells("`%s`" % v["purpose"], "<br>".join("`%s`" % w for w in v["state_hex_words"]),
                      "<br>".join(map(str, v["outputs"]))) for v in p["streams"]]
    quotes5 += [cells("`%s`" % v["purpose"], v["n"], ", ".join(map(str, v["values"])), v["draws_consumed"]) for v in p["bounded"]]
    quotes5.append(str(p["shuffle"]["result"]))
    return {"ADR-0002": quotes2, "ADR-0003": quotes3, "ADR-0004": quotes4, "ADR-0005": quotes5}


def main():
    if sys.argv[1:] not in (["--write"], ["--check"]):
        raise SystemExit(__doc__)
    files = outputs()
    if sys.argv[1] == "--write":
        for name, data in files.items():
            with open(os.path.join(EVENTS, name), "wb") as handle:
                handle.write(data)
        return 0
    wrong = []
    for name, data in files.items():
        path = os.path.join(EVENTS, name)
        if not os.path.exists(path) or open(path, "rb").read() != data:
            wrong.append("contracts/events/%s differs from the generator" % name)
    for name in sorted(os.listdir(os.path.join(EVENTS, "test-vectors"))):
        if "test-vectors/" + name not in files and not name.startswith("."):
            wrong.append("contracts/events/test-vectors/%s is not generated here" % name)
    quoted = 0
    folder = os.path.join(ROOT, "adr")
    for prefix, quotes in adr_quotes().items():
        name = next(n for n in sorted(os.listdir(folder)) if n.startswith(prefix))
        with open(os.path.join(folder, name), encoding="utf-8") as handle:
            text = handle.read()
        quoted += len(quotes)
        wrong += ["adr/%s does not contain %s" % (name, q) for q in quotes if q not in text]
    for line in wrong:
        print(line, file=sys.stderr)
    if not wrong:
        total = len(json.loads(files["samples/manifest.json"])["samples"])
        print("gen_vectors: ok (%d files, %d ADR quotes, %d samples of which %d are defined here)"
              % (len(files), quoted, total, len(SAMPLES)))
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
