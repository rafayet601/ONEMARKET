> Source: deep-research report (12 Dec 2026). Inline citation tokens from the research tool were unresolvable and have been stripped. Evidence status labels (VERIFIED_PRIMARY, REPORTED_PLAN, etc.) are preserved and remain authoritative. This file is READ-ONLY for agents; changes go through a superseding ADR.

# DSE OneMarket Vision 2030 — Implementation-Ready Technical Handoff

This document is an engineering handoff for an autonomous software-engineering orchestrator. Its first mandate is to build a **fully local, deterministic OneMarket MVP and exchange simulator**, then progress through broker pilot, vendor certification and exchange production only when the required DSE, BSEC, CDBL, bank, Nasdaq and legal approvals exist. It is deliberately **not** a specification for replacing or reverse-engineering Nasdaq's production matching engine.

The verified baseline is materially different from a greenfield exchange. DSE already operates computerized trading, uses Nasdaq technology, provides a centralized DSE-FlexTP OMS, exposes BHOMS/API and MDS market-data services, has an automated clearing-and-settlement process involving brokers, CDBL and clearing banks, and inaugurated a new data center in November 2023. Nasdaq independently states that its DSE partnership includes an upgrade of X-stream INET.

The program therefore modernizes the **ecosystem around and interfacing with the authorized core**, while creating the assurance, simulation and integration capability DSE needs to control its own architecture.

## Verified baseline, authority model and unresolved gates

The orchestrator must classify every external dependency as `VERIFIED_PRIMARY`, `REPORTED_PLAN`, `UNVERIFIED_CLAIM`, `PROGRAM_ASSUMPTION`, or `PROPOSED_TARGET`. This classification travels with requirements, ADRs, tests and financial models.

| Area | Baseline as of December 12, 2026 | Evidence status | Implementation rule |
|---|---|---|---|
| Core matching | Nasdaq says its DSE agreement includes an X-stream INET upgrade; DSE records its Nasdaq/FlexTrade agreement and 2014 next-generation trading-system launch. | Verified primary | Integrate through authorized interfaces; never clone proprietary internals. |
| Central OMS | DSE identifies DSE-FlexTP as its centralized OMS for TREC holders. | Verified primary | P02 must support coexistence and migration rather than assume greenfield replacement. |
| Broker APIs | DSE lists BHOMS API and MDS real-time market data among its services. | Verified primary | Build adapters behind explicit licensed interface contracts. |
| Independent OMS adoption | Press reports said 61 firms had FIX certification and 53 were live with their own OMS by June 2026; later reports said 70 firms used local OMS platforms. | Reported | Obtain DSE's current certification roster before production capacity planning. |
| Settlement today | DSE's current public product pages still describe T+2/T+3 settlement by security category and its rulebook describes automated CnS with CDBL and banks. | Verified primary | Current approved rule pack remains default until a superseding official rule is supplied. |
| T+1 | DSE reportedly communicated January 4, 2027 as the planned T+1 date. On December 12, 2026 this remains future-dated. | Reported plan | Implement and test now, but production flag stays off until final regulatory/operational approval. |
| Scrip netting | December 17, 2026 was reported as the planned launch; final guidelines/approval were still being discussed shortly before the date. | Reported plan | Separate future-dated rule pack and explicit activation gate. |
| New Nasdaq procurement | Financial Express reported a Tk2.9 billion, ten-year Nasdaq deal; a later DSE-management statement reported January 2028 as the new-engine target. | Reported; signed SOW not reviewed | Do not include this contract in the incremental OneMarket budget; reconcile scope against the signed contract first. |
| OMS cost opportunity | Financial Express reported current FlexTrade cost around Tk230 million/year and a proposed local alternative around Tk70 million/year. | Reported procurement; award not final in source | Treat the resulting Tk160 million / 16 crore saving as conditional. |
| Data center | DSE records inauguration of a new data center on November 12, 2023. | Verified primary | Discover existing assets and reuse them; do not assume rack count/topology. |
| Foreign investment | Bangladesh Bank says nonresident portfolio investors use a NITA with an Authorized Dealer; NITA is freely convertible and eligible proceeds may be credited to it. | Verified primary | P08 orchestrates workflow; the bank remains authority for NITA, cash and FX. |
| Depository | CDBL identifies itself as Bangladesh's sole securities depository and provides BO-account services including online account opening. | Verified primary | Never make the DSE application the securities-ownership system of record. |
| Market accessibility | MSCI welcomed removal of floor prices, ended Bangladesh's special index treatment from the November 2026 review and resumed normal corporate-event treatment from December 1, while continuing to identify accessibility frictions. | Verified primary | Track measurable accessibility; never promise reclassification or foreign inflows. |

The DSE/FlexTrade/Nasdaq baseline is supported by DSE and Nasdaq directly. DSE's current products page states T+2/T+3 settlement and identifies BHOMS, MDS, EOD and mobile data/trading services, while its rulebook describes the automated clearing process and the respective roles of DSE, brokers, CDBL and clearing banks.

The reported modernization procurement requires a stronger evidence standard before money is committed. Financial Express reported the Tk2.9 billion/ten-year Nasdaq selection in April 2026 and later reported a January 2028 target for the new engine. The same publication reported in November that FlexTrade cost about Tk230 million per year versus an estimated Tk70 million local alternative, but explicitly said the local-vendor decision had not been finalized.

The settlement transition is similarly a **planned change**, not today's baseline. Press reports say DSE communicated December 17, 2026 for scrip netting and January 4, 2027 for T+1, while DSE's current public product material still shows the older settlement cycles. Reports from December 3 also document concerns about foreign-custodian timing and pending regulatory/process accommodations, reinforcing the need for a gated rather than hard-coded rollout.

BSEC is the critical rule authority. It states that Bangladesh's exchanges are self-regulatory private-sector entities whose operating rules require BSEC approval. Its July 1, 2026 order identifies exchange-controlled market parameters such as market/tick/lot/order controls and requires appropriate notification and dissemination; therefore these parameters must be **effective-dated configuration**, never compiled constants. BSEC's derivatives framework also requires approval of products and appropriate participant, margin, risk, position-limit and market-integrity controls.

