# Context map

Register of bounded contexts, authority and external interfaces. Rules are in [ADR-0001](../../adr/ADR-0001-context-map-and-authority.md) (Proposed). Owner: `chief-architect`. Environment ceiling: `SIM`.

Everything implemented in this repository is `SYNTHETIC_REFERENCE`. `contracts/authorized/` holds no specification, so no external interface has an authorized schema version today.

## Contexts

"Authority" holds the real-world decision. "Repo owner" maintains OneMarket's code and contracts.

| Context | Authority | Key state | Projects | Repo owner | `SIM` stand-in |
|---|---|---|---|---|---|
| Market Core | Authorized Nasdaq/DSE production engine | sessions, orders, executions, auctions, exchange sequence | P01 | `cpp-hotpath` | `exchange-sim`, synthetic rules only |
| Broker OMS | TREC holder / broker | customer orders, broker limits, routing state | P02 | `broker-oms` | reference OMS with synthetic brokers |
| Risk | P07 under approved policy | reservations, limits, kill state, decision evidence | P07 | `cpp-hotpath` | risk gateway with synthetic risk pack |
| Market Data | DSE-authorized source | normalized events, sequence, snapshots, validity | P04 | `cpp-hotpath` | synthetic feed from `exchange-sim` |
| Clearing | DSE | obligations, settlement workflow, exceptions | P06 | `posttrade` | settlement mock |
| Depository | CDBL | BO ownership, securities balances | P06, P08 | `posttrade`, `investor-access` | stub callbacks |
| Cash/NITA/FX | Authorized Dealer bank | cash, NITA, FX and repatriation decisions | P06, P08 | `posttrade`, `investor-access` | stub callbacks |
| Investor Access | P08 for workflow only | application, consent, partner statuses | P08 | `investor-access` | onboarding mock |
| Disclosure | Issuer for filing content; P09 for workflow; BSEC/DSE for taxonomy | filings, taxonomy, amendments, publication | P09 | `issuer-data` | filing mock with synthetic taxonomy |
| Surveillance | Existing/approved DSE system, with P07 integration | alerts, cases, evidence | P07 | `cpp-hotpath` | synthetic rules on labeled fixtures |
| Reference Data | Designated DSE masters | instruments, calendar, members, rules | P00 | `platform-sre` | `config/`, synthetic values |
| Product/Liquidity | DSE/BSEC approval registry | product status, maker programs | P10 | none; out of phase | none |

P00 supplies contracts and build controls. P05 supplies platform and security. Neither decides business state.

## Synthetic flow

```mermaid
flowchart LR
  P08[P08 Investor Access mock] -. stub callbacks .-> EXT[Fake AD, CDBL, custodian, broker]
  OMS[P02 OMS] -->|command| RISK[P07 Risk]
  RISK -->|allowed command| SIM[P01 exchange-sim]
  SIM -->|executions| OMS
  SIM -->|market events| MD[P04 Market Data]
  SIM -->|trade.executed| ST[P06 Settlement mock]
  SIM -->|events| SV[P07 Surveillance]
  MD --> CH[(ClickHouse, async)]
  P09[P09 Disclosure mock]
```

Each arrow is a versioned contract. ClickHouse, Kafka and PostgreSQL are fed after the durability point and never block an order's state transition.

## Authority rules at each boundary

| Boundary | What the receiver may conclude | What it may not |
|---|---|---|
| OMS to Risk | the order is allowed under a cited risk pack | that a timeout means allowed; exposure-increasing commands fail closed |
| OMS to Market Core | state from an acknowledgement or execution | that a lost connection means rejected; state is `UNKNOWN_PENDING_RECONCILIATION` |
| Market Core to Market Data | the book is valid while the sequence is contiguous | that a gapped book is usable before recovery completes |
| Market Core to Clearing | one canonical trade per trade key | that settlement happened |
| Clearing to CDBL or bank | the external status last reported | ownership or cash finality from its own calculation |
| Investor Access to partners | partner status from a signed callback or recorded attestation | `APPROVED` from local state |
| Surveillance to DSE/BSEC | an alert with evidence | guilt or a sanction |

## External interfaces

`BLOCKED` in the version column means no specification is held and the U-number must clear first. "None held" means there is no specification and no U-number either. No adapter code may be written for these rows beyond an interface stub.

