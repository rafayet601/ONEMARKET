# Recoverable synthetic post-trade evidence

P06-E01 through P06-E05, P07-E04 and P07-E05 · 2026-12-15 · Draft · SYNTHETIC_REFERENCE · REVIEW

## Preserve first qualifying cases

Keep the public Review function, the existing effective-dated rules and the ordered evidence contract from [ADR-0009](../../adr/ADR-0009-synthetic-posttrade.md). Replace the repeated candidate scans with a pass over executions in source sequence order and rolling counts of overlapping eligible orders by participant, side and price. Compare event sequence numbers for strict ordering even if timestamps coincide. Apply the inclusive time bound only to fully unfilled canceled orders. Preserve the earliest qualifying entry for the opposite-side execution check and the earliest eligible anchor for overlapping price levels. On the first qualifying anchor only, materialize the oldest surviving representative per distinct level in original entry order. Output must match the old algorithm byte for byte, including reference order. No enforcement or new venue rules.

Freeze an independent test-only version of the prior search. Verify exact cases across labeled, randomized and worst-case histories with duplicate prices, out-of-order cancellations, same-time events, same-owner fills, partial execution and multiple accounts. Compare the same generated inputs with both implementations under Go benchmarks. Measure total review, including collection, validation and evidence materialization. Report allocations and runtime separately. The real verified post-trade sessions and all prior hashes remain acceptance gates.

## Receipt recovery

Add a separate append-only SIM receipt archive for one fully verified, closed portfolio. Bind each revision to the portfolio head, immutable settlement pack, as-of date, previous revision, delivery identity, ordered receipt batch and recomputed ledger digest. Start with a no-receipt baseline and accept later partial, duplicate or delayed fixture responses only within the verified scope. Reuse the paired ledger and reconstruct it from the opening balances. Treat a missing due leg as a reconciled exception, preserve earlier snapshots and release neither leg until the pair agrees. Reject a conflicting repeat or invalid command before publication. Keep the original one-shot CLI and its canonical results unchanged.

Serialize writers using the existing private archive primitive. Require a pinned head on append. Permit exact delivery retries after loss of an acknowledgement without recording a second revision. A fresh reader must reconstruct and validate the chain before exposing a projection. Never use a partial write or a caller-provided balance as proof of settlement. Verify crash/retry paths, racing writers, corruption, closed-session identity, out-of-order receipt arrival and exact parity with the original projection. No broker mutation, money movement, live input, T+1, netting or service launch.

## Desk presentation

In the closing view of the existing NEXA Desk drill, allow inspection of the ledger at five recorded stages. Use the trade date with no receipts, the due date with only the two cash confirmations, a duplicate of one cash confirmation under a new delivery ID, the arrival of the buy's securities leg, and finally the sale's securities leg. Neither leg moves value on its own. Distinguish the trade-date position from settled balances. Show the number of open exceptions and missing leg per execution, as well as the selected revision digest. The duplicate must retain the same economic hash. Compare the final record byte for byte with the existing one-shot report. The static desk opens on the final ledger and permits revisiting earlier records without generating deliveries or changing the practice portfolio.

## Grouped delivery and trust boundary

Accept a bounded list of delivery files for one source verification and one exclusive writer lock. Parse all inputs before opening the writer. Each revision has its own sync barrier and previous digest. Emit only the final revision requested after complete validation. A later invalid delivery leaves the valid prefix durable. Retrying from the original parent must compare that prefix exactly and append only the missing suffix. A historical replay returns the requested revision after validating all later records. It cannot attest that there are no later revisions. A current-state reader must supply the latest digest retained separately. The archive assumes a trusted, stable local parent directory. Resolve its aliases before checking directory separation. Each unchanged confirmation set with the same as-of date may reuse the previous verified economic result within that replay only.

## Timing receipt delivery and recovery

Use a verified two-instrument SIM portfolio with distinct executions. Deliver one leg per execution in bursts, repeat a burst under a fresh delivery identity, then supply the missing legs late. Run the identical files individually and in a single grouped invocation against separate fresh archives. Alternate their order. Require byte-identical revisions, receipts and final settlement across runs and verify every intermediate state against independently computed obligations, exceptions and account movements.

Measure elapsed command time including process startup, source verification, durable writes and output. Report full receipt replay, retry and one-shot settlement separately. All work is available at the start. The fixed backlog compares local tools and gives no live throughput guarantee. The optional reference executable runs both modes on the same inputs. Record hashes, workload, host and timings without absolute artifact paths.
