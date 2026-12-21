# OpenAPI contracts

Owner: `chief-architect`. [Market data v1](market-data.v1.yaml) describes the read-only SIM sandbox. Each contract arrives with the T01 task of its service.

These describe OneMarket's own sandbox APIs. The spec's `risk/check-order` example is illustrative, not a DSE interface.

- One file per service and major version: `<service>.v<major>.yaml`, OpenAPI 3.1. Paths start with `/api/v<major>/`.
- `type: number` is prohibited. Integers follow ADR-0002 and ADR-0003, carry `x-om-type`, and name their unit.
- Integers are bare JSON numbers. Browser clients must use a number-preserving parser, because `JSON.parse` loses precision above 2^53.
- Every mutating operation requires `Idempotency-Key`, an opaque, case-sensitive string. The same key with the same body returns the first result. The same key with a different body returns a conflict. The retention window is documented per operation.
- The request hash for idempotency is SHA-256 over the OM-CJSON/1 form of the body.
- Error responses carry a stable code and never an internal message, stack trace or personal data.
- Server URLs in this folder are local only. No production or vendor hostname appears here.
