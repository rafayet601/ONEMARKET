# ADR-0002: Canonical event envelope, encoding and identifiers

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P00-E02-T01
Supersedes: none

## Context

C++ and Go services must produce byte-identical events, because journals, rule sets, snapshots and golden fixtures are compared by SHA-256 (REQ-DET-001). The spec fixes the envelope fields and shows integers as bare JSON numbers. It also requires uint64 sequence numbers and allows int128 money, both beyond the 2^53 range that double-based JSON parsers represent exactly.

## Decision

All vectors below are computed and are repeated in machine-readable form under `contracts/events/test-vectors/`. This text is normative and the vectors are its executable form. If they disagree, or a vector decides a case the text leaves open, that is a defect: raise it and correct the one that is wrong. Neither silently overrides the other, and an implementer does not choose between them.

### 1. Envelope

The envelope is `contracts/events/envelope.v1.schema.json`. It has exactly the nine fields of the spec example, and all nine are required.

| Field | Type | Rule |
|---|---|---|
| `schema` | string | `onemarket.<context>.<event>.v<major>` |
| `event_id` | UUIDv7 string | section 5; audit only |
| `source` | string | stream name, `^[a-z][a-z0-9]*(-[a-z0-9]+)*$`, at most 64 bytes, one writer |
| `source_seq` | uint64 | starts at 1, increases by exactly 1 per envelope within `source` |
| `business_date` | string | `YYYY-MM-DD`, an existing calendar date in years 0001 through 9999, always explicit |
| `occurred_at` | string | logical time, `YYYY-MM-DDTHH:MM:SS.nnnnnnnnnZ` |
| `rule_set_id` | string | ADR-0004; the pack governing the producing decision |
| `correlation_id` | UUIDv7 string | minted at the root command, then copied unchanged |
| `payload` | object | validated by the composite schema named in `schema` |

`occurred_at` represents int64 nanoseconds since 1970-01-01T00:00:00Z, non-negative, with no leap seconds. Always nine fractional digits. Formatting uses integer arithmetic. A seconds value of 60 is rejected.

`source_seq` does not reset between business dates. It is contiguous, so a consumer detects a gap as any step other than +1. A service writing several independent streams gives each its own `source`.

Commands use the same envelope as events. `source` is then the issuing stream.

**Size.** An envelope is at most 65,536 bytes. A reader compares the length of the raw input, whitespace included, with the limit before it parses anything, in both decoding modes. An encoder applies the same limit to its canonical output. A longer envelope is `E_JSON_SIZE`. An accepted ingest form never grows when it is made canonical, so an accepted envelope always fits the journal (ADR-0005 section 5). Any other document read from outside needs its own limit, set by its reader and also checked before parsing.

**Nothing in an envelope is authenticated.** `source`, `event_id`, `correlation_id`, every decision ID and every identifier in a payload are claims by whoever wrote the bytes. The format check proves spelling, not origin (threat model, F-11 and F-18).

- `source` must be authenticated, and bound to the peer allowed to write that stream, before any listener exists. A listener that takes `source` from the envelope alone is not allowed. Choosing the mechanism needs its own ADR.
- An identifier never proves that a check happened. A decision ID, risk decisions included, is a reference for audit. A component that depends on a decision verifies the decision itself, from its own state or from an authenticated record. Seeded IDs are predictable (section 5), so anyone with the seed can produce a valid one.

**Field errors**

| Code | When |
|---|---|
| `E_FIELD_MISSING` | a required field is absent |
| `E_FIELD_UNKNOWN` | a field the producer profile does not define; a consumer ignores it instead (section 8) |
| `E_FIELD_TYPE` | the field holds another JSON type, such as an integer sent as a string |
| `E_FIELD_FORMAT` | text does not match the field's pattern, length or fixed list of values. For dates and times this covers digits out of their fixed range: month 00 or 13, day 00 or 32, hour 24, second 60, an offset, or other than nine fractional digits |
| `E_FIELD_CALENDAR` | the date is well formed, with month 01 to 12 and day 01 to 31, but does not exist: 2026-02-30, 2026-04-31, or any date in year 0000 |
| `E_FIELD_RANGE` | an integer outside its `x-om-type` or its schema limits, `source_seq` 0, or an `occurred_at` that exists but lies before 1970 or past the largest int64 count of nanoseconds |

