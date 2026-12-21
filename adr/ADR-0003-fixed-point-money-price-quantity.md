# ADR-0003: Fixed-point money, price and quantity

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P00-E02-T01
Supersedes: none

## Context

The spec forbids IEEE floating point for booked prices, money, fees, margin, quantity and settlement. It sets money as integer minor units, price as integer ticks under an explicit tick-rule version, and quantity as integer units. Overflow and rounding must behave the same in C++ and Go.

## Decision

This text is normative and the vectors are its executable form. If they disagree, or a vector decides a case the text leaves open, that is a defect: raise it and correct the one that is wrong. Neither silently overrides the other, and an implementer does not choose between them. The vector file is `contracts/events/test-vectors/fixed-point.v1.json`.

### 1. Types

| Type | Representation | Wire type | Meaning |
|---|---|---|---|
| `price_ticks` | int64 | int64 | count of ticks; the tick rule gives its value |
| `qty_units` | int64 | int64 | single tradable units of the instrument, never lots |
| `money_minor` | int64 stored, int128 intermediate | int64 unless the schema says `int128` | minor units of an explicit currency |
| `tick_value_minor` | int64, at least 1 | int64 | minor units per tick per unit of quantity |
| rate | int64 with the scale in the name, `_bps` or `_ppm` | int64 | numerator over 10,000 or 1,000,000 |

- Each is a distinct type in code. Adding ticks to money does not compile. There is no implicit conversion from or to a raw integer.
- Every money field has a currency, either beside it or fixed by its schema.
- A currency is exactly three ASCII letters `A` to `Z`, `^[A-Z]{3}$`. The check covers shape only; `ZZZ` passes. It does not say that the currency exists or is allowed.
- Where a result type carries a currency, it is that of the operands: narrowing, rounding and applying a rate keep it, and a notional takes it from the tick rule. A type without a currency is a bare count of minor units, and its caller keeps the currency beside it.
- Signed types are used throughout. Orders and executions require positive price and quantity; that is a validation rule, not a property of the type.
- Lot size is a rule-pack check on `qty_units`. It is never a unit.
- A negative or zero-price instrument needs a new schema version.

### 2. Tick rule

A tick rule in the active rule pack (ADR-0004) states `tick_rule_version`, `currency`, `minor_exponent`, `tick_value_minor` and `price_increment_ticks`.

- `tick_value_minor` is constant for a `tick_rule_version`. Price-banded tick sizes are expressed as a larger `price_increment_ticks` within a band, never by changing what one tick is worth.
- Changing `tick_value_minor` needs a new `tick_rule_version`. Stored events keep their original meaning through their `rule_set_id`.
- `minor_exponent` is an integer from 0 to 18. 10^18 is the largest power of ten that int64 holds. A value outside that range is `E_FP_ARGUMENT`, not an overflow.
- A tick worth less than one minor unit is not representable here and needs a superseding ADR.

### 3. Arithmetic

- All arithmetic is checked. Overflow returns `E_FP_OVERFLOW`. It never wraps, saturates or truncates.
- The command that overflows is rejected before any state changes.
- Notional is exact and is never rounded:

```text
notional_minor = price_ticks * qty_units * tick_value_minor     (int128, checked)
```

  Multiply price by quantity first. That product always fits int128. The second multiplication is checked.
- Sums run in int128, checked. Narrowing to int64 is a separate checked step.

Two codes report a bad call, as opposed to a result that does not fit. Arguments are checked before any arithmetic, so a bad argument is reported even when the arithmetic would also overflow:

| Code | When |
|---|---|
| `E_FP_ARGUMENT` | a divisor below 1; a rounding mode that is unset, unknown or spelled differently, such as `half_up`; a `tick_value_minor` below 1; a `minor_exponent` outside 0 to 18; a rate without a scale |
| `E_FP_CURRENCY` | text that does not have the currency shape, or an addition or subtraction whose operands differ in currency or have none |

### 4. Rounding

Division happens only through `div_round(n, d, mode)` with `d > 0`. Each call site names its mode, and the mode for any fee, margin or settlement amount comes from the rule pack. There is no default. Let `q` and `r` be the quotient and remainder truncated toward zero.