For international access, Bangladesh Bank's current rules make the Authorized Dealer bank authoritative for NITA operation and associated FX/repatriation. Its November 2026 consolidated rules allow eligible nonresidents to establish NITA accounts, use them for securities transactions through registered market intermediaries and repatriate eligible balances subject to applicable requirements; the rules also encourage online account-opening workflows. The May 2026 FEID amendment specifically sought to remove delays around listed-security sale-proceeds/repatriation processing.

The following unknowns are **blocking stakeholder gates**, not invitations for the orchestrator to infer answers:

| Gate | Missing authoritative input | Owner | Default behavior |
|---|---|---|---|
| U-001 | Licensed Nasdaq order-entry, execution/drop-copy and native market-data specifications | DSE CTO + Nasdaq | Simulator protocol only |
| U-002 | Signed new Nasdaq contract/SOW, SLA, capacity, environments, DR and licensing | DSE Legal/Procurement | No incremental work that duplicates it |
| U-003 | Current FlexTrade contract and full TCO/termination terms | DSE Legal/Procurement | P02 finance remains provisional |
| U-004 | Actual DSE primary/DR topology, server/NIC/switch inventory and time-sync architecture | DSE Infrastructure | Discovery before BOM |
| U-005 | Authorized CDBL integration interfaces and operational SLAs | CDBL + DSE Clearing | Stubs only |
| U-006 | Final T+1 settlement operating rules, bank/ESS interfaces and cutoffs | DSE/BSEC/BB/banks | Feature disabled |
| U-007 | Final scrip-netting rules, eligible instruments and margin treatment | BSEC + DSE | Synthetic test pack only |
| U-008 | Current surveillance vendor architecture, interfaces and retention | DSE Surveillance/BSEC | Integrate; do not replace |
| U-009 | Professional market-data licenses and redistribution rights | DSE Data/Legal | Internal/synthetic use only |
| U-010 | Binding residency/retention/security matrix for each data class | DSE Legal/BSEC/BB | Conservative Bangladesh-hosted default |

MSCI's latest evidence makes the international-access objective concrete without supporting guarantees. MSCI welcomed the removal of floor prices and warned that their reintroduction could again materially impair accessibility. It subsequently ended the special Bangladesh index treatment starting with the November 2026 review and resumed normal treatment of corporate events effective December 1. Its 2026 accessibility review nevertheless documented issues around FX availability, documentation/NITA processes, English-language information, trading costs and institutional accessibility; those observations largely reflect an earlier 2026 cutoff and therefore must be re-baselined after Bangladesh Bank's later reforms.

## OneMarket target architecture and engineering contracts

OneMarket is a **federation of bounded contexts**, not a monolith. The production matching engine remains authoritative for exchange orders/executions; brokers remain authoritative for customer order/account state; CDBL remains authoritative for securities ownership; Authorized Dealer banks remain authoritative for NITA/cash/FX state; DSE clearing owns its clearing records; issuers own submitted source filings; BSEC/DSE rule approvals govern legal behavior.

```text
                           PUBLIC / INVESTOR ZONE
                 +---------------------------------------+
                 | P08 Global Access | P09 DisclosureHub |
                 +-------------------+-------------------+
                                     |
                          WAF / OIDC / mTLS / RBAC
============================== TRUST BOUNDARY A ==============================

                         PARTICIPANT / MEMBER ZONE
       +----------------+       +----------------+       +----------------+
       | P02 Broker OMS | ----> | P07 Risk Gate  | ----> | P03 DMA/FIX    |
       +----------------+       +----------------+       +----------------+
                |                       |                        |
                +------------- signed / authorized -------------+
                                     |
============================== TRUST BOUNDARY B ==============================

                              EXCHANGE CORE ZONE
                        no general public ingress

       +-----------------------+       AUTHORIZED       +------------------+
       | P01 Adapter/Assurance | ---------------------> | Nasdaq DSE Core  |
       | + Exchange Simulator  | <--------------------- |                  |
       +-----------------------+     test/approved      +------------------+
                    |                                    |         |
                 trades                             market data   executions
                    v                                    v         v
       +-----------------------+             +---------------------------+
       | P06 Post-Trade        |             | P04 Market Data / Replay  |
       +-----------------------+             +---------------------------+
          |        |       |
        CDBL    Banks   Custodians
          |
============================== TRUST BOUNDARY C ==============================

                 P00 GOVERNANCE / P05 SECURITY & PLATFORM
 IAM | PKI | secrets | CI/CD | SBOM | observability | DR | configuration
```

The external benchmark is mature but should not be copied mechanically. NSE documents member-provided trading front ends, DMA, algorithmic access and exchange co-location, and it performs capacity enhancements as load grows. NSE also provides professional real-time data tiers up to tick-by-tick/full-order-book products and exchange protocols for order entry and trade confirmation. JPX documents arrowhead 4.0, institutional self-trade prevention, mass cancellation and co-location infrastructure; it also introduced lower-latency Layer-1 multicast distribution specifically to improve fairness and determinism. These are architectural precedents, not DSE protocol specifications.

The common bounded contexts are:

| Context | Authority | Key state |
|---|---|---|
| Market Core | Authorized Nasdaq/DSE production engine | sessions, orders, executions, auctions, exchange sequence |
| Broker OMS | TREC/broker | customer orders, broker limits, routing state |
| Risk | P07 under approved policy | reservations, limits, kill state, decision evidence |
| Market Data | DSE-authorized source | normalized events, sequence, snapshots, validity |
| Clearing | DSE | obligations, settlement workflow and exceptions |
| Depository | CDBL | BO ownership and securities balances |
| Cash/NITA/FX | Authorized Dealer bank | cash, NITA and FX/repatriation decisions |
| Investor Access | P08 workflow | application, consent and partner statuses |
| Disclosure | P09 | filings, taxonomy, amendments and publication |
| Surveillance | existing/approved DSE system + P07 integration | alerts, cases and evidence |
| Reference Data | designated DSE masters | instruments, calendar, members, rules |
| Product/Liquidity | DSE/BSEC approval registry | product status, maker programs and analytics |

The following identifiers are mandatory across projects:

