# Continuous portfolio verification

2026-12-15 · SYNTHETIC_REFERENCE · Local SIM only

## Fill priority and stalled receipts

December 16 · [Controller design](../architecture/continuous-book.md#independent-execution-checks)

The [execution checks](../../go/oms/continuous_execution_test.go) supplied
plausible but incomplete replies from a test worker. On buys and sells, they
skipped the best price, skipped an earlier peer, omitted a whole sweep or
omitted the partially filled final maker. Each of the eight cases stopped
before a receipt or acknowledgement. A fresh worker recovered from the same
trusted head and produced the complete fills.

The real local worker accepted 4,096 offers, refused an additional crossing
order at the capacity boundary, then processed cancellations and another
offer across rotation. A sweep matched 4,095 makers across five prices. An
independent stable price sort checked every execution and the index emptied.

The [reply tests](../../tools/sessionctl/replies_test.go) stalled file,
replay and stream clients. The archive lock was available before the test
released the stalled writer. Retrying the original input returned the
original receipt bytes. A process with a closed output pipe exited with
an error after one commit. A short write stopped the batch too. These
tests use shortened timeouts. The CLI allows 30 seconds per reply.

`ONEMARKET_ENV=SIM go test -race -shuffle=on -count=1 ./go/oms ./tools/sessionctl`
passed against local release workers. These tests do not establish external
delivery semantics or durable replication.

## Working order capacity and recovery

The [full desk exercise](../../dashboard/capacity.py) filled 512 trader slots across five fictional instruments. Each run refused a 513th order, preserved a bid after a failed buying power check, amended 508 existing orders and refused another change at receipt 1,022. The desk then restarted, checked a late reply and halted. The halt canceled 512 residuals in one receipt. A second restart confirmed the account remained locked with no residual holds. This used deliberately low passive prices so the opening balance could cover all orders. No fills occurred in this particular exercise. [The settlement tests](M4-evidence.md#amendments-in-a-closed-portfolio) cover changes around actual simulated fills.

The [original controller](load/amend-single.json) and [updated controller](load/amend-grouped.json) each produced the same 1,023 receipt hashes in two runs. All four archives passed the [independent audit](../../dashboard/capacity_audit.py). An additional check on private copies refused a changed reserve, substituted target, altered lane, forged release, changed pointer and modified receipt-list digest. Logs are in `build/verification/amend.U7n6q8va/replay/audit-negative.json`. Original and replacement IDs were distinct within each instrument. The last working hold was 2,329,400 minor units. Halt released that exact amount, restoring opening shares, cash and maker book. Each run had the same SHA-256 of the ordered receipt list, `b96a8aaa740097e8a7a606c9621fc734ab172baf4f0bffb9cddc920f08ccfec8`.

| Elapsed seconds on the local host | Previous, run 1 | Previous, run 2 | Updated, run 1 | Updated, run 2 |
|---|---:|---:|---:|---:|
| Reopen with 512 working orders | 8.407 | 12.669 | 0.978 | 0.924 |
| Reopen after halt | 8.904 | 9.198 | 0.905 | 0.847 |

### Paired controller check

The full runs above were sequential and some overlapped other verification work. To isolate replay, the [paired comparison](load/amend-replay-pairs.json) also timed both executables on the same private, unmodified archives. For working state it used a new private copy of the original first 1,022 records. For halted state it read all 1,023. The second pair reversed execution order. Each interval includes CLI launch, full replay and readout. Responses matched byte for byte for each head. The same C++ book and risk binaries ran in both paths.

| State | First binary run | Previous controller, s | Updated controller, s |
|---|---|---:|---:|
| Working | Previous | 7.340 | 0.826 |
| Halted | Previous | 7.544 | 0.666 |
| Working | Updated | 8.786 | 0.652 |
| Halted | Updated | 7.810 | 0.726 |

The [replay group](../architecture/continuous-risk.md#rebuilding-a-long-archive) amortizes startup only for existing records. New waves retain their independent worker exit checks. The [process tests](../../go/oms/continuous_replay_gate_test.go) counted 256 and 2 checked requests in two worker processes for 129 two-request waves. They verified exact 2,048-frame rotation, conservative rotation for retries and fresh workers for both subsequent writes. Injected nonzero exits and trailing output each prevented successful readout, retry and append, stream readiness and group rollover. Timings are diagnostic. Two paired samples cannot establish tail latency, sustained rates or distributed recovery.

## Continuous scenario

Run `make run-continuous` from the repository root. The [driver](../../tools/scripts/run_continuous.py) compares a warm two-wave session with a process restart between waves. Each wave must have the same acknowledgements, trades and archive bytes in both paths. It retries a lost acknowledgement, rejects a stale head, refuses a write after closure and rejects a modified account reservation even after the test recomputes the hash chain.

| Reference result | Expected value |
|---|---|
| Closed head | `999989d623c080e799d3062f7c6585ddfae7dfc4942c9081f238ce77b1675c2d` |
| Settlement state | `dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998` |
| Account A | 20,000 minor units, holdings of 20 and 60, no remaining holds |
| Reconciliation | Two gross transfers, zero pending obligations, identical report after restart |

The [risk controller](../architecture/continuous-risk.md) owns the shared cash limit. The [book](../architecture/continuous-book.md) keeps instrument sequences separate. [Gross settlement](../architecture/continuous-settlement.md) verifies the closed archive against a separately retained head. The holder of that head must protect it independently. No external settlement is sent.

## Recovery under load

After the release build, run the [durable workload](../../tools/scripts/bench_continuous.py) with the indicated wave count and size. The command submits the whole backlog at launch. It checks every archived wave against its input, verifies the expected matched orders, checks conservation and replays the entire session to the last receipt. These are local measurements of a fixed backlog. For scheduled order arrivals use the [open-loop profiles](load-and-recovery.md).

```sh
ONEMARKET_ENV=SIM python3 tools/scripts/bench_continuous.py --waves 17 --size 512
ONEMARKET_ENV=SIM python3 tools/scripts/bench_continuous.py --waves 64 --size 256
ONEMARKET_ENV=SIM python3 tools/scripts/bench_continuous.py --waves 128 --size 512
```

| Saved run | Completed / offered | Fills | Observed requests/s | Recovery |
|---|---:|---:|---:|---:|
| [64 waves](load/portfolio-16384.json) | 16,384 / 16,384 | 8,192 | 8,952 | 1.406 s |
| [128 waves](load/portfolio-65536.json) | 65,536 / 65,536 | 32,768 | 11,929 | 4.903 s |

The saved reports describe the binaries and host recorded in those files. The December 14 rerun matched the saved head hashes, request and fill counts, wave sizes and archived byte counts in both cases. See `build/m0-followup/portfolio.log` locally. Timings vary with the host. The 17-wave case runs in `make certify` and crosses an instrument's 4,096-command rollover.

## Scheduled orders and worker startup

2026-12-15 · [Eight SIM reports](load/portfolio-stream.json) · [Protocol and timing boundaries](../architecture/portfolio-stream.md)

Each comparison offered 2,048 instructions at 3,200/s, in 64 waves of 32 with 64 outstanding slots. The control used the same release build with the single call to `p.prepareGate()` omitted using a local Go build overlay. That starts each risk worker on first use. The candidate started the next unused worker during the previous publication. Runs alternated control/candidate, candidate/control, control/candidate on the same shared arm64 Mac with Go 1.27.5 and Clang 23. No CPU pinning or power control was available. Each cell is the median of three per-run statistics.

| Risk worker launch | Completed/s | Scheduled p99 | Queue p99 | Dispatch to reply p99 | Drain |
| --- | ---: | ---: | ---: | ---: | ---: |
| On first use | 2,078 | 355.29 ms | 339.04 ms | 23.97 ms | 345.49 ms |
| During previous publication | 2,877 | 81.73 ms | 70.76 ms | 25.01 ms | 71.79 ms |

The gain came from a shorter queue. The median of the per-run p50 submission totals fell from 7.50 to 0.76 ms per wave. Launching the next process took about 1.00 ms. Dispatch-to-reply p99 increased slightly and the scheduled p99 ranged from 18.95 to 113.72 ms with overlap. The short comparison has only 64 independent wave latencies per run, so p99 and p99.9 both select the maximum. All six runs completed every request, verified 1,024 fills and produced identical digests for all 65 records including close. The final head was `76d12dbee3e966393852b049b844b0b5de33275ff3cfb29c828eaa643b983881`.

The sustained case offered 32,000 instructions over 20 seconds, with 1,000 independent waves. All completed within the window. Scheduled response was 12.46 ms at p50, 34.15 ms at p99 and 56.54 ms at p99.9. Full recovery took 10.47 seconds. A separate burst test offered four waves at once with two slots. Of 4,096 instructions, 2,016 committed and 2,080 were refused before dispatch. The [client](../../tools/scripts/bench_stream.py) checked each offered wave and recovered the final receipt in a fresh process. The 65,536-request fixed backlog also reproduced its previous head and 32,768 fills, taking 4.57 seconds to replay 128 larger waves. Replay still repeats the risk process and reconciliation for every wave.

```bash
make build
export ONEMARKET_ENV=SIM
python3 tools/scripts/bench_stream.py --waves 64 --size 32 --rate 3200 --depth 64
python3 tools/scripts/bench_stream.py --waves 128 --size 32 --rate 3200 --burst 4 --depth 2
python3 tools/scripts/bench_stream.py --waves 1000 --size 32 --rate 1600 --depth 8
```

The eight saved load reports predate the [controller](../../tools/sessionctl/main.go) change that unwinds on a client pipe deadline or broken reply. The [later verification](M6-evidence.md#workspace-and-recovery-recheck) includes that change. Compare only runs with the binary hashes and conditions recorded in each report.

The [price index](../architecture/self-trade-index.md) has a separate reference-model test and lookup benchmark. The [archive drill](../architecture/archive-recovery.md) tests five real process kills and failed or delayed writes. [Process-level recovery tests](../../tools/recovery/test_portfolio.py) verify competing writers, lost replies, lock release after stream close and exact gross settlement. These are local results. Production capacity, storage power loss and recovery between sites remain unverified.

## Connected practice benchmark

The December 15 [paired report](load/practice.json) records one operator on five synthetic instruments, eight fresh sessions per mode and 40 scheduled tickets per mode. Each pair alternates which controller runs first. The [benchmark](../../dashboard/benchmark.py) schedules a two-level partial fill, cancellation, sale, unfunded buy and resting sell 10 ms apart. The next deadline stays fixed even when an earlier response arrives late. Completions include eight expected risk denials per mode.

| Local observation | Controller per request | Warm controller |
|---|---:|---:|
| Median service time | 47.43 ms | 8.05 ms |
| Median response from scheduled time | 112.19 ms | 11.76 ms |
| Completions per second including drain | 18 | 92 |
| Median opening reset | 33.96 ms | 59.89 ms |
| Median exact retry after a lost reply | 46.81 ms | 104.96 ms |
| Median resumed cancel | 54.39 ms | 6.72 ms |

The warm worker reduces the cost of ordinary tickets. Reset and recovery start a worker and cost more in this sample. Reset, retry, resumed cancel and a fresh replay were timed separately from the five scheduled tickets. Both modes produced byte-identical snapshots, with final receipt `ffae75bbfd60d8ffa9730763a2e68600ee4601d522473ef85450b882d8c10603`. The [regression test](../../dashboard/test_benchmark.py) recomputes both summaries from the raw times and checks the alternating order.

Reproduce after `make build` using a new output path.

```bash
ONEMARKET_ENV=SIM python3 -B -m dashboard.benchmark --pairs 8 --rate 100 --output build/practice-paired.json
```

This measures the local Python order call including controller and archive work. HTTP, browser rendering, network and concurrent clients are outside the measurement. Eight five-ticket windows give no reliable estimate of sustained throughput or tail latency under production load.

## Retained practice restart

The [retained run](load/retained.json) compares two warm SIM controllers on the same five-ticket schedule. Each path completed 40 of 40 submissions including eight expected risk denials. All seven snapshots and the final receipt matched across the eight alternating pairs. The [test](../../dashboard/test_benchmark.py) checks the raw schedules against both summaries.

| Median local observation | Temporary | Retained |
|---|---:|---:|
| Service time | 7.64 ms | 8.32 ms |
| Response from scheduled time | 9.77 ms | 10.88 ms |
| Opening reset | 56.93 ms | 57.01 ms |
| Exact retry | 90.95 ms | 93.80 ms |
| Resumed cancel | 7.96 ms | 8.58 ms |
| Reopen and verify after shutdown | Unavailable | 50.26 ms |

Each retained submission publishes its intent and confirmation separately. The retained response median was 1.11 ms higher in this sample. The last reply arrived 0.90 ms past the combined scheduled windows. Restart includes a new store, controller and verified readback after closing the old ones. These short windows exclude HTTP, browser work, concurrent clients and host failures. They cannot establish sustained throughput, recovery objectives or production capacity.

```bash
ONEMARKET_ENV=SIM python3 -B -m dashboard.benchmark --retained --pairs 8 --rate 100 --output build/practice-retained.json
```