For one date or time, format is checked first, then calendar, then range. With defects in several fields, any one may be reported. A generic JSON Schema validator reports its own messages; `samples/manifest.json` names the code for each defect.

### 2. Canonical encoding OM-CJSON/1

Every hashed or journaled JSON document is encoded in this form. It follows the layout of RFC 8785 (JCS) restricted to a float-free subset, with one deliberate divergence on numbers.

1. UTF-8, no byte order mark, no whitespace between tokens, no trailing newline. The top-level value is an object.
2. Object keys match `^[a-z][a-z0-9_]{0,63}$`. Keys are sorted in ascending byte order. Because keys are ASCII, byte order and RFC 8785's UTF-16 order coincide. Data-dependent keys are not allowed; use an array of objects.
3. Duplicate keys are an error, compared after unescaping.
4. `null` is forbidden everywhere. An unset optional field is absent. Absent, empty string, empty array and zero are four different things.
5. Arrays keep their order. A schema whose array is logically a set must state its sort key.
6. Numbers are integers matching `-?(0|[1-9][0-9]*)`, excluding `-0`, within [-2^127, 2^127 - 1]. A `.`, `e`, `E` or leading `+` is an error even when the value is integral.
7. Strings are well-formed UTF-8. Escape exactly: `"` as `\"`, `\` as `\\`, U+0008 `\b`, U+0009 `\t`, U+000A `\n`, U+000C `\f`, U+000D `\r`, and every other code point below U+0020 as `\u00xx` with lowercase hex. Everything else is emitted raw, including `/`, `<`, `>`, `&`, U+007F, U+2028 and all non-ASCII characters.
8. U+0000 is forbidden, escaped or not. PostgreSQL text cannot hold it.
9. Lone surrogates are an error. Parsers must not substitute U+FFFD.
10. No Unicode normalization. Composed and decomposed forms are different strings with different hashes.
11. Nesting depth is at most 32. The top-level object counts as 1 and each nested object or array adds 1.

There are two decoding modes. **Ingest** accepts insignificant whitespace, any key order and any valid escape, and enforces every other rule. **Canonical** additionally requires the input bytes to equal the re-encoding of the parsed value. Journals, rule packs and snapshots are read in canonical mode.

Error codes: `E_JSON_SYNTAX`, `E_JSON_UTF8`, `E_JSON_SURROGATE`, `E_JSON_NUL`, `E_JSON_KEY`, `E_JSON_DUP_KEY`, `E_JSON_NULL`, `E_JSON_NUMBER_FORM`, `E_JSON_RANGE`, `E_JSON_DEPTH`. An input with several defects may report any one of them.

Two codes have a fixed place in the order. `E_JSON_SIZE` comes before parsing, so an oversized envelope reports it whatever else is wrong (section 1). `E_JSON_NOT_CANONICAL` comes last: canonical mode returns it only for input that ingest mode accepts but whose bytes differ from the re-encoding, such as added whitespace, unsorted keys, `\/` or uppercase hex in an escape.

### 3. Integers in JSON

Integers are bare JSON numbers, which stays compatible with the spec sample. This diverges from RFC 8785, whose number rule serializes through IEEE double and loses precision above 2^53. A generic JCS library is therefore not conformant.

- Parsers take the integer from the token text. No conversion through double at any point.
- Go: do not decode into `any` without a number-preserving path, and do not use `encoding/json` to produce canonical bytes. Its escaping differs from rule 7 and its decoder replaces invalid surrogates silently.
- C++: lex the digits and accumulate with overflow checks. No `strtod`, no library whose number type is double.
- JavaScript `JSON.parse` corrupts these values. Browser-facing APIs must use a number-preserving parser or a separately versioned string-typed contract.
- The protobuf JSON mapping emits 64-bit integers as strings. It must not be used for canonical events.
- PostgreSQL `jsonb` reorders keys. Store the canonical bytes in `bytea` whenever the hash matters.

Each integer property in a schema carries `x-om-type`: `uint64`, `int64` or `int128`. The codec enforces that range with `E_FIELD_RANGE`. Validators that hold `maximum` as a double cannot check the boundary, so the schema limit is not sufficient on its own.

### 4. Canonical encoding vectors

Inputs are shown as JSON text. Exact bytes are in `canonical-json.v1.json`.

**key-order**

```text
in      {"b":1,"a":2,"a_b":3,"a1":4}
out     {"a":2,"a1":4,"a_b":3,"b":1}
sha256  ba17ddd3ba9ab90d86d633e13c01144d217437746cf3f5bcb041c4e772b1d13b
```

**whitespace-nested**

```text
in       { "z" : [ 3 , 1 , 2 ] , "a" : { "y" : true , "x" : false } } 
out     {"a":{"x":false,"y":true},"z":[3,1,2]}
sha256  6ddd5935470e5af9bed425880f3e990ad950a21c60d7228cd4d7ebfa59d36db2
```

**integers-beyond-2p53**

```text
in      {"i64_min":-9223372036854775808,"u64_max":18446744073709551615,"p53p1":9007199254740993,"i128_max":170141183460469231731687303715884105727,"i128_min":-170141183460469231731687303715884105728,"zero":0}
out     {"i128_max":170141183460469231731687303715884105727,"i128_min":-170141183460469231731687303715884105728,"i64_min":-9223372036854775808,"p53p1":9007199254740993,"u64_max":18446744073709551615,"zero":0}
sha256  3fa34142b688aba555c72863801a0387fab02c689293ba0d549fc178ec7b446f
```

**escapes**

```text
in      {"s":"q\" b\\ s\/ \b\t\n\f\r \u0001 \u001F <>&"}
out     {"s":"q\" b\\ s/ \b\t\n\f\r \u0001 \u001f <>&"}
sha256  256ebf5bce47c8b4719fb38f3cfb8ad174a0f89a1d1cf87c1cfc30ed31755951
```

**unicode-raw**

```text
in      {"s":"\u09a2\u09be\u0995\u09be \u007f \u2028 \ud83d\ude00"}
out     see hex below
sha256  a83ddafa037d33a10ca5d68a385724ebd8f3571362c717e130d8a7f4d5f814f2
```

**no-normalization**

```text
in      {"composed":"\u00e9","decomposed":"e\u0301"}
out     {"composed":"é","decomposed":"é"}
sha256  7f04a9b0f36600f4b530afbb2601cb43068497f57b6ac5e07b2c173534c523ab
```

**empty-values**

```text
in      {"a":[],"o":{},"s":""}
out     {"a":[],"o":{},"s":""}
sha256  c127f9b3c6f4233b3976f8e2d54486ab15f9a46cfa50fc14ae6d0787d1ac2917
```

**depth-32-arrays**, the deepest nesting accepted: one object whose member `a` holds 31 nested arrays. The input is already canonical.

```text
sha256  f645ee6e9554ad710e6a5d1ffbf31775ab9edd49f6b3e3661c5f4d079ef0d19a
```

The `unicode-raw` canonical bytes in hex:

```text
7b2273223a22e0a6a2e0a6bee0a695e0a6be207f20e280a820f09f9880227d
```

Rejected inputs, 27 in total, the same as in the vector file:

| Case | Input bytes (hex) | Error |
|---|---|---|
| fraction | `7b2261223a3130342e32357d` | `E_JSON_NUMBER_FORM` |
| fraction-zero | `7b2261223a31303432352e307d` | `E_JSON_NUMBER_FORM` |
| exponent | `7b2261223a3165337d` | `E_JSON_NUMBER_FORM` |
| minus-zero | `7b2261223a2d307d` | `E_JSON_NUMBER_FORM` |
| leading-zero | `7b2261223a3030377d` | `E_JSON_NUMBER_FORM` |
| plus-sign | `7b2261223a2b317d` | `E_JSON_SYNTAX` |
| nan | `7b2261223a4e614e7d` | `E_JSON_SYNTAX` |
| null | `7b2261223a6e756c6c7d` | `E_JSON_NULL` |
| duplicate-key | `7b2261223a312c2261223a317d` | `E_JSON_DUP_KEY` |
| duplicate-key-escaped | `7b2261223a312c225c7530303631223a317d` | `E_JSON_DUP_KEY` |
| uppercase-key | `7b2241223a317d` | `E_JSON_KEY` |
| non-ascii-key | `7b22c3a9223a317d` | `E_JSON_KEY` |
| lone-high-surrogate | `7b2273223a225c7564383364227d` | `E_JSON_SURROGATE` |
| lone-low-surrogate | `7b2273223a225c7564653030227d` | `E_JSON_SURROGATE` |
| invalid-utf8 | `7b2273223a22ff227d` | `E_JSON_UTF8` |
| utf8-encoded-surrogate | `7b2273223a22eda080227d` | `E_JSON_UTF8` |
| nul-escape | `7b2273223a225c7530303030227d` | `E_JSON_NUL` |
| raw-control | `7b2273223a2209227d` | `E_JSON_SYNTAX` |
| over-i128 | `7b2261223a3137303134313138333436303436393233313733313638373330333731353838343130353732387d` | `E_JSON_RANGE` |
| trailing-comma | `7b2261223a312c7d` | `E_JSON_SYNTAX` |
| trailing-data | `7b2261223a317d2078` | `E_JSON_SYNTAX` |
| top-level-array | `5b315d` | `E_JSON_SYNTAX` |
| bom | `efbbbf7b7d` | `E_JSON_SYNTAX` |
| depth-33 | nested 33 objects deep | `E_JSON_DEPTH` |
| depth-33-arrays | one object holding 32 nested arrays | `E_JSON_DEPTH` |
| raw-nul | `7b2273223a2200227d` | `E_JSON_NUL` |
| under-i128 | `7b2261223a2d3137303134313138333436303436393233313733313638373330333731353838343130353732397d` | `E_JSON_RANGE` |

Canonical mode also refuses the six valid inputs listed under `not_canonical` in the vector file, with `E_JSON_NOT_CANONICAL`. The size limit, dates and times have vectors in `envelope-fields.v1.json`.

The full envelope vector is `contracts/events/samples/valid.trade-executed.json`. Its canonical form has SHA-256

```text
cae1ea94adc099e9ed9fc79588b68fbfbdc958b40ade44ed3ebab0ec6a3b7589
```

### 5. Deterministic UUIDv7

An ID is a pure function of the seed, a domain, a source, a sequence number and logical time. It needs no generator state, so replay reproduces it without restoring anything.

`LE64(x)` is the 8-byte little-endian encoding of a uint64. `||` is concatenation. Quoted strings are ASCII bytes. `0x00` is a single byte.

```text
id_key = SHA-256("onemarket.idkey.v1" || 0x00 || LE64(master_seed))
h      = SHA-256("onemarket.uuidv7.v1" || 0x00 || id_key
                 || domain || 0x00 || source || 0x00 || LE64(seq))

