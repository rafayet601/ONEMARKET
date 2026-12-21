#!/usr/bin/env python3
"""Transcribes contracts/events test vectors and samples into a C++ header.

Copies only. Numbers are kept as their source text and hex stays hex, so every
expectation in the header is one written by the contract owner, never one
derived here. An unexpected or missing member is an error.

  gen_vectors.py <contracts/events> --header FILE
  gen_vectors.py <contracts/events> --corpus DIR    fuzz seeds, one file each
"""
import argparse
import hashlib
import json
import os

MODES = ("DOWN", "UP", "FLOOR", "CEILING", "HALF_UP", "HALF_EVEN")


def literal(value):
    """A std::string_view over the exact bytes. Octal escapes cannot run on."""
    data = value if isinstance(value, bytes) else value.encode("utf-8")
    body = "".join(
        chr(b) if 0x20 <= b < 0x7F and b not in b'"\\?' else "\\%03o" % b for b in data
    )
    return 'std::string_view{"%s", %d}' % (body, len(data))


def row(*fields):
    return "{%s}" % ", ".join(fields)


def many(values):
    return "{{%s}}" % ", ".join(literal(v) for v in values)


def members(node, *names):
    if set(node) != set(names):
        raise SystemExit("unexpected members %s, want %s" % (sorted(node), sorted(names)))
    return [node[name] for name in names]


def table(kind, name, rows):
    return "inline constexpr %s %s[] = {\n%s};\n" % (kind, name, "".join("    %s,\n" % r for r in rows))


def scalar(kind, name, value):
    return "inline constexpr %s %s = %s;\n" % (kind, name, value)


class Contracts:
    def __init__(self, root):
        self.root = root

    def read(self, *parts):
        with open(os.path.join(self.root, *parts), "rb") as handle:
            return handle.read()

    def vectors(self, name):
        # parse_int=str keeps 64-bit and 128-bit values exactly as written.
        return json.loads(self.read("test-vectors", name).decode("utf-8"), parse_int=str)

    def samples(self):
        _, samples = members(json.loads(self.read("samples", "manifest.json").decode("utf-8")), "label", "samples")
        for sample in samples:
            yield members(sample, "file", "expect", "rejected_by", "error", "reason", "sha256")


def canonical_json(c):
    _, accept, reject, strict = members(c.vectors("canonical-json.v1.json"), "label", "accept", "reject", "not_canonical")
    names = ("name", "input_hex", "input", "canonical_hex", "canonical", "sha256")
    yield table("JsonAccept", "kJsonAccept", [row(*map(literal, members(v, *names))) for v in accept])
    yield table("JsonReject", "kJsonReject", [row(*map(literal, members(v, "name", "input_hex", "error"))) for v in reject])
    yield table("JsonReject", "kNotCanonical", [row(*map(literal, members(v, "name", "input_hex", "error"))) for v in strict])


def envelope_fields(c):
    _, times, dates, sizes = members(c.vectors("envelope-fields.v1.json"),
                                    "label", "occurred_at", "business_date", "envelope_size")
    for name, items, keys in (("kTimes", times, ("text", "ns", "error")),
                              ("kDates", dates, ("text", "error")),
                              ("kSizes", sizes, ("prefix", "fill", "fill_count", "suffix", "bytes", "error"))):
        yield table("std::array<Text, %d>" % len(keys), name, [
            many([x or "" for x in members(v, *keys)]) for v in items])


