# Reproduce the synthetic journey

Use the repository root and `ONEMARKET_ENV=SIM`. The complete journey needs the [pinned embedded ClickHouse wheel](market-data.md#embedded-clickhouse). The runner uses the installed wheel under `build/md-python`. It opens no listener and needs no Compose services. Never supply real credentials, identity records or market data.

```bash
export ONEMARKET_ENV=SIM
make run-mvp
```

The [profile](../../config/synthetic/mvp.json) selects the reference seed, synthetic account and clock. A successful run prints an admin summary, a client position and two SHA-256 values. Each run writes a new private directory under `build/mvp/`. Look for `verified.json`. Directories without this file are incomplete. Preserve them when investigating failures.

| Command | What it checks |
|---|---|
| `make run-mvp` | Two fresh full journeys, comparison with each other and the committed reference |
| `make test-dashboard` | [Trading workspace](dashboard.md), reference ledger, practice orders and packaged UI logic |
| `make run-continuous` | [Verify shared cash, position limits, replay, tamper refusal and two-instrument gross settlement](../architecture/continuous-risk.md) |
| `ONEMARKET_ENV=SIM python3 tools/cert-harness/journey.py --seed 42` | After building, run an alternate unsigned 64-bit seed twice. Only the committed seed is compared to the committed hashes. |
| `make test-crash` | Six real process deaths at specific journal boundaries and downstream recovery |
| `make test-recovery` | Local standby, failback, stale and competing writers, lost replies and gross settlement |
| `make test-cert` | SIM admission, roles, checkpoint rollback, tamper and matrix tests |
| `make traceability` | Static completeness and source links for all twelve requirements and ten risk invariants |
| `make certify` | Execute the offline fixture suites and write a new matrix with observed results and log digests |
| `make bench-stream` | [Scheduled two-instrument portfolio orders through risk, matching, publication and replay](../architecture/portfolio-stream.md) |
| `make bench-local` | Eight open-loop book profiles, four journal policies, six risk profiles and two market data profiles |

## Follow a run

1. The harness admits only its closed synthetic profile. It processes the signed application and checks the independent M5 checkpoint. It reads the case again at order entry on December 15, after approval on December 14 and before consent expires. An unapproved or stale case stops the run before dispatch.
2. The two issuer filings pass standalone validation, publication and English and Bengali reads. The expected revision hashes and source links pin the original and amendment. Independent digests detect a valid but truncated local history. The investor and disclosure workflows have separate authority.
3. The synthetic broker submits the labeled orders with a duplicate and an unfunded buy. The real risk worker checks new eligible orders. The exchange creates an ordered journal. Reopening the session must return the same report. The read-only client view shows cash in BDT minor units and holdings for A. The admin view shows counts. Both views run under one trusted local operator.
4. The history adapter captures the broker journal, verifies ordered trade prints, writes an embedded ClickHouse table and compares file, database and checkpoint replay. A separate December 15 grant limits `sim-mvp-audit` to this instrument, market rule and date. No historical view can enable automated execution.
5. The gross settlement profile advances two synthetic business days to December 17. Independent fixture responses use the expected trade IDs and amounts. Every execution must have one reconciled disposition. The surveillance policy checks labels, ordered evidence, journal and rule pins and the review-only outcome. Any unexpected trade or settlement discrepancy requires the project stop-line procedure.
6. Compare `first/state.json` and `repeat/state.json`. The state contains hashes of the broker, journal files, feed, ledger, review cases, access status and issuer history. Alternate seeds change event identities while the fixed economic scenario stays constant. Wall times, build paths and ClickHouse storage internals do not enter the digest.

## Recover and investigate

The [crash campaign](../../tools/cert-harness/campaign.py) copies only immutable pre-dispatch inputs from the reference session. The instrumented exchange stops before sync, after sync and after publishing a durable mark. It must die by SIGKILL with no success output. The normal broker resumes the journal. No reference result or journal is copied into the failed run. The harness compares the durable record offset, final files, obligations, database replay and state hashes. A missing committed mark in a completed session must fail closed. Crash injection exists only in the test executable.

Before writing its report, certification checks the six crash observations
against the fresh campaign witness. It reads back each recovered state,
checks its hash against the seeded journey and verifies the contents of
the journal directory against the pinned file hashes. All six must restore
51 records, including trials that had only one durable record before restart.

Certification also runs the [inventory check](local-dev.md#check-the-baseline-inventory), [continuous portfolio replay](../certification/continuous.md), and [receipt recovery](posttrade.md). The `receipts.log` suite checks a closed portfolio with two settlement dates, a lost acknowledgement, overlapping retries, writer contention and tampered evidence. Run `make run-receipts` to repeat this suite independently. The [timing comparison](../certification/load/receipts.json) is informational.

Image screening and service checks during certification use offline fixtures. The [matrix](../../manifests/traceability.csv) declares the source, named check, evidence and review status. `make certify` writes one log per suite and `report.json` under `build/certification/sim.*/` only after all suites succeed. The harness checks for changed inputs and modified logs, binds the journey hash to both fresh session states and the reference, and rejects stale evidence. A missing check, skipped suite, nonzero exit or unmatched test reference prevents a successful report. VERIFIED_SIM describes local test execution. LOCAL_ONLY covers a partial simulator check. HELD identifies the release requirement blocked by the open incidents. No result grants an authorization.

## Measure performance

Use the [load and recovery guide](load-and-recovery.md) for profile selection and CPU costs. An unfiltered run adds the M6 pipeline probes. `BENCH_SECONDS` and `BENCH_RATE` control the book workload. The independent pipeline schedules are fixed so comparisons across hosts remain meaningful. Keep both `report.json` and `samples.json` in the resulting private directory under `build/bench/`. Each pipeline row contains the scheduled, start and finish times in nanoseconds. The report pins the raw samples by digest.

The cold broker run includes starting a private gateway. The warm run records one separate successful setup order, then times the same 2,000 arrivals. A retry storm resends one request key and must create one order. The outage profile disables risk availability and requires zero routes. Market data measures per-tick normalization including final book verification, then recovery of the last seven ticks from a pinned checkpoint. Interpret the observed response distributions and explicit refusals together. A missed latency objective remains visible even if every correctness check passes.

[Verification record](../certification/M6-evidence.md) · [Blocked service stack](../incidents/STOPLINE-1.md)
