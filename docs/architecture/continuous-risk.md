# Continuous risk and commit boundary

P02 and P07 draft design, SYNTHETIC_REFERENCE, local SIM only.

One private session directory owns one business date, opening portfolio, market digest and ordered input stream. One writer holds the archive lock through recovery and commit. An invocation may submit multiple waves against a pinned previous receipt. The C++ books stay warm across waves. On restart a new worker rebuilds the projection from the immutable prefix. No service, queue or database participates in the reservation path.

Cash and attempt windows belong to the account. Holdings, sell reservations, self-trade checks and exchange order numbers are instrument-specific. The account and client key identify a command across the entire session. The same key and payload return the original decision with no new posting. Changed payloads conflict. Cancellations must target an owned, live order and cannot release funds before confirmation. Historical data never authorizes automated trading.

A wave is speculative until the independent risk worker exits cleanly, executions and collateral reconcile, and the exchange and OMS agree on a digest of every live order. Any error discards the projection. Never reuse a failed worker. An immutable, file-synced and directory-synced canonical record links the opening digest, previous receipt, requests, decisions, fills, balances and book checkpoint. Acknowledgements follow publication. An exact retry after ambiguous delivery must verify the recorded prefix. A stale, divergent or truncated branch fails closed. The caller retains its last acknowledged digest outside this directory.

This is a bounded local failure domain. Reconstruction costs grow with the number of committed requests. A signed external witness, distributed fencing, and incremental checkpoints remain outside this test. The single global writer preserves ordering and prevents double spending at the expense of parallel throughput.

## Rebuilding a long archive

P02-E02 and P02-E05 draft follow-up. The [full desk exercise](../../dashboard/capacity.py) reached 12.67 seconds for a restart of the retained desk from 1,022 receipts under local contention. The desk waits up to 15 seconds for that response. Keep the deadline. Previously, replay started a new risk executable for every eligible historical wave. The [paired measurements](../certification/continuous.md#paired-controller-check) compare the original and updated paths.

Only under the archive lock, group consecutive **already committed** waves for the stateless C++ risk process. Count every input toward the 2,048-frame protocol bound, even if rejected before the process. Rotate before a whole wave would exceed that bound or after 128 waves. The original 30-second worker lifetime, per-request checks, exact reply sequence, booked executions, per-wave reconciliation, state comparison and digest chain remain mandatory. A bad child exit or extra output invalidates the full reconstruction. Before any readiness signal, receipt, archive publication or new work, finish the last group and require clean EOF and successful exit. All new waves keep their own risk process and commit boundary.

## Run and recover

Run `make run-continuous` from the project root. It builds both workers, runs the [scenario](../../tools/scripts/run_continuous.py) through the public CLI, compares a warm run with a restart, and settles both archives with the [gross model](continuous-settlement.md). The existing M6 journey covers signed onboarding, tick capture, historical ClickHouse replay, surveillance and issuer records separately.

The driver prints a fresh directory under `build/continuous/`. To reproduce the commands manually, set `run` to that directory and keep the receipts outside the private archive.

```bash
export ONEMARKET_ENV=SIM
opening=tests/fixtures/sim/portfolio.json
archive="$run/manual"
build/tools/sessionctl "$opening" "$archive" GENESIS "$run/partial.json" > "$run/first.ack"
prior=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["head"])' < "$run/first.ack")
build/tools/sessionctl "$opening" "$archive" "$prior" "$run/close.json" > "$run/final.ack"
head=$(python3 -c 'import json,sys;print(json.load(sys.stdin)["head"])' < "$run/final.ack")
build/tools/sessionctl "$opening" "$archive" "$head" > "$run/verified.ack"
cmp "$run/final.ack" "$run/verified.ack"
build/tools/settleportfolio "$opening" "$archive" "$head" tests/fixtures/posttrade/continuous.json
```

A new session starts at `GENESIS`. Pass multiple wave files to reuse one book process. Each line of stdout acknowledges one independently committed wave. A subsequent error leaves earlier receipts valid. Resend the exact suffix with its previous digest to recover a lost reply. A read-only check takes the last digest and no waves. Always retain the latest receipt independently. An attacker who can replace both files and the caller's last trusted digest is outside this local model.

Use the [opening fixture](../../tests/fixtures/sim/portfolio.json) as the configuration schema. Account arrays are in ascending ID order. Shares, sell reservations and entitlements align with the sorted instrument list. Risk parameters are derived from the local effective-dated risk fixture and verified against the market pack. Each decision identifies its instrument-specific risk rules when a lane handles it. Unrecognized instruments fail closed. The input fixture is trusted operator configuration for the simulator. It confers no authenticated authority. Cash and prices are integer minor units and ticks.

The [worker protocol](continuous-book.md) maintains a sequence per instrument. The risk controller admits BUY, SELL and owner CANCEL instructions. Cancellations use the original instrument and exchange order number, with zero price and quantity. A cancel consumes a command ID, so later orders can have gaps. A [manual amendment](order-amendment.md) adds `replaces` to the new BUY or SELL, identifying the prior order in the same instrument. Use a new client key and leave `target_order` at zero. The SIM controller authorizes the new remainder before confirming cancellation and placing it at new priority. Each request advances the synthetic clock by the fixed step. Valid new order attempts share the configured account window across all instruments. Manual cancels can reduce exposure during a kill. A kill latches across all remaining waves. Closure is explicit and requires zero open orders.

## Operational bounds

- Up to 1,024 instruments, 4,096 accounts and 32,768 account-instrument pairs per opening. Each book accepts up to 4,096 live orders.
- Each wave admits at most 512 instructions. One date permits up to 1,024 waves and 65,536 total instructions. The controller reserves capacity to cancel existing live orders and close. A wave beyond capacity fails as a unit. Submit smaller waves or confirmed cancels against the last known head.
- Input files for individual waves are limited to 1 MiB. Canonical archive records are limited to 4 MiB. Files live under a 0700 archive in a trusted parent directory. Diagnostic commands, order keys and private positions stay local.
- Each eligible new wave pays for risk worker startup, a book checkpoint, reconciliation and storage barriers. The archive retains the complete session. The [best-price index](self-trade-index.md) checks each account and instrument independently. The [streaming mode](portfolio-stream.md) can overlap worker launch with storage. Full reconciliation and replay still scan historical orders. Standalone book benchmarks exclude these costs.
