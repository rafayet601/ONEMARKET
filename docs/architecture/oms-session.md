# P02-E01 and P02-E02 offline session design

Proposed · SYNTHETIC_REFERENCE · SIM only

One session owns a dated synthetic risk configuration, one member, one instrument and multiple separately entitled accounts. A single lock orders submissions, kill changes, exchange notices and execution booking. A client key is scoped to its account for the full session. The first decision is retained, including rejections. A conflict cannot replace it. Only successful submissions enter the routing queue. Losing contact after routing retains all holds until exchange evidence arrives.

Hold the full buy limit notional or the remaining sell quantity. On a fill release the buyer's limit hold, transfer actual cash at the execution price, and transfer shares. Check both legs before committing. An authoritative cancellation or expiry releases the remainder. A kill blocks new exposure without fabricating cancellations. No borrowing, fees, external order flow, intraday rule changes or legal sanctions exist in this profile.

The Go Session is an in-memory model. The batch runner adds persistent command results, a separate C++ risk check and recovery. Authenticated service callbacks remain outside this fixture.

## Verification

Build both executables with `make build`, then run `go test -race -count=1 -v ./go/oms`. TestExchange uses the release binary and skips if it is missing. The test harness converts the two approved orders to an M1 script, verifies journal-only replay, and feeds the resulting execution into the ledger. The buyer reserves 101000 minor units for 100 units at 1010. A fill of 60 at 1000 leaves 41000 cash, of which 40400 remains held. Canceling the remainder restores availability. The duplicate execution posts nothing.

The risk fixture in tests/fixtures/sim/risk.json is a draft for this scenario. The session assumes trusted caller-supplied configuration and notices. For the batch runner the retention boundary is its session directory.

## Durable M2 batch profile

Before dispatch, pin the entire session configuration, account balances, commands and decisions as a write-once intent. An offline session reserves the whole batch before any fills. Each account has a fixed-window attempt budget on the scripted clock. A second C++ check must agree before routing. End the session with one exchange cancel per accepted order. Recover using the identical intent and M1 journal, never a new destination. Publish balances only after independent replay and reconciliation. This is a synthetic fixture path with no service rule activation or network listener.

## M3 recovery checks

The runner checks the stored files against the order of publication before writing. A completed session verifies the journal in replay mode without appending. Incomplete dispatch evidence stops recovery. The batch CLI rejects duplicate fields, nulls and trailing documents. Opening and outbound times must remain inside the scripted business date.

Historical depth has no live freshness authority. The offline batch runner forces DataValid off even when a JSON input claims otherwise. An automated request therefore returns STALE_DATA when other controls permit it. The in-memory model still supports a valid synthetic signal for RI-08 tests. An older automated session with a different pinned decision must be retained for investigation if the receipt comparison fails.

## Bounded local risk worker

The [batch gateway](../../go/oms/gateway.go) starts the [C++ checker](../../cpp/risk_gateway/main.cpp) on the first eligible request. The 30-second timeout covers the worker lifetime and has no effect on the scripted business clock. Each frame contains the same risk fields as the standalone interface. The worker accepts up to 2,048 complete lines of at most 511 bytes each. Responses carry a one-based ordinal, the exact input and the decision under the pinned rule. The pipe is private to one run. No decision is cached between runs.

A malformed or denied response aborts the run. Receipts, outbound orders and dispatch require end of output and a successful worker exit. The immutable intent remains available after failure. The [fault tests](../../go/oms/gateway_test.go) cover malformed streams, stale ordinals, resource and rule substitutions, premature exit, trailing output and failure after valid replies. See the [scale assessment](prototype-scale.md) for the measured change.
