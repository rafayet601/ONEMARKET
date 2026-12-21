# Protobuf contracts

Owner: `chief-architect`. No `.proto` files exist yet. Each arrives with the T01 task of the service that needs it.

Used for control-plane gRPC between OneMarket services. Not used for hashed or journaled content, and not called synchronously during an order's state transition.

- Package `onemarket.<context>.v<major>`. A breaking change needs a new major package.
- `float` and `double` are prohibited. Money, price and quantity use `sint64`. Sequences and instrument IDs use `uint64`. Field names carry the unit: `_minor`, `_ticks`, `_units`.
- 128-bit money uses a message with `sint64 hi = 1` and `fixed64 lo = 2`, value `hi * 2^64 + lo`.
- Command messages carry a `command_id`. Stateful mutations also carry `expected_version` where concurrent edits are possible.
- Field numbers are never reused. Removed fields are `reserved`.
- Enum value 0 is `<NAME>_UNSPECIFIED` and is rejected on input.
- Optional scalars use explicit `optional`, so absent and zero stay distinct.
- Protobuf bytes are not canonical and must not be hashed. The protobuf JSON mapping writes 64-bit integers as strings and must not produce canonical events. See ADR-0002.

Generated code is built by `make gen-contracts` and is never edited by hand.
