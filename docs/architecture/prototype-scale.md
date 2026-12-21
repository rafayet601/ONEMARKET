# Prototype scale assessment

2026-12-14 | SYNTHETIC_REFERENCE | Local engineering diagnostic

## Measurement decision

Keep the M1 through M4 evidence reproducible. Run a short, single-instrument open-loop diagnostic against the real release book and separately time complete offline batches with risk checks, durable journals, history capture, replay and reconciliation enabled. Fix intended arrival times before dispatch. Count queued work through drain. Check the result of every operation outside the timed section. Fail on lost or divergent outcomes and retain noisy timing observations for review. Leave the M6 certification workload, milestone reviews and environment ceiling unchanged.

## Risk process lifetime

The initial 256-request medians were 4,901 ms for a fresh broker session and 1,863 ms for post-trade including broker verification. Both paths launched a process per eligible request. Use one private child per offline batch. Keep one synchronous check under the reservation lock, bind each response to its ordinal, exact input and rule identifier, and fail the entire batch on any disagreement, timeout, unexpected output or failed process exit. Require a clean terminal check before pinning receipts or dispatch. Retain the original standalone interface and durability boundaries. All nine output hashes matched across the change.

## What improved

Run `make assess-scale`. The [driver](../../tools/scripts/assess_scale.py) writes a fresh JSON report under `build/scale/assessment.*/`. The CI build job prints the same measurements. Each result below is the median elapsed time in milliseconds for three independent **whole batches**. One pair is one seller and one buyer with compatible limits. The fixture scales funding and attempt budgets with pair count. The exchange receives a closing cancel per order as well. The broker measurement includes startup, reservations, journal persistence, replay and reconciliation. Post-trade repeats broker verification before settlement and surveillance. Capture and both replay modes include CLI startup.

| Requests | Trades | Broker before | Broker after | Capture | Full replay | Checkpoint replay | Post-trade before | Post-trade after |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 8 | 4 | 228 | 205 | 85 | 49 | 47 | 91 | 40 |
| 64 | 32 | 1,314 | 869 | 106 | 49 | 48 | 509 | 52 |
| 256 | 128 | 4,901 | 3,354 | 148 | 55 | 51 | 1,863 | 101 |

[Before](../certification/scale-before.json) and [after](../certification/scale-after.json) include all batch runs, host metadata and hashes. For 256 requests the medians fell by 32% and 95% respectively. These exploratory runs used the same Apple M2 laptop, 8 GiB RAM and Clang 23 release build with OS scheduling. Power and background load were uncontrolled. Each size is checked against [pre-change journal, feed and ledger hashes](../../tests/fixtures/sim/scale-hashes.json). Investigate any change before replacing a fixture. Never update a hash simply to clear CI.

## Why average throughput hides the queue

The [book probe](../../cpp/bench/book_probe.cpp) precomputes 4,000 commands per session, five sessions per profile. Arrivals follow a fixed schedule even when the single book thread falls behind. Steady matching alternates 100 same-price sell orders with 100 crossing buys. The burst profile schedules 500 commands simultaneously every 500 µs. Cancellation replaces all buys with valid cancels. The rejection case sends invalid prices. These are synthetic stress points chosen to expose queuing.

| Book workload | Offered commands/s | Achieved commands/s | Response p50 µs | p99 µs | p99.9 µs | Finished after offer window |
|---|---:|---:|---:|---:|---:|---:|
| Steady | 100,000 | 100,000 | 0.17 | 1.46 | 18.58 | 0 |
| Steady | 1,000,000 | 1,000,000 | 0.17 | 3.33 | 36.54 | 0 |
| Bursts of 500 | 1,000,000 | 1,000,000 | 50.79 | 122.33 | 144.13 | 0 |
| Overload | 10,000,000 | 5,317,795 | 171.32 | 403.85 | 422.68 | 9,253 |
| 50% cancels | 1,000,000 | 1,000,000 | 0.13 | 1.21 | 8.33 | 0 |
| Price rejects | 1,000,000 | 1,000,000 | 0.08 | 0.29 | 3.79 | 0 |

Response spans scheduled arrival through completion. Nearest-rank percentiles pool 20,000 samples per row. Achieved rate counts all completions, including rejects, over the sum of each offer window plus its drain. All 120,000 commands passed outcome, FIFO and conservation checks. At the same nominal million commands/s, bursts raised response p99 to 122 µs while book service p99 remained 1.13 µs. Waiting dominated. The burst misses the [MVP response objectives](../spec/onemarket-technical-handoff.md) of 10 µs p50 and 50 µs p99. Overload misses all three objectives. No messages were discarded to achieve those numbers.