def fixed_point(c):
    _, notional, rounding, decimal, ticks, errors, currencies = members(
        c.vectors("fixed-point.v1.json"), "label", "notional", "rounding", "decimal", "ticks", "rounding_errors", "currency")
    yield table("CurrencyRow", "kCurrencies", [row(literal(v["text"]), literal(v["error"] or "")) for v in currencies])
    yield table("RoundError", "kRoundErrors", [row(*map(literal, members(v, "n", "d", "mode", "error"))) for v in errors])
    names = ("price_ticks", "qty_units", "tick_value_minor", "int128", "int64")
    yield table("NotionalRow", "kNotional", [row(*map(literal, members(v, *names))) for v in notional])
    rows = []
    for v in rounding:
        n, d, *results = members(v, "n", "d", *MODES)
        rows.append(row(literal(n), literal(d), many(results)))
    yield scalar("std::array<std::string_view, 6>", "kRoundingModes", many(MODES))
    yield table("RoundingRow", "kRounding", rows)
    names = ("text", "minor_exponent", "minor")
    yield table("DecimalRow", "kDecimal", [row(*map(literal, members(v, *names))) for v in decimal])
    names = ("text", "minor_exponent", "tick_value_minor", "price_ticks")
    yield table("TicksRow", "kTicks", [row(*map(literal, members(v, *names))) for v in ticks])


def prng(c):
    _, core, streams, bounded, shuffle, ranges, chances, weighted, errors = members(
        c.vectors("prng.v1.json"), "label", "core", "streams", "bounded", "shuffle", "range", "chance", "weighted", "errors")
    rows = []
    for call, cases, args in (("range", ranges, ("lo", "hi")), ("chance", chances, ("num", "den")),
                              ("weighted", weighted, ("weights",))):
        for v in cases:
            seed, purpose, *params, values, draws = members(
                v, "master_seed", "purpose", *args, "values", "draws_consumed")
            if call == "weighted":
                params = params[0]
            if call == "chance":
                values = ["1" if b else "0" for b in values]
            rows.append(row(literal(call), literal(seed), literal(purpose), many(params), str(len(params)),
                            many(values), str(len(values)), literal(draws)))
    yield table("Distribution", "kDistributions", rows)
    rows = []
    for v in errors:
        call, args, code = members(v, "call", "arguments", "error")
        rows.append(row(literal(call), many(args), str(len(args)), literal(code)))
    yield table("DistributionError", "kDistributionErrors", rows)
    state, outputs = members(core, "state", "outputs")
    yield table("std::string_view", "kPrngCoreState", map(literal, state))
    yield table("std::string_view", "kPrngCoreOutputs", map(literal, outputs))
    rows = []
    for v in streams:
        seed, purpose, words, outputs = members(v, "master_seed", "purpose", "state_hex_words", "outputs")
        rows.append(row(literal(seed), literal(purpose), many(words), many(outputs)))
    yield table("PrngStream", "kPrngStreams", rows)
    rows = []
    for v in bounded:
        seed, purpose, n, values, draws = members(v, "master_seed", "purpose", "n", "values", "draws_consumed")
        rows.append(row(literal(seed), literal(purpose), literal(n), many(values), literal(draws)))
    yield table("PrngBounded", "kPrngBounded", rows)
    seed, purpose, n, result = members(shuffle, "master_seed", "purpose", "n", "result")
    yield scalar("PrngShuffle", "kPrngShuffle", row(literal(seed), literal(purpose), literal(n), many(result)))


def uuidv7(c):
    _, seed, key, vectors = members(c.vectors("uuidv7.v1.json"), "label", "master_seed", "id_key_hex", "vectors")
    yield scalar("std::string_view", "kUuidMasterSeed", literal(seed))
    yield scalar("std::string_view", "kUuidIdKeyHex", literal(key))
    names = ("domain", "source", "seq", "logical_time_ns", "uuid")
    yield table("UuidRow", "kUuids", [row(*map(literal, members(v, *names))) for v in vectors])