| Mode | When `r != 0` |
|---|---|
| `DOWN` | `q` |
| `UP` | `q` moved one away from zero |
| `FLOOR` | one less than `q` if `n < 0`, else `q` |
| `CEILING` | one more than `q` if `n > 0`, else `q` |
| `HALF_UP` | away from zero if `abs(r) >= d - abs(r)`, else `q` |
| `HALF_EVEN` | away from zero if `abs(r) > d - abs(r)`, or on a tie if `q` is odd, else `q` |

"Away from zero" uses the sign of `n`, since `q` can be 0. The comparison uses `d - abs(r)` so that it cannot overflow. C++ and Go integer division both truncate toward zero; Python's `//` floors, so a Python oracle must not use it directly on negative values.

Multiply before dividing. A total split into parts assigns the residue by a rule stated in the owning schema, so the parts always sum to the total.

### 5. Decimal strings

Decimals appear only at human-facing edges. They are parsed as text, never through a float.

```text
decimal = "-"? ("0" | [1-9][0-9]*) ("." [0-9]+)?        ASCII digits only
```

Checks run in this order:

0. `minor_exponent` outside 0 to 18, or `tick_value_minor` below 1 for prices: `E_FP_ARGUMENT`, whatever the text is. `1` at exponent 19 is therefore `E_FP_ARGUMENT`, while `10` at exponent 18 is `E_FP_OVERFLOW`.
1. Grammar, and negative zero in any spelling: `E_FP_SYNTAX`.
2. More fractional digits than `minor_exponent`: `E_FP_PRECISION`. Trailing zeros count, so `104.250` is rejected at exponent 2.
3. Value outside int64: `E_FP_OVERFLOW`.
4. For prices, minor value not a multiple of `tick_value_minor`: `E_FP_OFF_TICK`.

Fewer fractional digits are fine; `104.2` is 10420 minor. With `minor_exponent` 0 any decimal point is `E_FP_PRECISION`. Formatting always emits exactly `minor_exponent` fractional digits. Whether a tick count satisfies `price_increment_ticks` is a separate rule check.

### 6. C++

- Use `__int128` behind one wrapper header. Under `-Wpedantic`, declare it with `__extension__`.
- Use `__builtin_add_overflow`, `__builtin_sub_overflow` and `__builtin_mul_overflow`. Signed overflow is undefined behavior, so check before, never after.
- Some clang targets lower the checked 128-bit multiply to `__muloti4`, which libgcc lacks. If Linux CI reports that symbol missing, link compiler-rt or test by division first. Local Apple arm64 clang did not need it.
- `abs(INT128_MIN)` overflows. Take magnitudes as `unsigned __int128`.

### 7. Go

- Go has no 128-bit integer. Define `type Int128 struct { hi int64; lo uint64 }`, two's complement, value `hi * 2^64 + lo`.
- Build it on `math/bits`: `Mul64`, `Add64`, `Sub64`, `Div64`. For signed 64 by 64, take `bits.Mul64(uint64(a), uint64(b))`, subtract `uint64(b)` from the high word if `a < 0`, and subtract `uint64(a)` if `b < 0`.
- Go integer overflow wraps silently. Every add, subtract and narrowing goes through a checked helper. A bare `+` on a money type is a review defect.
- `math/big` is permitted in tests as an oracle and in offline tools. It is not permitted in service arithmetic.

### 8. Vectors

The vector file holds these and further cases at the int64 and int128 limits, for `minor_exponent` 0, 18 and 19, for bad divisors and modes, and for the currency shape.

Notional. The first row reproduces the spec's sample reservation of 5212500.

| price_ticks | qty_units | tick_value_minor | int128 result | narrowed to int64 |
|---|---|---|---|---|
| 10425 | 500 | 1 | 5212500 | 5212500 |
| 10425 | 500 | 5 | 26062500 | 26062500 |
| 1 | 1 | 1 | 1 | 1 |
| 9223372036854775807 | 9223372036854775807 | 1 | 85070591730234615847396907784232501249 | E_FP_OVERFLOW |
| 9223372036854775807 | 9223372036854775807 | 2 | 170141183460469231694793815568465002498 | E_FP_OVERFLOW |
| 9223372036854775807 | 9223372036854775807 | 3 | E_FP_OVERFLOW | E_FP_OVERFLOW |
| -9223372036854775808 | -9223372036854775808 | 1 | 85070591730234615865843651857942052864 | E_FP_OVERFLOW |
| -9223372036854775808 | -9223372036854775808 | 2 | E_FP_OVERFLOW | E_FP_OVERFLOW |