unix_ts_ms = floor(logical_time_ns / 1000000)          48 bits
rand_a     = seq mod 4096                              12 bits
rand_b     = h[0..7] with its top two bits dropped     62 bits

bytes 0..5   unix_ts_ms, big-endian
byte  6      0x70 | (rand_a >> 8)
byte  7      rand_a & 0xff
byte  8      (h[0] & 0x3f) | 0x80
bytes 9..15  h[1..7]
```

The text form is lowercase hex in 8-4-4-4-12 groups. The UUID is the only big-endian structure in this program.

| Domain | `source` and `seq` | `logical_time_ns` |
|---|---|---|
| `event` | the envelope's `source` and `source_seq` | its `occurred_at` |
| `correlation` | those of the root command envelope | its `occurred_at` |
| `decision` | the risk source and its own decision counter, which is part of hashed state | the decision time |

New domains match `^[a-z][a-z0-9_]{0,31}$` and are added by the contract that needs them.

**Many events in one millisecond.** `rand_a` makes IDs sort in sequence order within a millisecond until `seq` wraps at a multiple of 4096. After a wrap, sort order within that millisecond is wrong. Uniqueness is unaffected because `rand_b` hashes the full sequence. There is no overflow error, no waiting, and no borrowing from the next millisecond. This is acceptable because **`event_id` is never sequencing, ordering or deduplication authority**. Order by `source_seq`.

Vectors, with `master_seed` = 20261212 and `id_key`:

```text
547296c13e357744643da92429d4a43368164564bef9d15b13852fd90193f99f
```

| Row | Domain | Source | seq | logical_time_ns | UUID |
|---|---|---|---|---|---|
| 1 | `event` | `exchange-sim` | 918233 | 1797048000123456789 | `01a26868-5e7b-72d9-8278-ef6a8ae92cdb` |
| 2 | `event` | `exchange-sim` | 918234 | 1797048000123456789 | `01a26868-5e7b-72da-be1e-0e1f236138bf` |
| 3 | `event` | `exchange-sim` | 922329 | 1797048000123456789 | `01a26868-5e7b-72d9-b06e-08238fc97faa` |
| 4 | `correlation` | `exchange-sim` | 918233 | 1797048000123456789 | `01a26868-5e7b-72d9-b383-53791211d0be` |
| 5 | `event` | `oms` | 918233 | 1797048000123456789 | `01a26868-5e7b-72d9-bd22-f1286177cfaa` |
| 6 | `event` | `exchange-sim` | 1 | 0 | `00000000-0000-7001-86b6-e0fb5d6be123` |
| 7 | `event` | `exchange-sim` | 18446744073709551615 | 1797048000124456789 | `01a26868-5e7c-7fff-a598-384e5a302140` |

Rows 1 and 3 share a millisecond and `rand_a`, and differ in `rand_b`.

Seeded IDs are predictable. They are for `DEV` and `SIM` only and must never act as a secret or token. Any later environment needs an `id_key` from an approved random source, recorded with the journal, under a new ADR.

IDs received from outside are validated and stored as received. `Idempotency-Key` is an opaque, case-sensitive string.

### 6. Identity, deduplication and trade key

- An event's identity is `(source, source_seq)`. The same pair with identical bytes is a duplicate and is ignored. The same pair with different bytes is an integrity failure and a STOP-LINE.
- The canonical trade key is the tuple `(source, business_date, trade_id)`. `payload.trade_id` holds only the opaque part. The tuple is never joined into one string, which avoids delimiter ambiguity.
- A stream's sequence belongs to one run. Stores and topics must not mix runs. Two runs with the same source and different seeds would collide on identity.
- `exchange_order_id`, `trade_id`, `client_order_id` and account references are opaque. Nothing parses them.

### 7. Excluded from envelopes

`ts_recv_mono`, wall-clock time, hostnames, process IDs, thread IDs, retry counts and trace IDs are never in an envelope or any hashed content. They go to telemetry, keyed by `(source, source_seq)`. A `ts_exchange` supplied by an authoritative source is data and belongs in that event's payload.

### 8. Schema evolution

- Adding an optional field stays within the major version.
- Removing a field, making an optional field required, or changing a unit, meaning, range or ordering needs a new major version and a new `schema` name.
- The checked-in schemas are the **producer profile** and are closed, which catches misspellings and leaks. A consumer that validates must ignore unknown-property errors only, preserve the original bytes, and not act on the unknown field.
- A field appears in the producer schema before any producer emits it.
- Validation order is lexical (section 2), then schema, then semantic. `10425.0` passes JSON Schema `integer`; only the lexical layer rejects it.

## Consequences

- Both languages need a hand-written encoder and strict parser, roughly 200 lines each. They are fuzz targets under P00-E02-T04.
- Events remain readable and can be checked with `shasum -a 256`.
- JSON costs more bytes and CPU than a binary codec. The journal carries a codec field (ADR-0005), so SBE can be added by a later ADR with its own canonical rules if measurement justifies it.

## Alternatives

- **SBE now.** Compact and deterministic, but needs generated code in two languages before the schemas settle, and hides content from reviewers. Deferred.
- **Protobuf bytes.** Serialization is not guaranteed canonical across implementations. Rejected for hashing.
- **RFC 8785 unmodified.** Cannot carry uint64. Rejected.
- **Integers as strings.** Safe for JavaScript, but contradicts the spec sample and invites mixed typing. Rejected for canonical events.
- **A per-millisecond counter in `rand_a`.** Better sorting, but adds generator state to every snapshot and needs an overflow policy. Rejected, since IDs carry no ordering authority.

## Evidence status

| Fact | Source | Status |
|---|---|---|
| Envelope fields and identifier list | Spec, Engineering contracts | Internal program contract, not an external fact |
| RFC 8785 number and key-order rules | recalled from the standard, text not retrieved | PROGRAM_ASSUMPTION |
| RFC 9562 UUIDv7 bit layout | recalled from the standard, text not retrieved | PROGRAM_ASSUMPTION |
| Protobuf JSON and `jsonb` behavior | recalled from product documentation | PROGRAM_ASSUMPTION; confirm in P00-E02-T04 |
| Event meaning and all sample values | this program | PROGRAM_ASSUMPTION, labeled `SYNTHETIC_REFERENCE` |
