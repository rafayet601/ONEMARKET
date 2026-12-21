# Simulator performance and recovery review

2026-12-14 | SYNTHETIC_REFERENCE | Local measurements, engineering and human reviews pending

**Decision.** Keep bounded group commit for the precomputed broker path. Keep the original one-group default for standalone exchange commands. No new infrastructure is needed for this test suite. Latency during bursts remains a constraint. Production routing, distributed consensus and DSE capacity have not been demonstrated.

[Run the tests](../runbooks/load-and-recovery.md) · [Architecture](../architecture/load-and-recovery.md) · [Initial assessment](../architecture/prototype-scale.md)

## What changed for a broker

Three fresh runs per size, with full syncs and independent replay, on the same Apple M2 laptop with 8 GiB RAM and Clang 23.1.7. The elapsed times are medians in milliseconds for a complete offline batch. They include process startup, all eligibility checks, reservations, exchange dispatch, closing cancels, journal persistence, replay, booking and reconciliation. A synthetic pair produces one fill.

| Broker requests | Fills | [Prior build](scale-after.json) | [Bound of 16](load/broker-16.json) | [Bound of 64](load/broker-64.json) |
|---:|---:|---:|---:|---:|
| 8 | 4 | 205 | 91 | 101 |
| 64 | 32 | 869 | 157 | 122 |
| 256 | 128 | 3,354 | 362 | 244 |

The largest batch took 92.7% less time than the previous build. All nine [baseline hashes](../../tests/fixtures/sim/scale-hashes.json) for journal, feed and settlement matched on every run. The shortest case does not establish an advantage for 64. The full batch is available at once, so the higher bound adds no timer or deliberate wait for new orders. It permits more unmarked commands in a crash. They must be recovered from the pinned script before results can be used.

The [controlled persistence test](load/profiles.json) used a different workload of 256 already available commands with 128 fills across five segments. At bounds of 1, 4, 16 and 64, the writer published 257, 67, 21 and 7 durable marks respectively, including GENESIS. Median persistence times were 1,445, 372, 137 and 64 ms. Changing policy preserved every final file, snapshot, state hash and replay byte. These timings isolate the durability tradeoff. The broker table also includes ordinary machine variability and an order lookup optimization.

## Sustained load and burst isolation

The [instrumented run](load/profiles.json) used ten scheduled seconds per profile at a target of 200,000 offers/s. Eight profiles covered **16 million offers**. The books dispatched 15,240,000 commands. All 760,000 pre-admission refusals were expected on the saturated instrument. No unrelated instrument had a refusal. Every dispatched outcome, fill and quantity balance was checked. A reported completion includes business rejections such as a cancel of an already closed order.

| Profile | Offered/s | Dispatched/s | p50 µs | p99 µs | p99.9 µs |
|---|---:|---:|---:|---:|---:|
| Uniform steady | 200,000 | 200,000 | 0.17 | 114.69 | 33,554.43 |
| Approximate Poisson | 200,265 | 200,265 | 0.18 | 10.05 | 122.37 |
| Broad bursts | 200,000 | 200,000 | 17.28 | 41.22 | 61.70 |
| Hot bursts | 200,000 | 200,000 | 17.92 | 76.29 | 44,826.62 |
| Hot bursts with 64 slots | 200,000 | 124,000 | 12.48 | 33.28 | 53.25 |
| 50% cancel attempts | 200,000 | 200,000 | 0.13 | 5.89 | 90.62 |
| 90% cancel attempts | 200,000 | 200,000 | 0.08 | 7,110.66 | 42,467.33 |
| 99% cancel attempts | 200,000 | 200,000 | 0.08 | 7.68 | 204.80 |

Each wave of 200 requests placed 140 on one instrument in the hot case. A queue of 64 on that instrument required 76 immediate refusals. Increasing the bound to 256 admitted all 140. The smaller queue shifts cost to callers through refusals. The lower measured latency on its admitted work alone cannot justify deploying that configuration.

