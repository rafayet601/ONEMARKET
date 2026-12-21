# ADR-0004: Effective-dated, content-addressed rule sets

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P00-E02-T01, P00-E04-T01
Supersedes: none

## Context

Market parameters need BSEC/DSE approval and change on known dates. T+1 and scrip netting are reported plans without final rules. The spec requires effective-dated configuration, an immutable `rule_set_id` on every decision, and four-eyes activation. Replaying an old day must apply that day's rules.

## Decision

### 1. Rule pack

A rule pack is an OM-CJSON/1 document (ADR-0002) with these required members and no others.

| Member | Meaning |
|---|---|
| `schema` | `onemarket.rule_pack.v1` |
| `name` | `^[a-z][a-z0-9-]{0,63}$` |
| `revision` | int64, at least 1 |
| `scope` | `market`, `risk`, `settlement`, `surveillance`, `onboarding` or `disclosure` |
| `label` | `SYNTHETIC_REFERENCE`, or `DSE_PRODUCTION_BEHAVIOR` with a source in `contracts/authorized/` |
| `effective_from` | first business date on which the pack may apply |
| `blocked_by` | sorted array of U-numbers that must be `CLEARED` first; may be empty |
| `requires` | sorted array of `rule_set_id` values this pack was written against; may be empty |
| `rules` | object defined by the scope's owner |

### 2. Identifier

```text
rule_set_id = "sha256:" || lowercase_hex(SHA-256(canonical bytes of the pack))
```

There is no domain prefix, so `shasum -a 256` on the canonical file verifies it. The identifier is not stored inside the pack. Approval, activation, approver names and timestamps are separate records that refer to the identifier. Placing them inside would change the hash on approval. `effective_from` is inside, so an approval covers the date as well as the content.

Files are stored as `config/rules/<name>.r<revision>.json` in readable form. Loaders canonicalize, hash, and compare with the expected identifier. The filename has no authority.

### 3. Lifecycle

```text
DRAFT -> APPROVED -> ACTIVATED
              \          \
               +----------+-> WITHDRAWN   (only before the first business date it governs)
```

- **DRAFT**: the file exists, and nobody has approved it. It can be hashed and tested. No service resolves it. Its only run-time use is the one described next.
- **APPROVED**: an approval artifact names the exact `rule_set_id`.
- **ACTIVATED**: an activation record exists. The pack and the record are immutable. A correction is a new revision with a new identifier.
- Being superseded is derived from resolution, not stored.

In this ADR "the owner" alone means the human who owns the program. The owner of a scope or schema is always named as such.

**Drafts in offline DEV and SIM runs.** An offline runner in `DEV` or `SIM` may use a draft pack if all of these hold:

- the label is `SYNTHETIC_REFERENCE`;
- the run's input fixes the pack by `rule_set_id`, and the runner recomputes the hash and refuses a mismatch;
- `blocked_by` is empty, and `effective_from` is not later than the business date of the run.

No code, report or document may describe such a pack as approved or activated. The run writes no approval, activation or withdrawal record and opens no service business date. Nothing else may run on a draft. A test that calls a calculation function directly (section 6) is not a run.

**Approval.** An approval artifact records `artifact_id`, `rule_set_id`, the SHA-256 of the evidence document, the approvers, who wrote the pack, and the one environment it is valid for. An approval for `SIM` has no force elsewhere.

| Pack and environment | Approvers needed |
|---|---|
| `SYNTHETIC_REFERENCE` in `SIM` | one: the owner, or `chief-architect` under a written delegation from the owner |
| `SYNTHETIC_REFERENCE` in any other environment | two distinct humans |
| any other label, in every environment including `SIM` | two distinct humans |

- The delegation is a written record from the owner that names the delegate and what it covers. The owner can revoke it at any time. Without a current record there is no delegate.
- The delegate may not approve a pack it wrote. Those go to the owner. The delegate asks the owner when needed.
- An approval by the delegate is recorded as delegated, never as human, and never counts toward two human approvers.

**Provenance.** The owner verifies a `DSE_PRODUCTION_BEHAVIOR` label, by checking the rules against files in `contracts/authorized/` and recording which files. The label is unavailable while that folder holds no authorized source, as is the case today.

**Activation registry.** Activation and withdrawal records live in a registry that the owner controls. Agents, the delegate included, cannot write to it. Its gate table, kept outside every pack, maps each permitted schema, scope and feature to the U-numbers that must be cleared first. T+1 always requires U-006 and scrip netting always requires U-007.

Activation is refused, with no override flag, when any of these holds:

1. no approval artifact matches the identifier and environment and meets the approver rules above;
2. any entry in `blocked_by` is not `CLEARED` in `manifests/unknowns.yaml`;
3. any gate that the registry's own table requires for the pack is not `CLEARED`, whatever `blocked_by` says, or the pack uses a schema, scope or feature that the table does not list;
4. the label is not `SYNTHETIC_REFERENCE` and the owner has not recorded its provenance check;
5. `effective_from` is not later than the last business date already opened;
6. another activated pack has the same `scope` and `effective_from`;
7. the recomputed hash differs from the identifier;
8. a `requires` entry will not be the active pack of its scope on `effective_from`.