```text
event_id          UUIDv7 / sortable 128-bit audit ID; never sequencing authority
source_seq        uint64 monotonic sequence within authoritative stream
business_date     explicit DSE trading date
instrument_id     stable internal uint64, mapped to ISIN/trade code
trec_id           canonical member identifier
client_order_id   broker-scoped opaque string
exchange_order_id opaque source identifier; never parse semantics
trade_id          source namespace + opaque trade ID + business date
bo_account_ref    tokenized reference, not duplicated ownership ledger
rule_set_id       immutable content-addressed effective rule package
money_minor       int64/int128 minor currency units
price_ticks       int64 integer ticks
qty_units         int64 integer shares/units/lots
ts_exchange       source timestamp when available
ts_recv_mono      local monotonic timestamp for latency measurement
```

**Never use IEEE floating point for booked prices, money, fees, margin, quantity or settlement calculations.** Monetary representation is integer minor units; price representation is integer tick units under an explicit tick-rule version.

Every durable event uses an explicit versioned envelope:

```json
{
  "schema": "onemarket.trade.executed.v1",
  "event_id": "019b7c...",
  "source": "exchange-sim",
  "source_seq": 918233,
  "business_date": "2026-12-12",
  "occurred_at": "2026-12-12T04:00:00.123456789Z",
  "rule_set_id": "sha256:...",
  "correlation_id": "019b7b...",
  "payload": {
    "trade_id": "SIM-8871",
    "instrument_id": 123456,
    "buy_order_id": "E-201",
    "sell_order_id": "E-198",
    "price_ticks": 10425,
    "qty_units": 500
  }
}
```

Schema rules are strict: additive optional fields may remain within a major version; field removal, changed units, changed meaning or changed ordering semantics require a new major version. Producers own schemas. Consumers are forbidden from inventing missing fields.

The broker-facing sandbox risk contract is illustrative rather than a claim about DSE's existing interface:

```http
POST /api/v1/risk/check-order
Authorization: Bearer <sandbox-token>
Idempotency-Key: 019B...
Content-Type: application/json
```

```json
{
  "trec_id": "TREC-0001",
  "account_ref": "tokenized-account",
  "client_order_id": "C-12345",
  "instrument_id": 123456,
  "side": "BUY",
  "price_ticks": 10425,
  "qty_units": 500,
  "time_in_force": "DAY"
}
```

```json
{
  "decision": "ALLOW",
  "decision_id": "019B...",
  "rule_set_id": "sha256:...",
  "reservations": [
    {
      "type": "CASH",
      "currency": "BDT",
      "amount_minor": 5212500
    }
  ]
}
```

Mutating REST operations require `Idempotency-Key`; the server stores the request hash and result for a documented retention window. Reuse with a different body returns a conflict. gRPC command messages contain a `command_id`; stateful control-plane mutations also use `expected_version` where optimistic concurrency is appropriate.

Ordering rules are explicit:

| Failure or ambiguity | Required behavior |
|---|---|
| Client retries before acknowledgement | Return the same logical outcome; never create a second logical order. |
| Connection fails after route | State becomes `UNKNOWN_PENDING_RECONCILIATION`; never assume reject. |
| Duplicate execution | Journal arrival but deduplicate booking by source namespace + execution/trade ID. |
| Market-data sequence gap | Mark book invalid; recover via snapshot/gap mechanism; automated clients cannot treat it as live-valid. |
| Out-of-order packet | Bounded reorder buffer; unresolved gap triggers recovery. |
| Risk service unavailable | Fail closed for exposure-increasing commands; cancel/reduce-only exceptions require explicit policy. |
| Kafka unavailable | Hot path follows its own journal/outbox durability policy; Kafka is not the authoritative order journal. |
| PostgreSQL unavailable | Critical execution processing does not synchronously depend on it. |
| Clock degraded | Sequence processing continues, but latency-quality state becomes degraded and alerts fire. |
| Crash after durable acceptance | Journal replay restores exact state; externally visible duplicate command is prohibited. |
| DR failover | Fence old primary first; split-brain is a stop-line condition. |

The core risk invariants are `RI-01` through `RI-10`: cash reservations cannot exceed authorized resources; securities reservations cannot exceed available/borrow-authorized holdings; tick/lot/market-control validation is rule-versioned; all orders require enabled member/account/session/instrument entitlement; kill switches are atomic by configured scope; self-trade prevention is deterministic when enabled; cash/quantity reservation conservation holds across execution/cancel/expiry; invalid market data cannot drive automated execution; activated rule versions are immutable; and surveillance analytics can generate evidence/alerts but cannot autonomously impose legal sanctions.

A stateful hot-path service has an append-only journal with preallocated segments, monotonically increasing local sequence, per-record checksum, deterministic snapshots and a documented durability point. Production may require synchronous replication before acknowledgement, or local durable persistence plus a defined replication model; the choice is made only after the actual DSE/vendor RPO/SLA is known. A latency target is never allowed to weaken a legally required durability guarantee.

Clock architecture should use PTP for the latency-sensitive domain, with redundant approved grandmasters and monitored clock offset, while NTP remains suitable for less-sensitive management hosts. The proposed engineering target is no more than 1 microsecond host offset in the low-latency domain and no more than 100 microseconds for ordinary application hosts, but those are **OneMarket acceptance targets**, not claims about existing DSE infrastructure.

The default technical stack is:

| Function | Default |
|---|---|
| Deterministic hot path | C++23, CMake/Ninja, clang/gcc, bounded allocations |
| IPC | lock-free SPSC/MPSC queues; Aeron when measured and justified |
| Binary internal schema | SBE where compact deterministic encoding matters |
| Exchange boundary | only authorized Nasdaq/DSE/FIX specifications |
| Control plane | Go + gRPC/protobuf + OpenAPI |
| Async backbone | Apache Kafka |
| Transactional state | PostgreSQL |
| Tick/history analytics | ClickHouse |
| Archive | S3-compatible object storage with immutability where required |
| Critical OS | hardened Linux; bare metal for demonstrated latency need |
| Config/IaC | Ansible + Terraform/OpenTofu or DSE equivalent |
| Telemetry | OpenTelemetry, Prometheus, Grafana, structured logs, SIEM export |
| Identity | OIDC/SAML humans, mTLS workload identity, RBAC/ABAC |
| Secrets | approved HSM/Vault-class manager; no repository secrets |
| Supply chain | signed artifacts, reproducible builds, SBOM, provenance, dependency pinning |