Rounding. The last two rows apply 225 ppm to 5212500.

| n | d | DOWN | UP | FLOOR | CEILING | HALF_UP | HALF_EVEN |
|---|---|---|---|---|---|---|---|
| 7 | 2 | 3 | 4 | 3 | 4 | 4 | 4 |
| -7 | 2 | -3 | -4 | -4 | -3 | -4 | -4 |
| 5 | 2 | 2 | 3 | 2 | 3 | 3 | 2 |
| -5 | 2 | -2 | -3 | -3 | -2 | -3 | -2 |
| 1 | 3 | 0 | 1 | 0 | 1 | 0 | 0 |
| -1 | 3 | 0 | -1 | -1 | 0 | 0 | 0 |
| 2 | 3 | 0 | 1 | 0 | 1 | 1 | 1 |
| -2 | 3 | 0 | -1 | -1 | 0 | -1 | -1 |
| 6 | 3 | 2 | 2 | 2 | 2 | 2 | 2 |
| -6 | 3 | -2 | -2 | -2 | -2 | -2 | -2 |
| 0 | 5 | 0 | 0 | 0 | 0 | 0 | 0 |
| 1172812500 | 1000000 | 1172 | 1173 | 1172 | 1173 | 1173 | 1173 |
| -1172812500 | 1000000 | -1172 | -1173 | -1173 | -1172 | -1173 | -1173 |

Decimal strings at `minor_exponent` 2:

| Text | Minor units or error |
|---|---|
| `104.25` | 10425 |
| `104.2` | 10420 |
| `104` | 10400 |
| `0` | 0 |
| `0.01` | 1 |
| `-1.50` | -150 |
| `92233720368547758.07` | 9223372036854775807 |
| `92233720368547758.08` | E_FP_OVERFLOW |
| `104.250` | E_FP_PRECISION |
| `104.255` | E_FP_PRECISION |
| `-0` | E_FP_SYNTAX |
| `-0.00` | E_FP_SYNTAX |
| `+1` | E_FP_SYNTAX |
| `01.00` | E_FP_SYNTAX |
| `.5` | E_FP_SYNTAX |
| `5.` | E_FP_SYNTAX |
| `1e2` | E_FP_SYNTAX |
| (space)1 | E_FP_SYNTAX |
| `1,000` | E_FP_SYNTAX |
| (empty) | E_FP_SYNTAX |

Decimal prices to ticks at `minor_exponent` 2:

| Text | tick_value_minor | price_ticks or error |
|---|---|---|
| `104.25` | 1 | 10425 |
| `104.25` | 5 | 2085 |
| `104.23` | 5 | E_FP_OFF_TICK |
| `104.20` | 10 | 1042 |
| `-1.50` | 5 | -30 |

## Consequences

- `clang-tidy`, `go vet` and the CI float lint back the type rules; the types are the primary control.
- A wide class of input errors becomes an explicit rejection at the edge.
- Summary fields that can exceed int64 must be declared `int128` in their schema at design time.

## Alternatives

- **Decimal library types.** Rounding context and representation differ by library. Rejected.
- **Scaled int64 at a fixed 10^-8.** Hides the tick rule and shrinks range. Rejected.
- **Rational tick values.** Supports sub-minor ticks, but makes every notional need a rounding mode. Rejected until an instrument needs it.
- **Saturating arithmetic.** Turns an error into a wrong number. Rejected.

## Evidence status

| Fact | Source | Status |
|---|---|---|
| Market, tick, lot and order parameters are exchange-controlled and must be effective-dated configuration | Spec, Verified baseline narrative (BSEC order of July 1, 2026) | VERIFIED_PRIMARY as carried by the spec; order text not held in this repo |
| BDT has two decimal places | not stated in the spec | PROGRAM_ASSUMPTION |
| `tick_value_minor` = 1 | inferred from the spec's illustrative risk sample | PROGRAM_ASSUMPTION, `SYNTHETIC_REFERENCE`; not a claim about DSE tick sizes |
| 225 ppm rate | invented for the vector | `SYNTHETIC_REFERENCE`; not a DSE fee |
| `__muloti4` behavior | recalled; absence observed locally with Homebrew clang on arm64 | PROGRAM_ASSUMPTION; Linux CI must confirm |