| ID | Interface | External owner | Repo owner | Authorized schema version | Blocked by | Behavior now |
|---|---|---|---|---|---|---|
| EXT-01 | Nasdaq order entry | DSE CTO + Nasdaq | `cpp-hotpath` | BLOCKED | U-001 | simulator protocol |
| EXT-02 | Nasdaq execution and drop copy | DSE CTO + Nasdaq | `cpp-hotpath` | BLOCKED | U-001 | simulator events |
| EXT-03 | Nasdaq native market data | DSE CTO + Nasdaq | `cpp-hotpath` | BLOCKED | U-001, U-009 | synthetic feed |
| EXT-04 | Vendor certification environment | DSE Legal/Procurement + Nasdaq | `cpp-hotpath` | BLOCKED | U-001, U-002 | none |
| EXT-05 | DSE-FlexTP coexistence and migration | DSE Legal/Procurement | `broker-oms` | BLOCKED | U-003 | none |
| EXT-06 | BHOMS API | DSE; named owner not identified | `broker-oms` | none held | GAP-1 | none |
| EXT-07 | MDS real-time feed | DSE Data/Legal | `cpp-hotpath` | BLOCKED | U-009, GAP-1 | synthetic feed |
| EXT-08 | Institutional FIX sessions | DSE CTO + Nasdaq | `cpp-hotpath` | BLOCKED | U-001 | out of phase |
| EXT-09 | CDBL settlement and BO accounts | CDBL + DSE Clearing | `posttrade`, `investor-access` | BLOCKED | U-005 | stubs |
| EXT-10 | Bank and ESS settlement, cutoffs | DSE/BSEC/BB/banks | `posttrade` | BLOCKED | U-006 | stubs |
| EXT-11 | Scrip-netting rules | BSEC + DSE | `posttrade` | BLOCKED | U-007 | inactive synthetic pack |
| EXT-12 | Custodian instructions and status | not identified | `posttrade`, `investor-access` | none held | GAP-2 | stubs |
| EXT-13 | Authorized Dealer NITA, FX and repatriation status | not identified | `investor-access` | none held | GAP-3 | stubs |
| EXT-14 | Surveillance system | DSE Surveillance/BSEC | `cpp-hotpath` | BLOCKED | U-008 | local evidence only |
| EXT-15 | Issuer filing taxonomy | not identified; BSEC/DSE approval needed | `issuer-data` | none held | GAP-4 | synthetic taxonomy |
| EXT-16 | Regulator notification of market-parameter changes | not identified; BSEC | `platform-sre` | none held | GAP-5 | none |
| EXT-17 | Instrument, calendar and member masters | not identified; DSE | `platform-sre` | none held | GAP-6 | synthetic `config/` |
| EXT-18 | Time source, network and DR topology | DSE Infrastructure | `platform-sre` | BLOCKED | U-004 | injected clock, local host |
| EXT-19 | Long-term archive and residency | DSE Legal/BSEC/BB | `platform-sre` | BLOCKED | U-010 | local object store, synthetic data |

### Gaps

These have neither an authorized schema nor a U-number. `manifests/unknowns.yaml` is human-edited, so a human decides whether each becomes a new unknown or falls under an existing one. Until then treat them as `BLOCKED-STAKEHOLDER` for anything beyond a stub.

| Gap | Missing | Nearest existing unknown |
|---|---|---|
| GAP-1 | BHOMS and MDS API specifications and their DSE owner | U-009 covers MDS licensing, not the specification |
| GAP-2 | Custodian interface and owner | U-006 names banks and ESS, not custodians |
| GAP-3 | Authorized Dealer interface for NITA, FX and repatriation status | U-006 covers settlement only |
| GAP-4 | Approved filing taxonomy and mandatory fields | none |
| GAP-5 | Form and channel of regulator notification | none |
| GAP-6 | Authoritative reference-data sources and formats | none |

## Internal contracts

| Contract | Producer | Version | State |
|---|---|---|---|
| Event envelope | all | v1 | `contracts/events/envelope.v1.schema.json` |
| `onemarket.trade.executed` | P01, source `exchange-sim` | v1 | `contracts/events/onemarket.trade.executed.v1.schema.json` |
| Rule pack | scope owner | v1 | outer form in ADR-0004; JSON Schema not yet written |
| Run configuration | each service | v1 | members in ADR-0005; JSON Schema not yet written |
| Journal and snapshot files | each stateful service | 1 | ADR-0005 |
| Order, risk, market-data, settlement, onboarding and filing events | per project | none | to be defined in each project's T01 task |