Kafka, PostgreSQL, REST, Kubernetes and gRPC are intentionally **not** inserted synchronously between every order and its latency-critical state transition. Kafka is for asynchronous publication and integration, not matching/order durability.

The threat model includes broker credential compromise, replay/forged messages, message floods, privileged insiders, supply-chain compromise, market-data spoof/staleness, journal modification, ransomware, KYC exfiltration, unauthorized rule changes, time-source manipulation and DR split-brain. Required countermeasures include mTLS and certificate rotation, sequence/replay protection, participant rate limits, segmented management/trading networks, least privilege/JIT administration, four-eyes rule activation, signed builds/configuration, immutable audit records where required, EDR/SIEM, offline or immutable backups, time-source monitoring and writer fencing.

CPMI-IOSCO's PFMI provides the correct governance model: an FMI needs clear legal basis, governance and comprehensive risk management; operational dependence on third-party critical service providers does not transfer ultimate responsibility away from the FMI.

## Project portfolio specification

The budget values below reconcile the previously proposed incremental OneMarket program. They are **planning envelopes**, not quotations. They exclude the separately reported Nasdaq procurement.

| Project | Budget, crore BDT | Peak build team | Primary deliverable |
|---|---:|---:|---|
| P00 Architecture/governance/dev platform | 2.5 | 4–6 | OneMarket paved road and common contracts |
| P01 Nasdaq assurance + deterministic simulator | 4.0 | 5–7 | Exchange simulator and vendor-certification harness |
| P02 Domestic broker OMS | 7.0 | 8–10 | Broker OMS/reference platform |
| P03 Institutional FIX/DMA/algo/connectivity | 7.0 | 6–8 | Institutional execution gateway |
| P04 Market data/reconstruction/replay | 6.0 | 6–8 | Professional data plane |
| P05 Network/DC/DR/security | 8.0 | 6–8 | Resilient hardened infrastructure |
| P06 Clearing/settlement/netting | 7.0 | 7–9 | Post-trade orchestration/reconciliation |
| P07 Risk/surveillance | 6.0 | 6–8 | Deterministic risk + evidence-driven surveillance |
| P08 International investor access | 4.0 | 5–7 | Global Access workflow |
| P09 Structured disclosure/XBRL | 3.0 | 4–6 | DisclosureHub |
| P10 Liquidity/products | 3.0 | 3–5 | Market-quality/product enablement |
| **Subtotal** | **57.5** | | |
| **15% contingency** | **8.625** | | |
| **Program total** | **66.125** | | |

**P00 — Enterprise architecture, governance and shared developer platform.** Charter: establish the context map, IDs, schema/versioning policy, environment model, IAM/RBAC, Git/CI/CD, signed artifact pipeline, SBOM, infrastructure templates, ADR/RFC process, test evidence format and certification workflow. Epics are `P00-E01 BaselineInventory`, `P00-E02 CanonicalContracts`, `P00-E03 SecureSupplyChain`, `P00-E04 ADRChangeControl`, `P00-E05 EnvironmentCertification`. P00 is done when every P01-P10 repository/service inherits common build/security controls, every external interface has an owner and schema version, clean-runner builds are reproducible, and no developer environment contains production credentials.

**P01 — Nasdaq integration assurance and deterministic exchange simulator.** Charter: create an independent reference model, simulator, load harness and migration-assurance platform without reproducing proprietary Nasdaq implementation details. Epics are `P01-E01 ReferenceOrderBook`, `P01-E02 SimulatorGateway`, `P01-E03 JournalReplay`, `P01-E04 AuthorizedAdapterAbstraction`, `P01-E05 VendorAcceptanceHarness`. The simulator implements only rules supported by public/authorized requirements. Same seed/configuration must produce byte-identical journal/state hashes; crash/replay must reconstruct identical state; all synthetic accepted orders must reconcile. Any adapter requiring unavailable Nasdaq specifications remains an interface stub.

**P02 — Domestic broker OMS.** Charter: provide a modern OMS/reference implementation for brokers that need one while preserving the ability of capable brokers to operate independently certified OMSs. Epics are `P02-E01 OrderLifecycle`, `P02-E02 CashPositionReservations`, `P02-E03 ExchangeRoutingDropCopy`, `P02-E04 PortfolioBackOfficeReconciliation`, `P02-E05 BrokerAdminClientTerminal`, `P02-E06 LegacyMigration`. Acceptance requires idempotent client commands, no risk bypass, no duplicate execution booking, full end-of-session reconciliation and signed pilot-broker UAT. The economic premise should be tested against the reported FlexTrade/local cost differential, not assumed.

**P03 — Institutional FIX/DMA/algorithmic execution and fair-access connectivity.** Charter: expose controlled institutional execution with broker sponsorship, pre-trade risk, session rate limits, kill switches, drop copy and reference TWAP/VWAP/POV strategies. Epics are `P03-E01 LicensedFIXSession`, `P03-E02 DMAControls`, `P03-E03 DropCopyRecovery`, `P03-E04 ReferenceAlgos`, `P03-E05 FairAccessLatency`. FIX implementation comes exclusively from an authorized specification. No participant gets an undocumented order type, physical path or network class. Same-service-tier participants must be tested for materially equivalent connectivity. NSE's DMA/algo/co-location design and JPX's deterministic multicast/co-location model are useful fairness benchmarks.

**P04 — Market data distribution, reconstruction and replay.** Charter: consume the licensed source feed, normalize and sequence it, detect gaps, provide snapshot/recovery, reconstruct books, retain tick history and permit deterministic replay. Epics are `P04-E01 FeedAdapter`, `P04-E02 NormalizerSequencer`, `P04-E03 BookRecovery`, `P04-E04 HistoricalWarehouse`, `P04-E05 ReplayEntitlements`. A packet-loss fixture must yield 100% gap detection; no sequence regression is permitted; reconstructed state must equal its golden hash; a stale/invalid book cannot silently become valid. DSE publicly confirms that it already offers an MDS real-time feed, but the reviewed public material does not establish whether it exposes a full native order-by-order feed equivalent to NSE's tick-by-tick product; the orchestrator must not invent such capability.

