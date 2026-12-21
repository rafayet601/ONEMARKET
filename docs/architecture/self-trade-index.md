# Self-trade prevention by price

This is a `SYNTHETIC_REFERENCE` design for P02 order lifecycle and P07 self-trade
prevention (RI-06). It addresses the [account scan in the scale assessment](prototype-scale.md).
The existing rule and its effective date determine whether the check runs.

## Decision and invariant

One OMS session owns one instrument. Within the session, index prices by
account and side. Store the first distinct price and its count directly in
the map. A second distinct price promotes that side to a heap until it empties.
The bid heap exposes the highest limit price and the offer heap the lowest.
A buy crosses its own sell exactly when the lowest
offer is at or below its limit. A sell crosses its own buy exactly when the
highest bid is at or above its limit. An empty opposite side cannot cross.
This is the same existential test as inspecting every open order.

Each distinct price has one entry counting orders with positive remaining
quantity. A map locates the entry by integer ticks. Heap swaps maintain its
position for immediate removal even when a worse price closes first. A single
best-price cache would require rescanning on cancellation of the last order
at the best price. Lazy deletion could retain closed orders until they reach
the root.

| Event | Change under the existing session lock |
| --- | --- |
| Fresh routed order | Add one at its limit price after reservation and gateway approval. |
| Partial fill or disconnect | Keep the order indexed while it can still execute. |
| Final fill, confirmed cancellation, expiry or valid rejection | Remove one at the original limit, even if a trade had price improvement. Remove the level at zero and the side when empty. |
| Retry, conflict, denial, invalid notice or duplicate execution | Leave membership unchanged. |

Receipt lookup precedes risk evaluation. The rate limit still precedes the
self-trade check, which still precedes funding and the external risk gate.
Portfolio lanes continue sharing cash and rate counters while each lane owns
its prices. Replay derives the index from decisions and dispositions. It adds
no fields to snapshots, journal records or hashes.

For L live price levels on a side the crossing test and changes to existing
counts take expected constant time. Inserting or removing a level takes
O(log L) heap work plus map operations. Live entries scale with distinct
prices. The Go map and slice capacity can retain a prior high-water mark until
the side empties.

## Verification and local measurements

The [lifecycle tests](../../go/oms/stp_test.go) compare fresh order decisions
with an independent scan of remaining orders. Seeds 20261212, 20261213 and
20261214 each drive 1,500 steps. Every step checks the counts, heap positions
and collateral against open orders. Focused tests cover promotion with tied
prices, a disconnected partial fill, immutable receipts, shared cash and
rates across two instruments and the disabled rule.

Run from the repository root with local SIM workers already built.

```sh
export GOCACHE="$PWD/build/gocache"
go test -race -count=1 ./go/oms
go test -run '^$' -bench '^BenchmarkSTP$' -benchmem -benchtime=200ms -count=3 -cpu=1 ./go/oms
```

Apple M2, Darwin arm64, Go 1.27.5, 2026-12-15. Each cell shows the median
of three per-run means in nanoseconds per operation. One closed-loop client
offered the next operation immediately after completion. All offered
operations completed. The client used one account and unique sell prices.
A noncrossing buy forces a full traversal of the old active-ID map. The update
columns separately measure removing and reinserting the best level.

| Live orders | Scan check | Index check | Active-ID update | Index update |
| ---: | ---: | ---: | ---: | ---: |
| 1 | 42.95 | 15.92 | 33.46 | 62.60 |
| 16 | 155.90 | 14.60 | 32.65 | 143.90 |
| 256 | 2,007 | 14.23 | 30.22 | 186.00 |
| 2,048 | 16,903 | 13.70 | 30.68 | 253.90 |

Both checks allocated zero bytes. At depth 2,048 the median scan run completed
14,198 of 14,198 checks and the index completed 17,607,355 of 17,607,355.
The index trades slower updates for predictable lookups. Its single-price
update allocated zero bytes. Recreating a heap level allocated 24 bytes.
Shallow books with frequent closes or crosses that terminate the scan early
can benefit less. This isolated comparison excludes contention, reservation,
gateway calls and persistence. It cannot establish the OMS latency percentiles.
