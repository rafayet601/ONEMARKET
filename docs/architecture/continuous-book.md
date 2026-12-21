# Continuous synthetic book worker

Proposed · P01 · SYNTHETIC_REFERENCE

The controller owns admission, risk, dated configuration, durable evidence and recovery. It supplies a validated instrument table and replays the verified command prefix into a fresh worker after restart. Worker responses are provisional until the controller establishes durability. The worker has no network listener, external authority or storage. Only DEV and SIM are accepted.

The controller writes ASCII frames to a private pipe with single spaces and a final newline. Each line is limited to 512 bytes before the newline. A malformed frame or incomplete final line fails closed. The startup frame is `SYNTHETIC_REFERENCE count`, followed by one line per instrument `instrument low high tick lot max_qty`. Require 1 to 1,024 distinct positive identifiers. The response is `READY`.

Each command has the form `instrument id order action price qty`. The worker returns `instrument id status fill_count` followed by one `buy sell price qty` tuple for every fill. All amounts are integer ticks and units. Each lane consumes consecutive command IDs from 1. BUY and SELL require order equal to id. CANCEL and REPLACE address prior orders. The controller may interleave instruments freely. Queue admission and single dispatch happen before reading the next command.

* Business outcomes including PRICE_REJECT, QTY_REJECT and NOT_OPEN consume an ID.
* UNKNOWN, INVALID, GAP, FULL and retry responses consume nothing. At 4,096 open orders, refuse new BUY and SELL requests until capacity is available. Changes and cancellations remain available.
* Replies to a repeated ID are DUPLICATE for exact equality and ID_CONFLICT for changed bodies in the current window. IDs from a retired window return STALE, including a retry of a still-open order. No retry creates an additional trade.

After every 4,096 unique commands, rotate the lane before admitting the next valid command. Preserve live orders, cumulative counters and price-time priority. Subtract 4,096 from all live priorities at each rotation so survivors precede fresh positive priorities. Retire closed orders and the old command window. The high water and new-order ID invariant prevent reuse. Controller-level history remains authoritative for older receipts.

`CHECK` returns `CHECK` and a lowercase SHA-256 of all lanes in instrument order. The hash covers rules, high waters, conservation counters, retained command bodies and live orders with priorities. It excludes closed orders, memory addresses and timing. Comparing it after prefix replay detects mismatched state before new work. EOF after a full frame closes the worker.

`OPEN` returns `OPEN` followed by a SHA-256 over just the remaining orders. Start with the ASCII bytes `onemarket.open.v1`. Visit live orders by instrument ID, then order ID, both ascending. Append five little-endian 64-bit words for each order, in order of instrument, order ID, buy flag (1 for buy, 0 for sell), price and remaining quantity. This lets the controller independently compare its reserved exposure with the book after each wave.

Cumulative submitted quantity is bounded by the signed 64-bit representation. A quantity that would exceed it receives FULL before mutation. Cancellations stay available. This worker retains the existing controller's synthetic profile and has no compiler-generated market rules.

## Independent execution checks

The SIM controller must check what the book should have matched before
posting any reported fills. Sorting the returned fills and reconciling
residual quantities alone can miss an omitted trade or a maker that lost
priority. Use the existing synthetic price-time and resting-price rules.

For each instrument, maintain separate bid and ask heaps from the authorized
commands. The best price wins, then the lowest lane-local exchange order
number. These numbers keep increasing across worker rotations. A partial
fill keeps its original priority. A confirmed cancellation removes the
specific residual. An authorized amendment cancels the old order and gives
its replacement a fresh number. Refusals and duplicate requests have no
effect on either heap.

For each incoming order, derive each crossing maker, resting price and
executable quantity from this independent index. Require the exact ordered
list, including every fill until the quantity runs out or prices stop
crossing. A mismatch aborts the private wave before any acknowledgement or
archive write. Rebuild both heaps from the verified prefix on restart.
Compare their remaining orders with the OMS holds during the existing
reconciliation pass. No heap details enter the protocol or receipt hashes.

Only live makers occupy the index. Looking up the next maker takes constant
time. Adding, canceling or exhausting a maker takes logarithmic work in the
number of live orders on that side. Test both directions with scripted
faulty replies and a clean restart against the same last acknowledged head.

## Client reply deadlines

`sessionctl` gives each client write 30 seconds, including file submission
receipts, read-only replay confirmations and stream replies. The deadline
starts at the write, after any replay or archive sync. Stream reads retain
their own 30-second deadline. A stalled, broken or short write ends the
session before any further wave. Reap the workers and release the archive
lock even if a blocked descriptor cannot be interrupted. At most one such
operation can remain until process exit, holding a private copy of the reply.

A missing reply can follow a durable commit. Keep the last trusted head
and original waves independently. Retry the same suffix from that head and
check the complete receipt before advancing. A verification client can
repeat the same head check. Reply formats and archive hashes stay unchanged.

## Reproduction

Build the `continuous-book` release target and run `ctest --preset release -R '^continuous_session$' --output-on-failure`. The [test](../../tests/chaos/continuous.py) independently calculates a CHECK digest and three OPEN digests. Two matching runs exercise 10,003 unique commands in one lane and four in another, including priority carried across two rotations, replace priority, cancellations and a partially filled maker. Separate cases cover capacity recovery, sequence and identity conflicts, unknown instruments, environment refusal and malformed input.

With both release workers available, run
`ONEMARKET_ENV=SIM GOCACHE="$PWD/build/gocache" go test -race -count=1 ./tools/sessionctl`.
The client tests use shorter deadlines to exercise stalled output, lock
release and exact retries against a temporary archive.