**P05 — Network, data center, disaster recovery and security.** Charter: discover and harden the existing DSE estate before buying new infrastructure. Epics are `P05-E01 AssetTopologyCMDB`, `P05-E02 NetworkPTPRedundancy`, `P05-E03 HardenedLinuxIAM`, `P05-E04 DRFencingReplication`, `P05-E05 ObservabilityBackupSOC`. Acceptance requires approved RTO/RPO by tier, tested writer fencing, a successful restore/game-day, admin MFA/least privilege, measured time synchronization and a capacity plan derived from actual traffic. DSE has confirmed a new data center was inaugurated in 2023, but its current rack layout, primary/DR relationships and low-latency topology were not verified in public primary material.

**P06 — Clearing, settlement, netting and custodian integration.** Charter: create a canonical post-trade ledger and orchestration layer while preserving DSE, CDBL, banks and custodians as distinct authorities. Epics are `P06-E01 CanonicalTradeObligation`, `P06-E02 NettingRuleEngine`, `P06-E03 CDBLAdapter`, `P06-E04 BankCustodianESS`, `P06-E05 ExceptionReconciliation`, `P06-E06 T1NettingCertification`. Every execution must map to one canonical trade record and the applicable settlement obligation or explicit exemption. Re-running obligation calculation from the same authoritative events/rule pack must produce the same result. CDBL production APIs remain stubs until formally supplied. DSE's current clearing description and CDBL's depository role make this authority split essential.

**P07 — Risk and surveillance.** Charter: implement deterministic pre-trade controls and an explainable surveillance evidence pipeline, integrating with rather than silently replacing existing surveillance systems. Epics are `P07-E01 RiskInvariantLibrary`, `P07-E02 RuleConfigApproval`, `P07-E03 KillSTPRateControl`, `P07-E04 SurveillanceRules`, `P07-E05 EvidenceCases`, `P07-E06 ModelGovernance`. Every allow/reject result records its immutable rule-set ID. Synthetic spoofing, layering, wash-trade and excessive-cancel scenarios form a labeled regression suite. ML may prioritize cases but cannot autonomously determine regulatory guilt or sanctions. BSEC's authority over exchange rules and market controls makes human/regulatory traceability mandatory.

**P08 — International investor onboarding and market-access gateway.** Charter: coordinate the nonresident investor journey across applicant, Authorized Dealer/NITA, custodian, broker and CDBL/BO workflows. Epics are `P08-E01 ApplicantWorkflow`, `P08-E02 ConsentDocumentVault`, `P08-E03 AD-NITAAdapter`, `P08-E04 BO-CustodianBrokerAdapters`, `P08-E05 FXRepatriationStatus`, `P08-E06 AccessibilityAnalytics`. A workflow state cannot become `APPROVED` merely because OneMarket believes it is approved; the appropriate bank, broker, custodian or depository must provide a signed system callback or recorded human attestation. Bangladesh Bank's November rules specifically retain the AD's role while supporting online NITA workflows.

**P09 — Structured issuer disclosures/XBRL.** Charter: create a machine-readable filing, validation, amendment and dissemination system. Epics are `P09-E01 IssuerIdentityFiling`, `P09-E02 XBRLValidation`, `P09-E03 TaxonomyGovernance`, `P09-E04 AmendmentLineage`, `P09-E05 BilingualPublicationAPI`. The orchestrator may build the framework and synthetic taxonomy immediately, but production taxonomy and mandatory filing fields require BSEC/DSE accounting/regulatory approval. Original filings are immutable; corrections are linked amendments, never silent overwrites.

**P10 — Liquidity, market making and new products.** Charter: create market-quality analytics, maker-obligation monitoring and product-enablement tooling, not an autonomous product launcher. Epics are `P10-E01 MarketQualityBaseline`, `P10-E02 MakerObligationMonitor`, `P10-E03 ProductApprovalRegistry`, `P10-E04 ETFFixedIncomeDerivativeSandbox`, `P10-E05 FeeIncentiveSimulator`. No production product can be enabled without an attached approval artifact. BSEC's derivatives rules require permission and appropriate product/risk/participant design. A 2026 BSEC review also documented ongoing derivatives-rule/feasibility work, so derivatives should remain gated rather than treated as a completed capability.

Every epic expands to five standard task classes: `-T01 ADR/design`, `-T02 implementation`, `-T03 unit/property tests`, `-T04 integration/security/negative tests`, and `-T05 runbook/evidence`. Example: `P01-E01-T02` means implementation of the P01 reference-order-book epic.

The common definition of done is: code reviewed; schemas versioned; unit/property/integration/negative tests passing; SBOM and build provenance produced; threat model updated; dashboards and alerts defined; rollback tested; runbook assigned to a named owner; data classification/retention applied; no known Sev-1/Sev-2 defect; required human/regulatory approvals attached; and post-release reconciliation successful.

## Runnable MVP, repository and verification framework

The first release is deliberately **simulator-grade**. Its purpose is to validate architecture and engineering discipline before OneMarket knows proprietary DSE/Nasdaq/CDBL interfaces.

```text
onemarket/
├── README.md
├── Makefile
├── adr/
├── contracts/
│   ├── proto/
│   ├── openapi/
│   ├── events/
│   └── authorized/
│       └── README.md       # metadata/pointers, not unlicensed specifications
├── config/
│   ├── instruments/
│   ├── calendars/
│   ├── rules/
│   └── synthetic/
├── cpp/
│   ├── common/
│   ├── exchange_sim/
│   ├── risk_gateway/
│   ├── md_reconstructor/
│   └── bench/
├── go/
│   ├── oms/
│   ├── settlement_mock/
│   ├── surveillance/
│   ├── onboarding_mock/
│   ├── disclosure_mock/
│   └── reference_data/
├── db/
│   ├── postgres/
│   └── clickhouse/
├── deploy/
│   ├── docker-compose.yml
│   ├── ansible/
│   └── terraform/
├── tests/
│   ├── fixtures/
│   ├── property/
│   ├── integration/
│   ├── conformance/
│   └── chaos/
├── tools/
│   ├── fixturegen/
│   ├── replayctl/
│   ├── schemactl/
│   └── cert-harness/
├── docs/
│   ├── architecture/
│   ├── runbooks/
│   ├── certification/
│   └── threat-model/
└── manifests/
    ├── program.yaml
    ├── unknowns.yaml
    ├── status.json
    └── traceability.csv
```

