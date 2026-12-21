# ADR-0001: Context map and authority boundaries

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P00-E01-T01, P00-E02-T01, P00-E04-T01
Supersedes: none

## Context

OneMarket integrates with systems it does not own. The spec defines a federation of bounded contexts in which Nasdaq/DSE, brokers, CDBL, Authorized Dealer banks, DSE clearing, issuers and BSEC each hold authority over distinct state. Without a fixed map, a local copy of someone else's state gradually becomes a second source of truth.

This ADR is the design decision for P00-E01-T01, and `docs/architecture/baseline-inventory.md` is its inventory.

The current phase is `SIMULATOR_ONLY` with an environment ceiling of `SIM`. No authorized interface specification exists in `contracts/authorized/`.

## Decision

1. The contexts, authorities, owners and interfaces are those listed in `docs/architecture/context-map.md`. That document is a living register. This ADR fixes the rules it must obey.
2. **One authority per fact.** Each piece of state has one authoritative context. Every other context holds a derived copy that carries the source, the source sequence and, where relevant, the rule set that produced it.
3. **One writer per stream.** An event stream is named by `source` and has exactly one writing process. Two writers on one stream is a STOP-LINE condition.
4. **Contexts integrate through versioned contracts only.** No context reads another context's database, journal files or in-memory state. A consumer reads published events or calls a published API.
5. **The producer owns the schema.** Consumers request changes. They never invent, default or infer a missing field.
6. **OneMarket never asserts an external decision.** Ownership balances come from CDBL, NITA, cash and FX state from the bank, customer order state from the broker, legal effect from BSEC/DSE approval. A local workflow reaches an approved state only on an authenticated authoritative callback or a recorded human attestation.
7. **The simulator is not the exchange.** `exchange-sim` is authoritative only for synthetic orders and executions in `DEV` and `SIM`. Its behavior is `SYNTHETIC_REFERENCE`.
8. **Every external interface has an owner and either a schema version or the U-number that blocks it.** An interface with neither is listed as a gap and may not be implemented, even as a guess. A stub may exist behind a OneMarket-owned synthetic contract.
9. **External protocols stop at an adapter.** Vendor field names, codes and sequence rules are translated at the edge and do not appear in canonical events. Opaque external identifiers are carried as strings and never parsed.
10. **Hot path isolation.** An order's state transition depends synchronously on local memory and the local journal only. Kafka, PostgreSQL, REST, gRPC and Kubernetes are not in that path. Publication reads from the journal after the durability point (ADR-0005).
11. **Surveillance produces evidence, not sanctions.**

## Consequences

- Reconciliation is a permanent feature of every boundary, because copies are expected to diverge and must be detected.
- P02, P06 and P08 ship against OneMarket-owned synthetic contracts. Real adapters replace the far side later without changing canonical events, provided the external semantics fit. If they do not fit, a new major version is needed.
- Some journeys stay incomplete on purpose until a human clears the relevant unknown.

## Alternatives

- **Shared database across contexts.** Simple joins, but it erases authority boundaries and places PostgreSQL near the hot path. Rejected.
- **OneMarket as the golden record for positions and cash.** Contradicts CDBL and bank authority. Rejected.
- **Model the simulator on presumed Nasdaq behavior.** Forbidden by the spec and blocked by U-001. Rejected.

## Evidence status

| Fact | Source | Status |
|---|---|---|
| Nasdaq supplies the DSE matching technology; integrate only through authorized interfaces | Spec, Verified baseline | VERIFIED_PRIMARY |
| DSE-FlexTP is the centralized OMS for TREC holders | Spec, Verified baseline | VERIFIED_PRIMARY |
| DSE lists BHOMS API and MDS among its services | Spec, Verified baseline | VERIFIED_PRIMARY |
| CDBL is the sole securities depository | Spec, Verified baseline | VERIFIED_PRIMARY |
| The Authorized Dealer bank is authoritative for NITA, cash and FX | Spec, Verified baseline | VERIFIED_PRIMARY |
| Some brokers run independently certified OMSs | Spec, Verified baseline ("Reported") | REPORTED_PLAN, see note |
| Simulator behavior | this program | PROGRAM_ASSUMPTION, labeled `SYNTHETIC_REFERENCE` |

Note: the baseline table uses the word "Reported", which is not one of the five permitted classifications. `REPORTED_PLAN` is the closest; the human should confirm the mapping.
