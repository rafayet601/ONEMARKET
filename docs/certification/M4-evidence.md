# M4 synthetic post-trade review

2026-12-16 · SYNTHETIC_REFERENCE · Engineering and human reviews pending

[Runbook and reproduction commands](../runbooks/posttrade.md) · [Decision](../../adr/ADR-0009-synthetic-posttrade.md) · [Fixtures and golden reports](../../tests/fixtures/posttrade/)

## December 20 restart drills

The [Linux drill](../runbooks/posttrade.md#verify-process-recovery-on-linux)
refused this macOS host as designed. Running the same two trial functions
locally produced the following macOS evidence.

| Observed revision | Settled trades before interruption | Revisions resumed | Original reply bytes |
|---:|---:|---:|---:|
| [256](load/receipts-mac-256.json) | 0 | 768 | 0 |
| [768](load/receipts-mac-768.json) | 255 | 256 | 0 |

Both runs recovered the retained M4 receipt head
`601014bbafdc3187271600148734d3abc1c9cd389d858473b390e4bed11ec3df`.
Historical and final replies, archived bytes and final balances matched.
Linux execution, power-loss recovery and remote storage remain unverified.

The [pilot verifier](../../tools/scripts/check_linux_recovery.py) now
reconstructs the 1,024 receipt heads and reply hashes from the ordered
deliveries. Both retained macOS reports passed the new check. A regression
test pairs the balances at 768 with the head at 512 and recomputes the
reply hash. The verifier rejects that combination even when the reply
is internally consistent. See `build/verification/sprint.gziDiT4j/recheck-receipts.log`.

## Receipt recovery on a closed portfolio

The [receipt exercise](../../tools/scripts/check_receipts.py) verified the same six revisions twice under `make run-receipts`. Local logs `receipt-test.log` and `scale.log` in `build/verification/recovery.mmXZyJ3j/` recorded independent runs `build/receipts/new._oxlb7uz` and `build/receipts/new.xmdfzlre`. Both returned the following SHA-256 values.

| Identity | SHA-256 |
|---|---|
| Closed portfolio from the [continuous fixture](../../tests/fixtures/posttrade/continuous.json) | `999989d623c080e799d3062f7c6585ddfae7dfc4942c9081f238ce77b1675c2d` |
| Sixth numbered receipt, including its parent and ordered delivery | `57b4d3c91d191c93a908f05000072bb48eaba5248d2246e88fd2a4f4634a7f36` |
| Settlement state shared with one-shot `settleportfolio` | `dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998` |

The two-wave SIM archive binds one trade date and the fixture's pinned settlement pack. A buys 20 shares of 123456 from B for 20,000 BDT minor units, due December 15, and 60 shares of 123457 from C for 60,000, due December 16. The independent Python calculation checked every position, obligation, exception, canonical record and acknowledgement against the public CLI. A's trade-date position remains 20,000 and 20/60 shares throughout.

| Revision and delivery | As of December 2026 | Pending | Exceptions | Settled | A settled cash, minor | A settled shares 123456 / 123457 |
|---|---:|---:|---:|---:|---:|---:|
| 1 · Open, no legs | 12 | 2 | 0 | 0 | 100,000 | 0 / 0 |
| 2 · Cash for 123456 | 15 | 1 | 1 | 0 | 100,000 | 0 / 0 |
| 3 · Repeat that leg under a fresh ID | 15 | 1 | 1 | 0 | 100,000 | 0 / 0 |
| 4 · Securities for 123457 | 16 | 0 | 2 | 0 | 100,000 | 0 / 0 |
| 5 · Late securities for 123456 | 16 | 0 | 1 | 1 | 80,000 | 20 / 0 |
| 6 · Cash for 123457 | 16 | 0 | 0 | 2 | 20,000 | 20 / 60 |

Revisions 2 and 3 have distinct record hashes and the same economic hash. B finishes with 20,000 minor units and 40 shares of 123456. C finishes with 60,000 minor units and no shares. The final reconciliation preserves 100,000 minor units and 60 shares of each instrument.

- **Recovery and refusal.** Fresh processes replayed the chain and recovered a lost reply. A fourth delivery with the wrong source head left exactly three durable revisions. A corrected group from the original parent reproduced the individually committed bytes. A different four-delivery ordering reached the same one-shot result. Competing writers produced a single winner. Wrong scope, stale parents, conflicting legs or IDs, changed dates and a rehashed false ledger produced no acknowledgement. The portfolio bytes stayed unchanged.
- **Crash and parity checks.** The local `go-focused.log` records passing canonical JSON, settlement and surveillance packages. [Receipt tests](../../go/settlement_mock/receipts_test.go) cover archive separation, bounds and a process killed after commit while still holding the lock, before acknowledgement. [Projection tests](../../go/settlement_mock/replay_cost_test.go) compare each prefix of all 24 four-leg permutations and prior snapshots with the original canonical path. [Encoder tests](../../go/common/canonjson/struct_test.go) check 160 inputs, escaping, integer limits and ambiguous types.
- **Desk example.** The [NEXA exercise](../../dashboard/scenario.py) uses a separate five-stage inbox. It checks cash-only, duplicate cash, purchase delivery and sale delivery after the empty opening. The [fixture assertions](../../dashboard/test_scenario.py) expect 60 shares bought at 12,840 minor units and 30 sold at 12,835. Two gross obligations leave TRADER with 2,114,650 minor units and 130 shares on December 15. Browsing revisions sends no orders.

## Receipt delivery and replay cost

The [five-pair report](load/receipts.json) matches `build/receipts/bench.b9z6aof2/report.json` and `build/verification/recovery.mmXZyJ3j/receipt-final.json` byte for byte. Its SHA-256 is `25e85fa08f5e8050d98bc7f4f87b60f700b749138fbb4f4fd83d83b0c804f22d`. The [driver](../../tools/scripts/bench_receipts.py) used `--pairs 5 --trades 128 --burst 15 --reference build/verification/recovery.mmXZyJ3j/before`. The report records both executable hashes. Both versions support grouped delivery.

The host ran serial SIM processes with C++ book and risk workers on Darwin 27.0.0, arm64, eight logical CPUs, OS scheduling and uncontrolled power settings. One verified portfolio generated 128 executions on two instruments. The fixed backlog comprised 256 distinct legs, a repeat of the first 15 and 20 revisions including the empty opening. December 16 batches supplied cash on one instrument and securities on the other. December 17 batches supplied the missing legs with their original due dates.

Each pair used fresh inboxes and reversed the previous pair's execution order. Each mode completed all 100 offered revisions across the five trials. The table gives median elapsed milliseconds per 20-revision trial, per fresh full-chain read and per last-delivery retry. Rates divide total completed revisions by total delivery time, rounded down. They exclude replay and retry.

| Controller and submission | Delivery calls across five trials | Delivery ms | Replay ms | Retry ms | Revisions/s |
|---|---:|---:|---:|---:|---:|
| Original, individual | 100 | 1,221.815 | 71.287 | 66.772 | 16 |
| Optimized, individual | 100 | 968.840 | 43.843 | 41.669 | 21 |
| Original, grouped | 5 | 217.353 | 72.918 | 66.516 | 95 |
| Optimized, grouped | 5 | 165.097 | 51.259 | 40.524 | 122 |

Wall time includes startup, source checks, durable writes and output. Grouping shares verification and returns one final reply per group. Individual delivery emits all 20. Both strategies sync every revision. One-shot settlement took **36.811 ms** median over five calls and omitted receipt history. The driver required identical numbered record bytes, final results, replay and retry responses, plus an unchanged portfolio. All modes matched these benchmark identities.

| Identity | SHA-256 |
|---|---|
| Portfolio | `c6b4051215fe407994b146a0a0b127dcde6c8af0ddcd1c251186abe51fb26aec` |
| Receipt head | `8a8086b74e786e7f4fb1dd9350336dfb65e2d92ff47daeb1555989727feb510c` |
| Settlement | `49f6dffed7a8f7f52e66f874c33b668f3217c449a2863c97cf5139b9e152a306` |

The [optimized replay](../architecture/receipt-replay-cost.md) prepares verified trades, projected balances and stable due-date ordering once per invocation. It computes each changed projection from fresh balances and uses preordered fields for typed receipt outputs. Only an unchanged cumulative leg set on the same date can reuse the preceding result. No cache survives a call. Even historical retries verify all later records. Work still grows with the sum of changed projection sizes, and the inbox is bounded at 1,024 revisions. The fixed local backlog gives no distributed recovery or sustained service guarantee.

### Larger correctness trial

One [512-trade trial](load/receipts-512.json) checked 1,024 distinct legs plus 63 repeated confirmations across 20 revisions on two instruments. Run the comparison from the [runbook](../runbooks/posttrade.md#repeat-the-local-measurements) with `--pairs 1 --trades 512 --burst 63` and the preserved reference executable. Both controllers, grouped and individual, matched the independent archive, one-shot settlement, fresh replay and last-delivery retry. The settlement hash was `ea1a7c45d1a5a1c97a6b7c9a0d1a0243d1ffc8e3fd2ac0fbf0e1f93bb9c23267`. This single trial tests a larger portfolio at the same history length. It does not establish performance at the 1,024-revision limit.

### Full history and restart

December 16 · Local SIM · [Runbook](../runbooks/posttrade.md#compare-changing-projections-at-64-and-1024-revisions)

The same 512 trades settled exactly once in both the [64-revision comparison](load/receipts-512-r64.json) and the [1,024-revision comparison](load/receipts-512-r1024.json). Each included one empty opening, 1,024 distinct legs and one duplicate delivered with a new leg. Every delivery after opening changed the projection. The shorter comparison ran individual and grouped delivery with both controllers. The longer one alternated controller order over three grouped pairs. All 6,400 numbered records matched the independently computed bytes for their histories. Both histories reached the same settlement hash as the 20-revision trial. Gross movements were 5,120,000 cash minor units and 5,120 shares. No exceptions remained.

| Median elapsed time at 1,024 revisions | `23d900e` | Revised |
|---|---:|---:|
| Grouped delivery including per-record sync | 11.564 s | 10.908 s |
| Full replay in a fresh process | 1.430 s | 0.734 s |
| Last-delivery retry in a fresh process | 1.342 s | 0.734 s |

Replay and retry were faster in all three pairs. Grouped delivery was slower in the third pair. These are local elapsed times with OS scheduling and possible filesystem cache reuse. The three pairs cannot establish a sustained rate or a recovery deadline.

The [projection benchmark](../../go/settlement_mock/replay_cost_test.go) measures 20 advances, including an unchanged duplicate, without source preparation or durable writes. Using the same harness with the prior sources overlaid and then the revised sources, [five samples each](load/receipt-projection-512.txt) gave median times of 21.158 and 11.881 ms. Allocated bytes per operation fell from 24,568,369 to 5,470,415 and allocations from 48,158 to 831. Repeat the current measurement with `ONEMARKET_ENV=SIM go test -run '^$' -count=5 -bench '^BenchmarkReceiptProjection512$' -benchtime=20x -benchmem ./go/settlement_mock` after building the workers.

The [restart drill](../../tools/scripts/check_receipt_restart.py) killed a fresh grouped writer in each of two separate runs. Neither writer emitted a reply.

| Observed prefix | Settled trades | Incomplete trades | Revisions appended on retry |
|---|---:|---:|---:|
| [512 records](load/receipts-512-restart.json) | 0 | 512 | 512 |
| [768 records](load/receipts-512-partial.json) | 255 | 257 | 256 |

Each restart validated the prefix against the independently computed head, retried the original group from `GENESIS` and retained the pending file. Reopening, retrying the full batch at capacity and retrying the historical prefix reproduced the expected replies without changing the archive. Both finished at receipt head `601014bbafdc3187271600148734d3abc1c9cd389d858473b390e4bed11ec3df`. The [recovery tests](../../go/settlement_mock/receipts_recovery_test.go) also cover an over-capacity append, competing writers and rehashed corruption. The [publication tests](../architecture/archive-recovery.md#recovery-checks) cover process death and filesystem errors on a running host. Power loss and distributed recovery remain untested.

## Amendments in a closed portfolio

The [ledger projection](../../go/settlement_mock/portfolio.go) now consumes each instruction's executions before a later command can replace or cancel the residual. An accepted replacement retires a specific owned order and establishes a new identity on the same instrument. Earlier executions keep their original numbers. The [end-to-end tests](../../go/settlement_mock/portfolio_amend_test.go) cover two instruments, changes on both sides, a fill and replacement within one wave, multiple prices, denial, retries and cancellation. Five obligations settled and reconciled. Closing cash of 32,750, 40,250 and 27,000 minor units conserved the opening 100,000. Aggregate holdings remained 60 on each instrument. Fourteen malformed evidence cases and an altered archive were refused. All external legs remain synthetic.

## Original broker session acceptance

Run `make run-posttrade` to verify all three scenarios. The [driver](../../tools/scripts/run_posttrade.sh) runs the M2 broker, creates M3 histories, compares the journal and ordered market prints with the obligation ledger and checks the saved reports twice. A Python check recomputes the Go state hashes independently. The state includes its input hashes, so different response scenarios have distinct digests even when their exchange journal is identical.

| Fixture | Expected result | State SHA-256 |
|---|---|---|
| Clean | One settled execution, no cases | `44d323284ae0df678e01eb3d385f4f2514ddc44d48c63ab752c572294fccf1aa` |
| Failed securities leg | One gross obligation, one exception, zero transfers | `09bace7ecec259e325f6e9dddd00d05fcfaeccf70f2e6c68b4940a64150ae27b` |
| Labeled activity | Two settled executions, four review cases | `6428e57fd5b49ddf4ec140ce9c9cf96587d30b7b9cebc309268bd0f9ffeef534` |

- **REQ-SET-001.** [Settlement tests](../../go/settlement_mock/ledger_test.go) exercise 100 sizes with duplicate deliveries and mixed outcomes, T+2 and T+3 schedules, absent responses, a corporate-action boundary, conflicting inputs, arithmetic overflow and inactive packs. Every unique fill gets exactly one obligation. The gross instructions stay intact. Signed differences check the unresolved portfolio balance.
- **Broker reconciliation.** [Replay tests](../../go/posttrade/replay_test.go) require byte-identical results and intact intent, order, receipt, dispatch, journal and broker evidence. Missing or altered evidence produces no report. [Publication tests](../../tools/posttrade/main_test.go) verify that a different report cannot replace the first.
- **RI-10.** The [labels](../../tests/fixtures/posttrade/labels.json) are test expectations only. The detector flags wash trading, spoofing, layering and excessive cancellations. Changing ownership or each individual threshold removes just its corresponding signal. Review cases reference source events and the rule hash. [Pattern tests](../../go/surveillance/review_test.go) exercise overlap, timing, side and distinct-price controls over 49 sizes. No sanction path exists.

## Surveillance equivalence and timing

The [review implementation](../../go/surveillance/review.go) uses rolling counts for overlapping orders by participant, side and price. Strict source sequence breaks ties at equal times. The inclusive time window applies to wholly unfilled cancellations. The first qualifying anchor retains the oldest surviving witness at each distinct level in entry order. [Differential tests](../../go/surveillance/differential_test.go) compare exact ordered evidence with the frozen original on 256 seeded histories, malformed inputs, generated workloads and the verified broker fixtures. [Boundary tests](../../go/surveillance/window_test.go) cover duplicate prices and the earliest qualifying entry. The labeled fixture produced AB/WASH, D/SPOOFING, F/LAYERING and G/EXCESS_CANCEL. The clean fixture produced no cases.

The [five-run log](load/surveillance.txt) records Go benchmarks on an Apple M2, Darwin arm64. Each cell shows **original → optimized** medians per review. [The benchmark](../../go/surveillance/review_benchmark_test.go) includes evidence collection, validation, search and case emission. It excludes input construction, golden checks and exchange replay. The two verified rows used real local broker sessions with pinned intent, journal and rule hashes. The generated sizes count orders. Trading crosses pairs with some residual cancellations. NoMatch keeps activity below the thresholds. CancelHeavy first reaches three levels at the last order and emits full cancellation evidence.

| Workload | ns/review | Bytes/review | Allocations/review |
|---|---:|---:|---:|
| Trading 128 | 30,248 → 10,642 | 62,344 → 31,272 | 194 → 38 |
| Trading 512 | 123,039 → 41,144 | 256,072 → 123,688 | 600 → 48 |
| Trading 2,048 | 560,644 → 227,091 | 1,031,704 → 505,512 | 2,176 → 60 |
| NoMatch 128 | 60,111 → 9,529 | 72,744 → 24,680 | 323 → 40 |
| NoMatch 512 | 583,668 → 38,289 | 297,960 → 97,128 | 1,115 → 50 |
| NoMatch 2,048 | 9,427,207 → 198,739 | 1,259,912 → 414,312 | 4,227 → 62 |
| CancelHeavy 128 | 89,379 → 19,111 | 91,992 → 28,544 | 433 → 27 |
| CancelHeavy 512 | 856,156 → 77,967 | 410,072 → 101,760 | 1,600 → 31 |
| CancelHeavy 2,048 | 11,338,454 → 388,487 | 1,602,488 → 425,344 | 6,245 → 37 |
| Verified review | 4,064 → 2,637 | 6,688 → 4,352 | 66 → 41 |
| Verified clean | 654.4 → 502.7 | 912 → 728 | 11 → 10 |

## Broker scale follow-up

`make assess-scale` checked the [nine existing journal, feed and ledger pins](../../tests/fixtures/sim/scale-hashes.json) in three trials per size. The local `scale.log` and `build/scale/assessment.u16l1w_8/report.json` record median end-of-day posttrade command times of **37.225 ms** for 8 requests and 4 settled trades, **48.684 ms** for 64 and 32, and **95.813 ms** for 256 and 128. All reconciled without exceptions. These single-instrument batches use the original broker report path. See the [scale methodology](../architecture/prototype-scale.md).

## Earlier local checks

- `make bootstrap run-sim run-oms run-feed test-history run-posttrade seed-synthetic gen-contracts test-unit test-property lint` passed. The release run covered 10 C++ unit and six property suites, 68 Go unit and 16 property tests, five schemas with six valid and 51 invalid samples, 59 lint and 11 guard tests. See build/m4-final.log locally.
- All 16 ASan/UBSan C++ suites passed with the strengthened M3 trade comparisons. Go race tests passed across the project. See build/m4-asan.log and build/m4-race.log.
- The embedded ClickHouse history test passed. The local Gitleaks 8.30.1 backend passed seven scanner tests including planted secrets and Git history fixtures. The working-tree scan found no leaks in that run.
- A subsequent risk-worker run passed 70 Go unit and 16 property tests, all 16 C++ suites in release and ASan/UBSan, 62 lint and 11 guard tests, Go race detection, contract checks, all four offline journeys and embedded ClickHouse. The sanitized risk worker processed 2,048 frames. Local logs are in `build/scale-tests.log` and `build/scale-asan-final.log`.

## Limits

The original broker session covers one member, instrument and business date. The [recovery exercise](../architecture/posttrade-recovery.md) covers a closed two-instrument portfolio and a separate private local receipt archive. Recovery assumes stable, trusted parent directories and a separately retained head. Hashes alone cannot authenticate a sender or establish freshness. The calendar, owner links and responses are synthetic. There is no real custody, bank interface, authentication service or production rule activation. T+1 and scrip netting stay disabled. Surveillance emits one example per participant and pattern for human review. Detection accuracy on real activity remains unmeasured. U-005 through U-008 remain open.

[STOP-LINE 1](../incidents/STOPLINE-1.md) and [STOP-LINE 2](../incidents/STOPLINE-2.md) remain open. These offline results provide no service startup, scanner clearance, release SBOM, remote CI attestation or human approval.
