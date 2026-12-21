# Should OneMarket build a production matching engine?

2026-12-14 · Engineering recommendation for review · Simulator only

Keep the independent C++ matching engine as a reference for market rules, replay and load testing. Use authorized conformance tests for exchange integration. Revisit an independently designed production engine if DSE needs capabilities that the contracted system cannot provide.

[Nasdaq's DSE announcement](https://ir.nasdaq.com/news-releases/news-release-details/dhaka-stock-exchange-extends-technology-partnership-nasdaq) describes an X-stream INET upgrade. Its [matching platform overview](https://www.nasdaq.com/products/fintech/eqlipse/trading-technology/exchange-matching) describes configurable markets. Neither establishes the deployed DSE configuration, service levels, licensing terms or recovery commitments. The [open decisions](../../manifests/unknowns.yaml) reserve the interfaces for U-001 and the contract, capacity and recovery review for U-002.

| Approach | Potential gain | Cost or blind spot |
|---|---|---|
| Infer Nasdaq internals from observed outputs | A model might reproduce common examples quickly. | Different engines can produce the same fills. Outputs alone cannot establish sequencing under concurrent arrival, durable acknowledgement, leader fencing or disaster recovery. Behavior can change across configurations and releases. |
| Independent simulator and authorized adapter | Reproducible expectations, controllable faults and the ability to compare vendors against one set of rules. | DSE and the vendor must provide approved rules, fixtures and test access. Local agreement covers only the scenarios tested. |
| Independent production core | Control over scheduling, market features, deployment and operating costs. | OneMarket would own fair sequencing, auditability, availability, upgrades, on-call operations, external certification and migration. Compare full lifecycle costs after contract review. |

## Where the next infrastructure work pays off

The [M6 laptop benchmark](../certification/M6-evidence.md#local-performance) completed the steady book workload at 200,000 commands/s. Scheduled p99.9 response took 1,212 µs against the 150 µs objective. Cold OMS p99 took 10,059 µs while the warm run took 151 µs. These are separate OneMarket profiles. Neither measures Nasdaq. Matching faster alone cannot address worker startup, storage stalls or a network partition.

A new [open-loop diagnostic](prototype-scale.md#why-average-throughput-hides-the-queue) under concurrent host load offered one million match commands/s for five short sessions of 4,000 commands each. Across 20,000 commands, p99.9 service time was 10.916 µs, wait time 418.250 µs and scheduled response 419.250 µs. The percentiles refer to separate distributions and cannot be added. The earlier equivalent profile measured 36.54 µs scheduled response. The variance makes host scheduling and queueing worth isolating before changing the algorithm. Local report `build/scale/assessment.mj71cjtb/report.json` records this run. Neither short test establishes sustained capacity.

1. **Measure the complete order path.** Repeat cold starts, opening bursts and hot instruments on controlled hardware. Separate scheduled arrival, risk, queue, matching, durable commit and publication times. Account for every refusal and every outstanding request after the offer window.
2. **Prove recovery.** Test independent failure domains, loss of a writer, stale leader rejection and restoration from a replica. Compare accepted IDs, execution sequences, balances and settlement obligations. Record acknowledged losses and time to recover against approved objectives. Local restart results cover a narrower failure model.
3. **Compare behavior when authorized.** Replay approved inputs into a certification environment and the reference book. Compare queue priority after amendments, partial fills, auctions, halts, cancellations, recovery gaps and duplicate deliveries. Preserve input, rule version, first divergent event and final state. Investigate differences against the approved rulebook. Keep a single authoritative exchange sequence and never dual-submit live orders.

Reopen the build decision when a measured service gap remains after these tests, the contract review permits the work and the owner can fund independent certification, operations and a rehearsed cutover. Until then, keep the adapter stub and the [simulator scope](../spec/onemarket-technical-handoff.md) intact.
