# Architecture decision records

Owner: `chief-architect`. Approval: human only, under gate A1. Agents write proposals and reviews; no agent review changes a decision's status.

## Index

| ADR | Title | Status | Supersedes | Superseded by |
|---|---|---|---|---|
| [0001](ADR-0001-context-map-and-authority.md) | Context map and authority boundaries | Proposed | none | none |
| [0002](ADR-0002-event-envelope-and-identifiers.md) | Canonical event envelope, encoding and identifiers | Proposed | none | none |
| [0003](ADR-0003-fixed-point-money-price-quantity.md) | Fixed-point money, price and quantity | Proposed | none | none |
| [0004](ADR-0004-effective-dated-rule-sets.md) | Effective-dated, content-addressed rule sets | Proposed | none | none |
| [0005](ADR-0005-determinism-journal-and-replay.md) | Determinism, journal and replay contract | Proposed | none | none |
| [0006](ADR-0006-supply-chain.md) | Build inputs, SBOM and provenance | Proposed | none | none |
| [0007](ADR-0007-synthetic-exchange.md) | Scripted synthetic exchange | Proposed | none | none |
| [0008](ADR-0008-synthetic-market-data.md) | Synthetic market data and historical replay | Proposed | none | none |
| [0009](ADR-0009-synthetic-posttrade.md) | Synthetic settlement and surveillance | Proposed | none | none |
| [0010](ADR-0010-synthetic-access-disclosure.md) | Synthetic investor access and issuer disclosures | Proposed | none | none |
| [0011](ADR-0011-offline-certification.md) | Offline journey and certification | Proposed | none | none |

Read 0002 before 0005. The journal, rule-set hash and snapshots all use the canonical encoding defined in 0002.

## Lifecycle

1. **Proposed.** An agent or human writes `adr/ADR-NNNN-<slug>.md`. The file may be edited freely.
2. **Accepted.** A human, and only a human, changes the status line and fills in `Approver` and `Approved-on` in the same change. The file is immutable from then on, typos included. `chief-architect` writes and reviews but does not accept. The backlog criterion "ADR accepted by chief-architect" is being corrected to match.
3. **Superseded.** A new ADR names the old one in its `Supersedes` line and is itself approved. The old file is not touched. Supersession is recorded only in the new ADR and in the index above.

Numbers are never reused. A rejected proposal keeps its number and stays in the index as Rejected.

Implementation may start against a Proposed ADR. If the human changes the decision, the code changes with it.

## Status line format

The status is plain text, alone on its own line, with no bold, bullet or table cell:

```text
Status: Proposed
```

On approval the human changes the second word to `Accepted`. No other line in an ADR may start with the word "status" followed by a colon or by one of the status words, because `tools/scripts/check_adr_immutability.py` rejects it.

Two controls protect accepted ADRs.

**The agent guard, `.claude/hooks/guard.py`.** It runs before an agent's tool call. For each `.md` file in `adr/` except this README it looks in the header for a status label followed by the accepted word. Letter case and common markup such as bold, bullets, quotes, headings and table cells are ignored. It then refuses:

- a write it recognizes to an ADR that is already accepted on disk;
- an edit it recognizes whose result would mark an ADR accepted.

If the guard cannot read its input or fails internally, it blocks the call.

The guard is a heuristic backstop, not a sandbox and not an approval mechanism. It does not prove who made a change. A human makes the commit that accepts an ADR; no agent makes it, whether or not the guard would stop it.

**The history check, `tools/scripts/check_adr_immutability.py`,** owned by `platform-sre` under P00-E04-T02. It enforces the header format strictly and fails when a file accepted on the base branch differs in the change under test. It is the durable control once branch protection requires it, and it cannot prove who approved either.

## Change control

| Change | Needs |
|---|---|
| Edit a Proposed ADR | nothing beyond review |
| Change an approved decision | a new ADR with `Supersedes` |
| Add an optional field to an event payload | schema edit by the producer; no ADR |
| Remove a field, or change a unit, meaning or ordering | a new major schema version and an ADR |
| Change a canonical byte format, hash, PRNG or ID rule | a superseding ADR and a new format version; old readers stay |
| Anything touching U-001 to U-010 | `BLOCKED-STAKEHOLDER` until a human clears the unknown |

## Template

Copy from here.

```markdown
# ADR-NNNN: <title>

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: YYYY-MM-DD
Tasks: <Pxx-Eyy-Tzz, ...>
Supersedes: none

## Context
What forces the decision. Cite spec sections and requirement IDs.

## Decision
What is decided, precisely enough to implement and to test.

## Consequences
What becomes easier, what becomes harder, what must now be built or watched.

## Alternatives
What was considered and why it lost.

## Evidence status
One row per external fact: the fact, its source, and one of VERIFIED_PRIMARY,
REPORTED_PLAN, UNVERIFIED_CLAIM, PROGRAM_ASSUMPTION, PROPOSED_TARGET.
```