These millisecond-scale sessions omit network, serialization, risk, persistence, replication and fan-out. The in-memory book has a 4,096 unique-command ceiling. The OMS caps a batch at 2,048 requests. Neither result establishes a sustained exchange rate. The internal 250 µs p99 targets for OMS plus risk and feed normalization remain unmeasured. Whole-batch timings cannot establish those percentiles.

## Bangladesh capacity plan

Use [Jane Street's performance engineering work](https://www.janestreet.com/performance-engineering/) for its attention to determinism and tail latency, and [Citadel Securities' market data engineering description](https://www.citadelsecurities.com/careers/details/c-market-data-engineer/) for feed integrity across trading and research. Neither publishes an equivalent OneMarket workload here. A trading firm's packet throughput cannot set DSE matching capacity.

[BSEC describes the exchange's fair and transparent trading role](https://www.sec.gov.bd/stock-exchange). [Nasdaq's 2014 DSE announcement](https://ir.nasdaq.com/news-releases/news-release-details/dhaka-stock-exchange-goes-live-new-trading-engine-powered-nasdaq) documents a historical deployment. Current capacity, commercial scope and licensed behavior require [stakeholder evidence](../../manifests/unknowns.yaml). For the exchange simulator, measure participant fairness and deterministic sequencing alongside latency. For the broker, measure reservation integrity and per-account contention. For post-trade, use [CPMI-IOSCO Principle 17](https://www.bis.org/committees/cpmi/pfmi/overview) as a reference for scalable capacity and recovery.

Request authorized, anonymized counts for orders, replaces, cancels, rejects, trades, depth updates, retransmits, reconnects and subscriber fan-out by session phase, member and symbol. Preserve 1 ms, 10 ms and 1 s peaks, cross-symbol correlations and opening bursts. Measure output work separately. As a comparative stress scenario, [EU RTS 7 Article 11](https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX%3A32017R0584) uses twice a five-year peak message rate. Treat that as an international comparator only. Record any shorter observation window. Defer a numeric DSE target until authorized traffic histograms, service levels and hardware are available.

## Follow-up

The [load and recovery measurements](../certification/load-and-recovery.md) extend this single-book baseline with bounded journal commits, four instruments, saturation, recovery and longer open-loop profiles. The [scheduled portfolio comparison](../certification/continuous.md#scheduled-orders-and-worker-startup) covers the complete durable path. The [self-trade index](self-trade-index.md) isolates the lookup and maintenance tradeoff. The [M6 performance record](../certification/M6-evidence.md#local-performance) covers internal OMS and feed latency.

## Priorities identified in the initial assessment

1. **Durability and bursts.** Instrument the [journal](../../cpp/exchange_sim/src/journal.cpp) around writes, syncs, durable marker publication and acknowledgement. A fresh run syncs each command group. Compare bounded group commit under slow disk and process kills. Preserve ordering, refuse admission explicitly before acceptance when saturated and verify zero acknowledged loss. Keep the current sync contract until those tests pass.
2. **Risk and fairness.** Time lock wait, the [self-trade scan](../../go/oms/session.go), gateway round trips and reservation separately. Compare an indexed per-account best price with the reference model. Measure worst-member wait under hot-symbol skew and high cancellation rates. Preserve one deterministic book writer per ownership partition and a single authority over cross-symbol collateral.
3. **Feed and recovery.** The [file reader](../../tools/replayctl/replayctl.py) now streams verified records to private storage. The [two-subscriber exercise](../certification/M3-evidence.md#slow-subscriber-and-file-replay) covers local interruption, late delivery and hash-checked recovery. Capture and warehouse reads still incur separate costs. The [full desk exercise](../certification/continuous.md#working-order-capacity-and-recovery) measures cold process restart. Network fan-out and distributed recovery remain unverified. Historical playback remains ineligible for automation.
4. **Settlement and surveillance.** The [recovery design](posttrade-recovery.md) and [M4 results](../certification/M4-evidence.md) cover delayed, missing, failed and duplicate legs, retry after abrupt termination, and rolling surveillance windows checked against the original detector. [Receipt replay](receipt-replay-cost.md) now prepares the closed portfolio once per invocation. Five local trials at 128 trades and 20 revisions cut median grouped delivery from 217 to 165 ms. A fresh process still verifies every revision. Next measure larger changing histories and fault injection at the remaining filesystem boundaries. Keep bank and depository interfaces synthetic.
5. **Capacity review.** Rerun this diagnostic for each change. Compare identical profiles, compiler flags and hosts. Keep performance informational on shared CI. For the later M6 campaign add longer fixed-rate and Poisson loads, hot and broad books, 90% and 99% cancels, multi-member isolation, sustained backlog, failure injection and recovery time. Test actual topology, clocks, failover fencing and data retention only after the relevant approvals. [STOP-LINE 1](../incidents/STOPLINE-1.md) still blocks the Compose stack and release.