def journal(c):
    _, config_id, chain, records, layouts, state, snapshot, mark = members(
        c.vectors("journal.v1.json"),
        "label", "config_id", "chain", "records", "layouts", "state", "snapshot", "durable_marks")
    yield scalar("std::string_view", "kConfigId", literal(config_id))
    yield table("std::string_view", "kJournalChain", map(literal, chain))
    names = ("record_type", "local_seq", "logical_time_ns", "writer_epoch", "payload", "payload_len", "crc32c", "record_sha256")
    yield table("JournalRecord", "kJournalRecords", [row(*map(literal, members(v, *names))) for v in records])
    rows = []
    for layout in layouts:
        capacity, used, journal_hash, segments = members(
            layout, "segment_capacity", "used_bytes_in_last_segment", "journal_hash", "segments")
        for segment in segments:
            fields = members(segment, "file", "sha256", "nonzero_prefix_hex")
            rows.append(row(literal(capacity), literal(used), literal(journal_hash), *map(literal, fields)))
    yield table("JournalSegment", "kJournalSegments", rows)
    yield scalar("HashedText", "kState", row(*map(literal, members(state, "canonical", "state_hash"))))
    name, body, sha256 = members(snapshot, "file", "hex", "sha256")
    yield scalar("std::string_view", "kSnapshotFile", literal(name))
    yield scalar("HashedText", "kSnapshot", row(literal(body), literal(sha256)))
    yield table("DurableMark", "kDurableMarks", [row(*map(literal, members(v, "local_seq", "chain", "hex"))) for v in mark])
    _, stream, cases = members(c.vectors("durable-mark-negative.v1.json"), "label", "journal", "cases")
    if stream != "journal.v1.json":
        raise SystemExit("negative marks are for %s, not journal.v1.json" % stream)
    yield table("MarkReject", "kMarkReject", [row(*map(literal, members(v, "name", "defect", "hex"))) for v in cases])


def rule_pack(c):
    yield scalar("std::string_view", "kRulePackFile", literal(c.read("test-vectors", "rule-pack.v1.json")))
    _, packs = members(c.vectors("rule-pack.v1.json"), "label", "packs")
    yield table("HashedText", "kRulePacks", [
        row(*map(literal, members(v, "pack", "canonical", "rule_set_id")[1:])) for v in packs])


def samples(c):
    rows = []
    for name, expect, rejected_by, error, _, sha256 in c.samples():
        rows.append(row(*map(literal, (name, expect, rejected_by or "", error or "", sha256, c.read("samples", name)))))
    yield table("Sample", "kSamples", rows)
    present = sorted(set(os.listdir(os.path.join(c.root, "samples"))) - {"manifest.json", ".DS_Store"})
    yield table("std::string_view", "kSampleFiles", map(literal, present))


def write_header(contracts, path):
    parts = ["// Generated by gen_vectors.py from contracts/events. Do not edit.\n",
             "#pragma once\n\n", '#include "vectors_support.hpp"\n\n', "namespace vectors {\n\n"]
    for section in (canonical_json, envelope_fields, fixed_point, prng, uuidv7, journal, rule_pack, samples):
        parts.extend(section(contracts))
    parts.append("\n}  // namespace vectors\n")
    with open(path, "w", encoding="ascii") as handle:
        handle.write("".join(parts))


def write_corpus(contracts, folder):
    os.makedirs(folder, exist_ok=True)
    vectors = contracts.vectors("canonical-json.v1.json")
    seeds = [bytes.fromhex(v["input_hex"]) for v in vectors["accept"] + vectors["reject"] + vectors["not_canonical"]]
    seeds += [contracts.read("samples", sample[0]) for sample in contracts.samples()]
    seeds += [r["payload"].encode("utf-8") for r in contracts.vectors("journal.v1.json")["records"]]
    for seed in seeds:
        with open(os.path.join(folder, hashlib.sha256(seed).hexdigest()[:16]), "wb") as handle:
            handle.write(seed)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("contracts")
    parser.add_argument("--header")
    parser.add_argument("--corpus")
    args = parser.parse_args()
    contracts = Contracts(args.contracts)
    if args.header:
        write_header(contracts, args.header)
    if args.corpus:
        write_corpus(contracts, args.corpus)


if __name__ == "__main__":
    main()
