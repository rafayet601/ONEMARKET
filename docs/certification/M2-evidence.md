# M2 offline broker and risk review

SYNTHETIC_REFERENCE · Engineering review pending · SIM ceiling

## December 20 paired recheck

The [12-pair follow-up](load/oms-risk-pairs-dec20-recheck.json) repeated
the same gateway comparison with the original `cf19863` gateway selected
by a Go overlay. Both binaries used the same Go build options and current
session code. Each trial ran all six fixed schedules of 2,000 requests.
All 24 raw log hashes matched under `build/bench/risk-pairs.8g0nyi4d/`.
The separate OMS race run passed in `build/verification/oms.0254YtnZ/`.

| Scheduled p99 at 20,000 orders/s | Baseline median | Candidate median | Candidate p99 over 250 µs | Individual candidate responses over 250 µs |
|---|---:|---:|---:|---:|
| Warm | 70.979 µs | 63.979 µs | 0 of 12 | 5 of 24,000 |
| Cold | 6.664 ms | 6.880 ms | 12 of 12 | 3,293 of 24,000 |

The warm candidate improved in eight pairs. The cold median and the risk
outage median worsened. For retries, the first routed request took 6.63
to 8.20 ms of service. The 1,999 duplicate responses in each trial had
p99 service of at most 125 ns. Their scheduled response includes time
queued behind the first call. The distinction is now recorded by
[the comparison tool](../architecture/risk-comparison.md).

The target stays open. A follow-up should measure worker initialization
separately on a stable host while retaining the cold schedule, refusal
paths and all queued requests. The local results cover decisions only.

## December 20 session cost

The [account benchmark](../../go/oms/session_cost_test.go) opens a session,
enables every account, admits one synthetic order per account and takes a
snapshot. Each iteration checks the routing count, order numbers, rule
identity and held cash. Six alternating 250 ms trials per version used
Go 1.27.5 on an Apple M2, Darwin arm64. The baseline used the original
`session.go` from `cf19863` with the same current benchmark. The candidate
sizes the two account maps at opening and clones standalone balances.
Shared cash is still merged when reading a snapshot.

| Accounts | Median before | Median after | Median allocations before and after |
|---:|---:|---:|---:|
| 2 | 6.761 µs | 6.794 µs | 95 to 95 |
| 2,048 | 1.605 ms | 1.282 ms | 301 to 237 |

At 2,048 accounts, all six pairs improved and median allocated bytes
fell 12.8%. Preallocating entitlements can use more memory if few accounts
are enabled. These closed-loop timings exclude the external risk worker,
execution and durable storage. Scheduled p99 remains a separate measure.
The race suite passed for all 19 packages with tests. See `before.log`,
`after.log` and `race.log` in `build/verification/sprint.gziDiT4j/`.

```sh
ONEMARKET_ENV=SIM go test -run '^$' -bench '^BenchmarkSessionAccounts$' -benchmem -benchtime=250ms -count=6 ./go/oms
```

## December 20 OMS and risk latency

The [private gateway](../architecture/risk-call-cost.md) now reuses a
512-byte buffer. The isolated formatter benchmark recorded 11 allocations
per check before and zero after. [Protocol tests](../../go/oms/gateway_cost_test.go)
compare 2,048 ordinals with the original wire format. They reject a short
write, a denial, truncated and oversized replies, and a one-bit mutation
at each byte position of a valid reply. The OMS race suite passed. The scale check
reproduced the journal, feed and ledger hashes at 8, 64 and 256 requests
in `build/scale/assessment.kcdzmyng/report.json`.

The [paired trial](load/oms-risk-pairs-dec20.json) compared the working
tree with the same tree using the gateway from `cf19863` via a Go overlay.
Both test binaries used Go 1.27.5 on the same Darwin arm64 machine. The
[runner](../architecture/risk-comparison.md) checked 144,000 scheduled
decisions over six alternating pairs. All 12 logs in
`build/bench/risk-pairs.2a4qncsk/` matched their hashes. The table gives
medians of per-run p99 values in microseconds, rounded to two decimals.
Scheduled response includes queueing from the due time.

| Scenario | Prior service | New service | Prior scheduled | New scheduled | Pairs with lower scheduled p99 |
|---|---:|---:|---:|---:|---:|
| Cold worker | 61.92 | 67.25 | 8,542.54 | 7,207.38 | 5/6 |
| Warm worker | 71.69 | 49.65 | 357.13 | 159.42 | 5/6 |
| Opening groups of 50 | 62.37 | 42.90 | 8,704.29 | 8,127.10 | 3/6 |
| Duplicate retries | 0.17 | 0.10 | 7,749.90 | 7,873.83 | 3/6 |
| Insufficient cash | 2.42 | 0.48 | 15.85 | 43.21 | 3/6 |
| Risk unavailable | 1.17 | 0.67 | 107.83 | 35.06 | 5/6 |

The 250 µs scheduled p99 goal remains open. Two of six warm candidate
runs exceeded it, including one at 36.49 ms. Cold service p99 and the
scheduled medians for cash rejection and retries rose. The first cold
baseline recorded 280.05 ms scheduled p99. The worker lifetime is
unchanged. Scheduling noise and startup affect these short runs. They
exclude durable publication, execution and settlement.