Local execution contains **no production endpoint or credential**:

```bash
git clone <approved-repository> onemarket
cd onemarket

cp .env.example .env.local

make bootstrap
make gen-contracts
make build

make test-unit
make test-property

docker compose up -d postgres kafka clickhouse object-store

make seed-synthetic
make run-sim
make run-mvp
make test-integration
make bench-local

make down
```

The local Docker environment contains PostgreSQL, Kafka, ClickHouse and S3-compatible object storage. Compiler, package and container versions are pinned by digest in controlled CI; example scaffolding may use convenient development images, but `latest` is prohibited in signed releases.

Synthetic fixtures use a committed PRNG seed, calendar, instrument configuration and rule set. Each fixture stores its input commands, expected event journal, expected end-state hash and expected reconciliation result. Required fixtures include price-time matching, partial fills, cancel/replace, duplicate commands, insufficient cash/securities, kill switch, price-control rejects, market-data gap/reorder, process death immediately before/after durable acceptance, duplicate execution, settlement failure, corporate-action boundary and future-dated T+1/netting scenarios.

No fixture is labeled `DSE_PRODUCTION_BEHAVIOR` unless its behavior is derived from an approved specification. Otherwise it is explicitly `SYNTHETIC_REFERENCE`.

Benchmarking is open-loop to avoid coordinated omission. Test families include Poisson arrivals, deterministic bursts, 50/90/99% cancellation mixes, hot-symbol skew, broad-symbol distribution, opening-session bursts, market-data recovery, risk-reject storms, journal persistence pressure, reconnect storms and injected subsystem failures.

Every performance report records CPU/microcode, core affinity, NUMA layout, RAM characteristics, NIC/firmware, kernel, compiler flags, BIOS/power profile, IRQ affinity, topology, PTP state and offered load.

Initial **MVP targets**, which are engineering objectives rather than claims about DSE, are:

| Metric | MVP | Broker pilot | Exchange production |
|---|---:|---:|---|
| Simulator match p50 | ≤10 µs | informational | not applicable to Nasdaq claim |
| Simulator match p99 | ≤50 µs | informational | not applicable |
| Simulator p99.9 | ≤150 µs | informational | not applicable |
| Broker OMS+risk internal p99 | ≤250 µs | ≤100 µs on reference bare metal | contractual after real-interface testing |
| Market-data normalization p99 | ≤250 µs | ≤100 µs | contractual after source-feed testing |
| Replay state-hash match | 100% | 100% | 100% |
| Accepted synthetic-order loss | zero | zero | zero under approved durability contract |
| Injected feed-gap detection | 100% | 100% | 100% |
| p99.9 reporting | mandatory | mandatory | mandatory |

A throughput result is invalid if it is achieved by violating a correctness invariant, dropping unreported messages or hiding overload. Results report offered and achieved rates separately.

Testing includes property tests for conservation of cash and quantity, deterministic price-time ordering, fill monotonicity, idempotency, replay equality and snapshot equivalence; model-based testing compares the optimized C++ implementation against a deliberately simple reference model; fuzzing targets parsers and journal recovery; sanitizers are used in nonproduction builds; failure injection covers process kill, disk full/slow, packet loss/reorder, Kafka failure, PostgreSQL failover, time offset, certificate rotation and DR fencing.

The MVP exit condition is an end-to-end synthetic journey:

```text
synthetic investor/broker
        |
        v
P02 OMS -> P07 Risk -> P01 Exchange Simulator
                          |
                          +-> P04 market data -> reconstruct -> ClickHouse -> replay
                          |
                          +-> P06 settlement mock -> reconciliation
                          |
                          +-> P07 surveillance -> evidence/case
                           
P08 international onboarding mock -> fake AD/CDBL/custodian/broker callbacks

P09 synthetic structured filing -> validate -> publish -> amend
```

The same seeded run must yield the same authoritative journal and state hashes.

The program has six environment classes: `DEV`, `SIM`, `VENDOR-CERT`, `BROKER-PILOT`, `PREPROD`, and `PROD`. Only `PROD` may contain live market connectivity, and entry into it requires a human-signed release authorization. No autonomous agent may raise its own environment ceiling.

## Orchestrator execution model, dependency DAG and release governance

The dependency graph is:

```text
P00 ─┬─> P01 ─┬─> P02 ─┬─> P03 ────────────────┐
     │         │        ├─> P06 ─> P08          │
     │         │        └─> P07 ─> P03          │
     │         └─> P04 ─┬─> P06                 │
     │                  └─> P07                 │
     ├─> P05 ─────────────> P03/P04/P06/P07/P08 │
     └─> P09 ────────────────────────────────────┤
                                                v
                                               P10
```

The exchange-grade critical path is **P00 → P01/P05 → P02/P07 → P04/P06 → P03 → P10**. P08 and P09 run substantially in parallel once P00/P05 have established identity, security, data and environment controls.

Agent ownership is explicit:

| Agent | Owns | Forbidden |
|---|---|---|
| `chief-architect` | context map, ADRs, contracts, compatibility | self-approve security exceptions |
| `cpp-hotpath` | P01/P03/P04/P07 deterministic C++ | invent proprietary exchange protocol |
| `broker-oms` | P02 | redefine exchange rules |
| `posttrade` | P06 | invent CDBL/bank semantics |
| `platform-sre` | P00/P05 | deploy to PROD without release authorization |
| `security` | IAM, secrets, supply chain, threat model | waive own findings |
| `investor-access` | P08 | approve KYC/NITA/FX |
| `issuer-data` | P09 | invent regulatory taxonomy |
| `market-structure` | P10 | activate unapproved products |
| `qa-certification` | independent conformance and traceability | modify application logic merely to pass tests |
| `finops-pmo` | TCO, benefit validation, program status | book unverified benefits |