**Withdrawal.** An original approver or the owner may withdraw a pack, so the owner can always withdraw what a delegate approved. Withdrawal applies only to the future: it is refused once the pack's first business date has been opened. It is an appended record and never edits or deletes an earlier one. Withdrawal, activation and day opening are serialized against a durable last-opened date per scope, held in the registry.

**Not yet authenticated.** Today an approval record, a delegation, a `CLEARED` entry and a provenance check are only text. Nothing proves who wrote them (threat model, F-03). This must be solved, with the registry verifying the origin of each, before any service activates a pack. No registry and no service resolver exists now, so nothing can be activated in any environment. The offline runners cannot write any of these records, and a service has no override for an inactive pack.

### 4. Resolution

For a scope and business date D, the active pack is the activated, not withdrawn pack with the greatest `effective_from` not later than D. None found means fail closed: the service does not open the business date.

Each service resolves its packs once when a business date opens, and journals the result as an input. They stay fixed for that date. There is no intraday rule change in version 1. A kill switch is an operational command, not a rule change.

Replay uses the identifiers in the journal. It never resolves again against current configuration. A missing pack stops replay.

When an approved change supersedes a pack that another pack names in `requires`, the dependent pack needs a new revision too.

### 5. Use in events

Every envelope carries one `rule_set_id`, the pack of the scope that governed the producing decision. A risk decision cites the risk pack, whose `requires` pins the market pack. Contexts without market rules, such as onboarding and disclosure, cite their own workflow pack.

Rule values never appear as compiled constants. A scope's owner defines the `rules` schema, and unknown members inside `rules` are an error rather than ignored.

### 6. Inactive packs

T+1 and scrip-netting packs exist so the calculation code can be tested. They are held inactive twice over: `blocked_by` names U-006 or U-007, and `effective_from` is the sentinel `9999-12-31`. Tests pass such a pack directly to the calculation function. That path writes no activation record and its output is labeled `SYNTHETIC_REFERENCE`. An offline runner refuses these packs, because `blocked_by` is not empty.

When the unknown clears, a human supplies the real rules as a new revision with a real date. The synthetic pack is never promoted.

### 7. Vectors

Canonical bytes are shown on one line without a trailing newline.

`syn-market-base`:

```text
{"blocked_by":[],"effective_from":"2026-01-01","label":"SYNTHETIC_REFERENCE","name":"syn-market-base","requires":[],"revision":1,"rules":{"lot_rules":[{"lot_rule_version":"syn-lot-1","lot_size_units":1}],"tick_rules":[{"currency":"BDT","minor_exponent":2,"price_increment_ticks":1,"tick_rule_version":"syn-tick-1","tick_value_minor":1}]},"schema":"onemarket.rule_pack.v1","scope":"market"}
sha256:e9b2ab65115d2b28f0c4a78b25cb3976edff407747fa4c8522d02b9cf8d89aae
```

`syn-settlement-t1-inactive`:

```text
{"blocked_by":["U-006"],"effective_from":"9999-12-31","label":"SYNTHETIC_REFERENCE","name":"syn-settlement-t1-inactive","requires":[],"revision":1,"rules":{"settlement_cycle_business_days":1},"schema":"onemarket.rule_pack.v1","scope":"settlement"}
sha256:66e72039b7c1cfe8856a96f28010dd1597a8d813dca474a524f5bc2093b66b34
```

`syn-scrip-netting-inactive`:

```text
{"blocked_by":["U-007"],"effective_from":"9999-12-31","label":"SYNTHETIC_REFERENCE","name":"syn-scrip-netting-inactive","requires":[],"revision":1,"rules":{"scrip_netting_enabled":true},"schema":"onemarket.rule_pack.v1","scope":"settlement"}
sha256:1ceac71d124e030580ec44a8456095724c78d6c8360ea4bb672d53d32f3eba5c
```

## Consequences

- Any content change, including a label or date, gives a new identifier and needs new approval.
- Activating a market pack can force new revisions of risk and settlement packs. That is intended, because they were approved against specific market rules.
- A service must hold an activated pack before it can emit, in every environment. An offline runner in `DEV` or `SIM` is not a service: it may emit under a draft pack on the terms of section 3, and its events carry the identifier of that draft. A `rule_set_id` in an event therefore proves which rules were used, not that anyone approved them.

## Alternatives

- **Semantic version as identifier.** Can be reused for different content. Rejected.
- **One pack for all scopes.** A disclosure change would alter every risk decision's identifier. Rejected.
- **Include approval in the hash.** The hash would change at approval, so approvers could not sign it. Rejected.
- **Feature flags for T+1.** A flag is not an approval artifact and can be flipped. Rejected.

## Evidence status

| Fact | Source | Status |
|---|---|---|
| Exchange operating rules require BSEC approval | Spec, Verified baseline narrative | VERIFIED_PRIMARY |
| DSE product pages describe T+2/T+3 by category | Spec, Verified baseline | VERIFIED_PRIMARY |
| T+1 planned for January 4, 2027 | Spec, Verified baseline | REPORTED_PLAN; blocked by U-006 |
| Scrip netting planned for December 17, 2026 | Spec, Verified baseline | REPORTED_PLAN; blocked by U-007 |
| Every rule value in the vectors | this program | PROGRAM_ASSUMPTION, `SYNTHETIC_REFERENCE` |