## December 20 broker and order history

The broker replay reproduced the journal hash in the example below. The
two-instrument session reconciled both fills and shared holds after restart.
The [inspector](../runbooks/dashboard.md#inspect-a-confirmed-order) follows
versions for the same instrument only. It withholds details on broken
links, duplicate fills, competing branches or a receipt beyond the
confirmed session.

The [practice benchmark](../../dashboard/benchmark.py) checks all seven
snapshots byte for byte across file, streaming and retained execution.
The v1 field `snapshots_sha256` covers the original fields and matches both
archived reports. The additive `snapshots_with_history_sha256` covers
everything, including `order_events`. The eight events across this schedule
produce the full digest `4a34cf687745e753a6ced1edc77d90b1ab52d3e11b08aa48cb4eaa87e8846956`.
A mismatch in history alone fails the paired comparison.

## December 15 order changes

The [SIM amendment design](../architecture/order-amendment.md) preserves the original fills and checks a new limit against a temporary balance with only the old residual hold credited. The C++ risk gateway authorizes the proposed exposure before cancellation. Both private book commands and all execution effects belong to a single committed wave. An unchanged legacy instruction omits the new `replaces` field. Existing pins and rule packs are unchanged.

The [new controller tests](../../go/oms/continuous_amend_test.go) cover repricing, sell reservations, price-time priority, self-trades, cross-symbol resources, unavailable risk, denial, idempotency, restart and a failed second command after cancel. The failure produced no published intermediate state. [Desktop evidence](M6-evidence.md) and [settlement evidence](M4-evidence.md) cover the other projections. The [scale diagnostic](../architecture/prototype-scale.md) in `build/scale/assessment.il7rbnhf/report.json` matched all nine journal, feed and ledger hashes from `assessment.a9dm2bsp` for 8, 64 and 256 requests.

## Original batch review

Run `make run-oms` from the project root. This builds the binaries, creates a new directory under `build/oms/`, runs the [batch](../../tests/fixtures/sim/batch.json), then repeats it against the saved files and compares the reports byte for byte. No database, broker connection or Docker process is required.

For a separate session, copy the fixture, choose an empty directory, and run the following. Repeat the last command to recover that session.

```bash
export ONEMARKET_ENV=SIM
dir=$(mktemp -d build/oms/manual.XXXXXX)
build/tools/omsrun tests/fixtures/sim/batch.json "$dir"
```

## Example results

Four submissions produce two routed orders. The retry returns the original order number. The final request exceeds available cash. The seller receives 60000 minor units and the buyer retains 41000 minor units plus 60 shares. The remaining 40 buy units are canceled. All holds return to zero.

The exchange journal chain ends at `80028f14f04030a33d43c3e8b1275770c68e636af099d814f0f0aed4c0e42e22`. The session stores intent, command receipts, outbound script, dispatch marker, exchange journal and final report. A disconnect can leave an additional unknown-state report. Keep the directory intact. Missing journal evidence after dispatch requires investigation. Never retry an ambiguous order in a new directory.

## Acceptance evidence

| Check | Evidence |
|---|---|
| Account and command identity, conflicts and 100 concurrent retries | TestPropertyRetry |
| RI-01 through RI-10 in the synthetic profile | TestPropertyInvariants varies quantities over 50 sessions. TestPropertyRisk exercises 50 rate budgets, account disabling, kill and expiry. |
| Independent pre-route resource and entitlement checks | TestGatewayRejects, TestNoBypass and TestBatchRecovery |
| Duplicate booking and invalid fills | TestBooking and TestExchange |
| Process death immediately after durable trade publication | TestRouteDisconnect kills the test exchange after record 6, verifies holds, then recovers through the normal executable. |
| Rule pinning and refusal after journal loss | TestBatchRecovery |

[Session tests](../../go/oms/session_test.go) and [batch tests](../../go/oms/batch_test.go) run after `make build`. See the [session design](../architecture/oms-session.md).

## Boundaries

One trusted offline batch represents one member, session, instrument and business date. No network API, live callbacks, independent service authentication, borrowing, fees, pilot UAT or service rule activation is included. The C++ gateway checks the local OMS inputs, not a signed external account feed. The OMS reconstructs state from synced batch files and M1 journal evidence. It does not provide an incremental multi-session OMS service journal. Standalone in-memory Session calls are the test model. No production approval is implied. [STOP-LINE 1](../incidents/STOPLINE-1.md) still blocks Compose and release.

## M3 follow-up

TestMissingEvidence verifies refusal after removing each required file or the journal and verifies that a script crossing midnight cannot dispatch. TestStrictBatch covers duplicate control and identity keys, malformed documents, nulls and trailing input. TestHistoricalBatchCannotAutomate verifies that a caller-provided validity flag cannot authorize an automated batch order. The [warehouse test](../../tests/integration/history.py) independently reconstructs the completed M2 journal and checks for one fill and zero residual depth.