A machine-readable task uses this contract:

```yaml
task_id: P01-E01-T02
project: P01
owner_role: cpp-hotpath
status: READY
priority: critical

inputs:
  - contract: contracts/events/order-command-v1.json
  - adr: adr/ADR-0012-simulator-ordering.md

outputs:
  - cpp/exchange_sim/src/order_book.cpp
  - tests/property/order_book_properties.cpp

dependencies:
  - P00-E02-T03

unknowns: []

acceptance:
  - same seed and config produces identical journal SHA-256
  - total executed plus resting plus canceled quantity is conserved
  - price-time priority reference-model comparison passes

production_access: false

required_reviews:
  - chief-architect
  - qa-certification
  - security

trace:
  requirement_ids:
    - REQ-DET-001
    - REQ-ORD-001
```

Permitted task states are `BACKLOG`, `READY`, `IN_PROGRESS`, `BLOCKED`, `REVIEW`, and `DONE`. A regulatory, legal, production-interface or source-of-truth ambiguity becomes `BLOCKED-STAKEHOLDER`; the orchestrator may continue unrelated work but may not manufacture an assumption. A security-critical problem or trade/settlement reconciliation mismatch becomes `STOP-LINE`.

Integration cadence is daily contract/unit/property testing, twice-weekly integrated build, weekly architecture-and-unknowns review, biweekly end-to-end deterministic release candidate, and monthly steering evidence pack.

ADRs are immutable once accepted. Changed decisions create superseding ADRs rather than editing historical decisions. Every production binary has build provenance and an SBOM. Every deployment records binary digest, configuration/rule digest, schema versions, migration set, approvers and rollback target.

The human gates are:

| Gate | Purpose |
|---|---|
| A0 Scope/Legal | licensing, procurement and authority are established |
| A1 Architecture | context boundaries, ADRs, contracts and threat model approved |
| A2 Build Quality | tests, fuzzing, SBOM and code review complete |
| A3 Resilience/Performance | benchmark, capacity, recovery and DR evidence approved |
| A4 Participant/Regulatory | broker/CDBL/bank/BSEC/vendor UAT or approval as applicable |
| A5 Production | explicit DSE release authorization, window and rollback |
| A6 Benefits Closure | finance/audit verifies cost and operating outcome |

Migration never dual-submits a live order into two matching engines. Shadow comparison uses copied/replayed input or vendor certification environments. A production cutover has a single sequence boundary, configuration freeze, health criteria and rollback deadline. Rollback can restore routing or software, but it can never erase an accepted order, execution or legally authoritative settlement record.

The fair-access design should draw on mature exchange practice but be locally governed. NSE publicly documents member DMA/algo access and co-location, while JPX documents co-location and low-latency multicast improvements designed for fairer deterministic distribution. OneMarket therefore requires published service tiers, transparent eligibility/pricing, equivalent network-path testing within tiers, timestamped capacity/rate policies and no undisclosed premium path.

## Financial model, operational efficiency and international investment case

The proposed incremental portfolio reconciles exactly:

\[
2.5+4+7+7+6+8+7+6+4+3+3=57.5\text{ crore BDT}
\]

\[
57.5\times15\%=8.625
\]

\[
57.5+8.625=\mathbf{66.125\text{ crore BDT}}
\]

This total **must not** absorb the separately reported Tk2.9 billion Nasdaq procurement. P01 and P05 must compare their SOWs against the signed Nasdaq agreement and existing DR/data-center contracts before final approval.

The earlier annual-benefit model also reconciles arithmetically:

| Project | Gross saving | New revenue | Added opex | Net, crore BDT/y | Evidence quality |
|---|---:|---:|---:|---:|---|
| P00 | 0 | 0 | 0.5 | -0.5 | planning assumption |
| P01 | 0 | 0 | 0.5 | -0.5 | planning assumption |
| P02 | 16.0 | 0 | 0 | +16.0 | conditional press-reported cost delta |
| P03 | 0 | 0 | 1.5 | -1.5 | planning assumption |
| P04 | 0 | 3.0 | 1.5 | +1.5 | planning assumption |
| P05 | 3.0 | 1.0 | 1.5 | +2.5 | planning assumption |
| P06 | 1.5 | 0 | 1.0 | +0.5 | planning assumption |
| P07 | 0 | 0 | 1.5 | -1.5 | planning assumption |
| P08 | 0 | 0 | 0.8 | -0.8 | planning assumption |
| P09 | 0 | 0 | 0.5 | -0.5 | planning assumption |
| P10 | 0 | 0 | 0.7 | -0.7 | planning assumption |
| **Total** | **20.5** | **4.0** | **10.0** | **+14.5** | |

The independent check is:

\[
20.5 + 4.0 - 10.0 = \mathbf{14.5}
\]

So the earlier model contains **no arithmetic error**. The weakness is evidentiary: the 16-crore P02 saving has a current reported basis because the November article put the current and proposed annual OMS costs around 23 and 7 crore respectively, but that same source said procurement was not finalized. Most other savings and revenues remain hypotheses requiring measured baselines.

No-double-counting rules are mandatory. P02's 16 crore is already the difference between old and proposed new annual OMS cost; the new cost is not deducted again. P01/P05 expenditures already covered by Nasdaq or existing infrastructure contracts are removed. T+1 funding efficiency experienced by investors/brokers is **market-wide benefit**, not DSE corporate revenue. Foreign portfolio inflow is investor capital, not DSE revenue. Only demonstrable incremental transaction, listing, connectivity or data fees belong in DSE's P&L.

An illustrative funding sensitivity can preserve the earlier staging without presenting it as a forecast:

| Year | Program capex | Net operational benefit | Net cash flow |
|---|---:|---:|---:|
| 2027 | 20.000 | 0 | -20.000 |
| 2028 | 30.000 | 5 | -25.000 |
| 2029 | 16.125 | 10 | -6.125 |
| 2030–2036 | 0 | 14.5/y | +14.5/y |

