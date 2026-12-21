# Simulator latency and session turnover

2026-12-14 | SYNTHETIC_REFERENCE | P01 engineering review pending

## Design

The four-instrument open-loop driver retires independent books after each 4,000-command session. Independent node allocations for the receipt index, order index and priority queues put thousands of allocations and frees on the same thread that serves bursts. Keep each index ordered and retain all session receipts and closed IDs. Allow the caller to supply a bounded C++ memory resource for the lifetime of one sealed session. Default callers and continuous writers keep their normal reclaiming allocator.

Use a reusable 2 MiB backing buffer for the four-book load driver and a fresh monotonic resource with no fallback per session. Construct the buffer after the timer starts. Allocate all book tree nodes from this buffer, then destroy every book before reclaiming its bytes. A capacity overrun invalidates the measurement. Matching results own their fill lists as before. The allocation choice has no effect on admission, risk, price-time priority, event bytes or durable evidence.

Cache the highest command and order IDs. An ID strictly above the high watermark takes an end insertion hint. Older IDs still perform ordered lookup to distinguish retries, conflicts and gaps. Restore both hints from canonical state. Neither value enters the journal or a snapshot.

Keep the existing arrival schedule, histograms, instrumentation, per-command checks, end-of-session scans and scheduled idle intervals. Continue accounting for time spent between consecutive sessions. Compare the baseline and candidate on the same host and profiles. Include both scheduled-arrival latency and time from admission start to completion. Operating system preemption can dominate extreme observations.

## Continuous mode

A separate stream driver can rotate one instrument after exactly 4,096 distinct input IDs and a drained FIFO. Rollover requires default reclaiming storage and at most 4,096 live orders. The caller retains the durable history and enforces the cross-epoch command and order namespace. The router carries all live orders and cumulative accounting totals. It subtracts 4,096 from each live priority so the newest carried order precedes the first new command, even after many rotations. The command receipt map is fresh. Priority exhaustion stops rollover before state replacement. A quantity that would overflow cumulative submitted units is refused before any replacement releases priority. Cancellation remains available. Other instruments retain their pending commands and place in the ready ring.

The bounded load probe remains an independent-session benchmark. The continuous session code uses the same matching logic with a different lifetime and allocation policy. An allocator failure invalidates the operation and requires replay from authoritative evidence. No partial in-memory state may be served following one.

## Direct access to resting orders

The matching loop already has the best price and time at the front of the
opposite queue. Looking that maker up again by ID walks a second tree that
also contains every closed order in the epoch. In the ordinary 4,000-command
matching profile, 2,000 incoming orders cross one maker each. Even when a
single order rests on a side, that second lookup grows with order history.

Keep each queue key unchanged and store a non-owning reference to the
corresponding order in the book's canonical map. Map insertions preserve
node addresses. Remove the queue entry on cancel or full execution, and
remove the old priority before changing a replacement. Closed orders stay
in the map. An order with remaining quantity keeps its place on a partial
fill. No reference enters a receipt, snapshot, journal or wire message.

Restoring or copying a book builds fresh queue entries from its own nodes.
Moving a whole book transfers the nodes and queues together. Assignment
retains the destination memory resource. Transfer nodes directly only when
the resources match. Otherwise construct a replacement with the destination
allocator and reindex its live orders before committing the change. No
queue may refer to an order owned by a different book or a retired arena.

Exercise both sides, partial fills, replacements, multi-price sweeps,
independent copies, moves, unequal allocators, restoration and rollover.
Run the existing independent property model and failure recovery tests.
Compare paired releases with the same traffic, result checks and reporting
below. Report scheduled response separately from time after wave start.

### Secondary single-book check

The four-lane profiles alternate one maker and one taker at a time on
each instrument. To exercise a longer queue independently, use the existing
`book-probe` workload of 100 resting offers followed by 100 matching
buys, repeated 20 times per process. Preserve its checks of each fill and
the final state. Run the same cancel and price-rejection controls.

Compare two local binaries in alternating pairs, checking both hashes,
every scheduled arrival and every monotonic timestamp. Retain every
session, including startup, drain and extreme observations. Separate the
second half of each block for service-time comparisons. Report scheduled
response, wait and service independently. Preemption within a call still
counts against service. This diagnostic excludes the router, journal, IPC,
risk and settlement. Keep the full four-lane results even if they disagree.

## Reproduce a comparison

For the single-book check, run the first command immediately after the
baseline release build. Rebuild the candidate before the second command.

```bash
ONEMARKET_ENV=SIM python3 tools/scripts/compare_book.py --save-baseline build/earlier-book
ONEMARKET_ENV=SIM python3 tools/scripts/compare_book.py build/earlier-book --rounds 24
```

Keep the executable and its adjacent `.build.json` together. Each record
under `builds` binds the executable hash to the local compiler version
and recorded compiler commands for the book and driver. The `host` fields
describe the current checkout. Compare both build records before attributing
a timing change to the implementation. A mismatched baseline digest stops
the run. A legacy copy without metadata reports `status: unavailable` and
cannot establish compiler parity. These records rely on a trusted checkout
and a current build.

Save the earlier release build of `build/release/cpp/bench/sim-load` to `build/probe-pre-tail` before changing the code. The binaries must use the same compiler and workload protocol. Build the candidate, stop other build jobs and run from the project root.

```bash
export ONEMARKET_ENV=SIM
python3 tools/scripts/compare_tail.py build/probe-pre-tail --seconds 4 --rounds 4
python3 tools/scripts/bench_continuous.py --waves 64 --size 256
```

The first command alternates order in pairs, hashes both executables and checks the scheduled traffic and each outcome. Medians of per-trial percentiles describe run-to-run behavior. The raw trials preserve every maximum. Wave-start delays include prior work and scheduling jitter. No delays are removed from scheduled response times.

The second command offers the whole backlog to one CLI invocation, times arrivals of durable wave acknowledgements and performs a separate full restart. Every two-instrument cycle transfers ten shares each way. The harness checks all prices, quantities and exchange IDs, one receipt per wave, complete release of collateral and a byte-identical recovered head. The synthetic attempt clock is independent of the elapsed time. This measures batch throughput and time between receipts. It cannot establish an open-loop per-order latency objective. Temporary archives are discarded after verification.