The response clock runs from intended arrival through completion. During steady traffic, p99 time from wave start through completion was 0.29 µs, while p99 delay starting the wave was 114.69 µs. The [initial short run overlapping other build work](load/under-build.json) and [first ten-second run](load/first-run.json) also showed large variation. Those earlier runs preceded the separate lag counters. No CPU pinning, isolated host, controlled power state or causal attribution to the OS is assumed. The 10/50/150 µs objectives at p50/p99/p99.9 remain open.

The router runs on one thread with fixed arrival schedules across drained 4,000-command sessions. The synthetic load uses four symbols and excludes journal I/O, risk, network and data fan-out. Repeated sessions test turnover without bypassing the deduplication cap. Whole-day sessions with live resting orders, realistic DSE depth distributions, sustained durable ingress and the separate 250 µs internal OMS and normalization objectives need additional evidence.

### One-minute follow-up

The [60-second hot-symbol test](load/hot-60s.json) offered 200 commands each millisecond across 3,000 consecutive bounded sessions. It dispatched all 12 million commands with six million fills and zero queue refusals. Scheduled response p50 was 18.05 µs, p99 was 47.87 µs and p99.9 was 43.78 ms. The busiest book received 8.4 million commands and had a p99 of 50.94 µs. An aggregate p99 below 50 µs obscured that miss. The 60,000 wave starts had 42.73 ms of delay at p99.9. Measured from actual wave start through dispatch, command p99.9 was 93.18 µs. Investigate the long scheduling gaps and session turnover before drawing conclusions about hardware or increasing the advertised load.

## Recovery evidence

The [four-symbol run](load/recovery.json) checked 24 offers, two full-queue refusals, an unknown instrument, an invalid cancel, 20 journaled commands and six fills. The 20 input and 26 output event IDs were unique. Duplicate and conflicting command IDs were checked per symbol. Four independent replay streams matched the [expected data](../../tests/fixtures/sim/multi-expected.json) after taking the primary copy offline. Standby promotion advanced the publication term from 1 to 2. A stale writer could not update the bundle.

- [Journal campaign](../../tests/chaos/simulator.py) tested 23 process kills, partial groups, corruption, blocked storage and failures at persistence barriers. Reopening syncs the directory before trusting a mark after an interrupted rename.
- [Replica tests](../../tools/recovery/test_replica.py) exercise lag, stale terms, corrupted replicas, interrupted publication, disk-full injection and competing writers. [Identity tests](../../tools/recovery/test_multi.py) reject repeated IDs and altered trade evidence.
- Local fencing protects publication of **completed** sessions on one trusted filesystem. It cannot fence an independent live matching process on another host. The shared witness is a single point of failure. The physical topology, recovery point and service commitments remain blocked under U-002 and U-004. This local drill leaves REQ-DR-001 open.

## Local verification

All 18 C++ suites passed in release and ASan/UBSan builds. All 85 Go unit and 18 Go property tests passed, along with Go race detection, nine recovery tests, 66 lint and 11 guard checks, contract checks, embedded ClickHouse history, the M1 through M5 fixture journeys and the short CI benchmark command. The final 64-group broker setting also passed a full Go rerun, targeted race tests, broker and post-trade replay, embedded history and the nine golden hashes. Logs are local in `build/load-tests.log`, `build/load-asan.log` and `build/load-broker-final.log`. No remote CI or release verification is claimed.

## Next investment decision

Run the quick correctness checks on every change and the longer stress profiles before performance-sensitive releases. Start by profiling session turnover, wave start delays and time in the broker's self-trade scan. Reuse a quiet machine for repeated measurements before paying for specialized hardware. Obtain authorized traffic histograms, burst widths, participant fan-out and recovery requirements before sizing any pilot. The [open image incident](../incidents/STOPLINE-1.md) remains a separate release blocker.