Under those purely illustrative assumptions, the 2027–2036 NPV is approximately **+16.32 crore at 8%**, **+5.55 crore at 12%**, and **-2.58 crore at 16%**. Undiscounted cumulative cash flow turns positive during 2033. This sensitivity shows why scope deduplication, actual support costs and benefit validation matter: the investment case is not robust to all discount rates.

The production TCO model must separately model software/support, domestic staffing, external vendor staffing, network circuits, hardware refresh, HSM/PKI, security/SOC, data licenses, DR capacity, power/cooling, audit/certification, training, contingency and FX-linked foreign-vendor exposure. Conservative, base and upside scenarios should include schedule delay and adoption sensitivity.

The international-investment program uses measurable accessibility KPIs rather than promises:

| KPI | Target after approved pilot |
|---|---|
| Eligible complete institutional onboarding | median ≤5 business days |
| Repeated document submissions | ≥50% reduction |
| Digitally visible application stages | ≥95% |
| Required structured/English issuer-data coverage | ≥95% after approved phase-in |
| Settlement exceptions older than one day | ≥50% reduction from measured baseline |
| FX/repatriation requests with visible owner/status/timestamps | 100% |
| Professional market-data catalog/SLA | published and measurable |
| Same-tier connectivity fairness | tested and published |
| Broker/data/API certification elapsed time | ≥40% reduction from baseline |

MSCI's framework supports focusing on actual investor experience rather than marketing claims. MSCI's 2026 review explicitly links accessibility to the ability of institutional investors to enter, exit and rely on market infrastructure and information, and it continues to solicit feedback on Bangladesh accessibility after the floor-price change. Bangladesh Bank's NITA reforms and online-onboarding encouragement provide an important foundation for P08, but neither those reforms nor OneMarket can guarantee FX availability, investor allocations or a future MSCI classification.

## First ninety days, production path and open questions

**Days 0–30** establish truth before coding against real infrastructure. P00 appoints source-of-truth owners and opens U-001 through U-010. Legal/procurement obtains the Nasdaq and FlexTrade agreements and licensed interface specifications. Infrastructure produces the actual asset/network/DR map. Clearing obtains CDBL, bank/ESS and settlement documentation. Finance establishes current total operating costs. Engineering freezes the canonical event envelope, fixed-point conventions, identifier model, environment tiers, CI pipeline and data-classification policy. A local PostgreSQL/Kafka/ClickHouse/object-store environment and deterministic fixture generator come online without any production connectivity.

**Days 31–60** produce the runnable vertical slice. P01 delivers the deterministic reference book, journal, snapshot and replay. P02/P07 connect an OMS state machine and risk reservations to it. P04 publishes synthetic sequenced market data and rebuilds the book. P06 consumes executions and produces deterministic settlement obligations. P07 produces surveillance evidence from synthetic abuse scenarios. P08 executes a fake investor journey through stub Authorized Dealer/CDBL/custodian/broker callbacks. P09 validates and publishes a synthetic structured filing. The first open-loop benchmark and crash/replay campaign is published with its complete hardware/methodology record.

**Days 61–90** turn the local MVP into a certification-ready platform. All requirements enter a traceability matrix. Security completes the first threat-model review, fuzzing campaign and DR/failure-injection exercise. If and only if U-001 clears, engineering implements the first licensed vendor-test adapter. A willing broker receives a test-environment pilot plan covering data handling, UAT, rollback, support and training. Finance replaces assumptions with validated P02/P05/P06 baseline data. The steering group then explicitly chooses `SIMULATOR_ONLY`, `VENDOR_CERTIFICATION` or `BROKER_PILOT`; an autonomous orchestrator cannot promote itself beyond that decision.

The longer roadmap is deliberately conditional. In 2027 H1 the target is P00, simulator and end-to-end MVP. In 2027 H2 the target is broker pilot, authorized adapter certification and infrastructure remediation, with T+1/netting support following actual approved rules. In 2028 the program can support Nasdaq migration assurance according to the **signed vendor schedule**, not the press timetable, while adding production market-data, clearing, risk and limited institutional-access services. In 2029 it can scale independent broker OMS adoption, international onboarding, structured disclosures and a fair-access connectivity pilot. From 2030, new product and derivatives capabilities remain dependent on BSEC/DSE approval, market demand, settlement readiness and demonstrated risk controls. BSEC's derivatives rules and its 2026 feasibility work make that regulatory sequencing essential.

The minimum traceability matrix begins with these requirements:

| Requirement | Verification |
|---|---|
| `REQ-AUTH-001` No production connectivity without written authorization | deployment-admission policy test |
| `REQ-DET-001` deterministic journal/replay | golden state-hash test |
| `REQ-ORD-001` monotonic source ordering | gap/reorder tests |
| `REQ-IDEM-001` duplicate command never creates duplicate logical order | property/integration test |
| `REQ-RISK-001` exposure-increasing order cannot bypass risk | negative bypass test |
| `REQ-MD-001` gapped book cannot be used as valid | packet-loss recovery test |
| `REQ-SET-001` every execution has one settlement disposition | EOD reconciliation |
| `REQ-ONB-001` partner approval needs authoritative evidence | workflow negative tests |
| `REQ-DISC-001` original filing immutable and amendments linked | version/storage test |
| `REQ-PROD-001` product activation requires approval artifact | admission-policy test |
| `REQ-SC-001` every release has signed provenance/SBOM | CI policy |
| `REQ-DR-001` old writer fenced before DR promotion | DR game day |

The remaining open questions are intentionally narrow and actionable: obtain the licensed Nasdaq/DSE protocol and capacity specifications; obtain the signed 2026 Nasdaq SOW; validate the FlexTrade/local OMS economics; discover the actual DSE network/DR topology; obtain CDBL and bank interfaces; acquire final T+1 and scrip-netting rules; establish current surveillance interfaces; confirm market-data redistribution rights; and obtain a binding data-residency/retention matrix.

Until those gates clear, the orchestrator has enough information to begin **P00, P01 simulator development, the P02/P07 synthetic OMS/risk vertical slice, P04 reconstruction/replay, P06 settlement mock, P08 workflow mock and P09 filing mock immediately** without making unsupported assumptions or touching live DSE infrastructure.