# Event contracts

Owner: `chief-architect`. Each payload schema belongs to its producer. The rules are in [ADR-0002](../../adr/ADR-0002-event-envelope-and-identifiers.md), which is Proposed. All content here is `SYNTHETIC_REFERENCE` and describes no DSE, Nasdaq, CDBL, bank or BSEC message.

| Path | Purpose |
|---|---|
| `envelope.v1.schema.json` | envelope, JSON Schema 2020-12 |
| `onemarket.trade.executed.v1.schema.json` | composite schema: envelope plus payload |
| `onemarket.sim.*.v1.schema.json` | Offline command and outcome, ADR-0007. Signed limit fields allow business rejects. CANCEL requires zero price and quantity. |
| `onemarket.md.tick.v1.schema.json` | Synthetic price-level updates, trades and session close. ADR-0008 defines the cross-field and sequence checks. |
| `samples/` | golden samples; `manifest.json` gives the expected result, rejecting layer and SHA-256 of each |
| `test-vectors/` | vectors for ADR-0002 to ADR-0005, for the C++ and Go tests |
| `test-vectors/durable-mark-negative.v1.json` | marks for the `journal.v1.json` stream that a reader must refuse, each with its defect named |

`python3 tools/schemactl/testdata/gen_vectors.py --check` recomputes the vector files, the sample hashes and the values that the ADRs print, and exits non-zero on any difference. `--write` rewrites the files and keeps every manifest entry, including those added by hand.

## Validate in this order

1. **Lexical.** Strict OM-CJSON/1 parse: no fractions, exponents, `null`, duplicate keys or lone surrogates.
2. **Schema.** The composite schema named by the `schema` field.
3. **Semantic.** Integer ranges by `x-om-type`, and calendar dates that exist.

Schema validation alone is not enough. JSON Schema accepts `10425.0` and `5e2` as integers, and most JSON parsers hide duplicate keys. `manifest.json` names the layer that must reject each invalid sample.

Schema `$id` values use the reserved `.invalid` domain and never resolve. Load the files from this folder; do not fetch.

## Add an event

1. Create `onemarket.<context>.<event>.v1.schema.json` with a `$ref` to the envelope, a `const` for `schema` and a closed `payload`.
2. Put `x-om-type`, `minimum` and `maximum` on every integer. Never use `"type": "number"`.
3. Name the unit in the field: `_ticks`, `_units`, `_minor`, `_bps`, `_ppm`, `_ns`.
4. State the sort key of any array that is logically a set.
5. Add one canonical valid sample and at least one invalid sample per required field or range. Add their entries to `manifest.json` by hand.

Adding an optional field keeps the version. Removing a field, or changing a unit, meaning, range or ordering, needs a new `.v2` file. The old file stays.

## File handling

Files named `*.canonical.json` have no trailing newline, and their hash is pinned. Editors and formatters must leave them alone.

The vectors contain integers above 2^53. A test harness must read them with a number-preserving parser.

Three samples contain float-form numbers on purpose: `invalid.float-price.json`, `invalid.float-price-integral.json` and `invalid.exponent-quantity.json`.
