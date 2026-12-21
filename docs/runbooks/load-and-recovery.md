# Local load and recovery

SYNTHETIC_REFERENCE | DEV or SIM | Run at the repository root

Use one laptop and the existing compiler, Go and Python installations. No services, cloud account, Docker engine, external feed or new packages are required beyond the project build tools.

## Pick the least expensive test that answers the question

| Question | Command | Evidence |
|---|---|---|
| Can one overloaded book block unrelated books? | `make run-multi` | Deterministic route, four sealed journals and a standby replay in `build/multi/session.*/` |
| Does promotion refuse stale writers or a corrupt standby? | `make test-recovery` | Process, storage, competing portfolio writers, lost replies and identity checks |
| Did a change alter the existing broker, feed or ledger? | `make assess-scale` | Nine pinned hashes and three repeated sizes |
| How long do scheduled orders wait for a durable reply? | `make bench-stream` | [Scheduled portfolio results and burst commands](../certification/continuous.md#scheduled-orders-and-worker-startup) |
| Is the load generator still correct? | `make bench-local BENCH_SECONDS=1 BENCH_JOURNAL_RUNS=1` | Short CI exercise of all eight profiles and four flush policies |
| What does sustained traffic cost? | `make bench-local` | Five seconds per profile and three trials per flush policy |
| Is the busiest instrument building a backlog? | `ONEMARKET_ENV=SIM python3 tools/scripts/bench_local.py --profile hot --seconds 60 --rate 200000 --journal-runs 0` | One minute of arrivals after `make build`, with per-symbol timings |

Run comparative tests without a competing build. Use the same host, power settings, compiler and input. Keep the JSON file from each run, including bad runs. The harness spins one thread for accurate scheduling. A long test can consume one core for its entire duration. Use the short version for routine changes. `BENCH_SECONDS` ranges from 1 to 300 per profile. `BENCH_RATE` ranges from 4,000 to 2,000,000 in increments of 4,000. `BENCH_JOURNAL_RUNS` accepts 0, 1 or 3. Direct Python invocation supports repeated `--profile` arguments. Every invocation creates a private directory under `build/bench/`.

An unfiltered `make bench-local` now also measures [broker risk and market data](mvp.md#measure-performance) and retains the raw schedule, start and completion samples. Selecting a single book profile leaves the pipeline probes out. The full M6 measurements are in the [performance record](../certification/M6-evidence.md#local-performance).

## Read the result

### Exercise the full trading desk

Run `make build` once. Use `ONEMARKET_ENV=SIM python3 -B -m dashboard.capacity` from the root. This creates two new private archives under the printed directory without touching any saved practice session. It confirms 512 working orders, risk rejection, replacement, a late reply, two restarts and a halt. Allow time for more than 2,000 durable writes. The full receipt histories stay in the new directory.

Use `ONEMARKET_ENV=SIM python3 -B -m dashboard.capacity_audit RUN_DIRECTORY` with the directory printed by that command. The separate reader checks each canonical receipt, its link to the prior wave, exposure by instrument and order, and the final maker book and account. Compare `chain_sha256` and the three heads with the [recorded results](../certification/continuous.md#working-order-capacity-and-recovery). Investigate any difference before trusting the run. The two timing rows are observations on a local host. Older timings were obtained with the previous controller binary.

### Interpret the load profiles

The [C++ runner](../../cpp/bench/sim_load.cpp) uses fixed deadlines, a monotonic clock and integer ticks. The offered schedule continues through slow service and turnover of independent 4,000-command sessions. Only drained, balanced books may rotate. In-memory routing and durable writing are measured separately. The load generator holds no live orders across sessions. Each instrument receives its own order and command IDs.

- Steady traffic divides equally across four symbols. Poisson traffic uses 70/10/10/10 weights and approximate exponential gaps from the [committed inverse CDF](../../tests/fixtures/sim/arrival-gaps.json). Its 1,024 midpoint quantiles use millionths of the mean interval. The xoshiro generator uses the fixture seed and the purpose `workload.arrivals`.
- Broad, hot and overload waves contain 200 simultaneous offers. Broad sends 50 per book. Hot sends 140 to one book and 20 to each other book. With 64 slots per book the overload case must explicitly refuse 76 on the busiest instrument and none elsewhere. The 256-slot hot case must admit all. A new wave waits for the previous one to drain, with the delay counted from its original deadline.
- Cancellation profiles are 50%, 90% and 99% **attempts**. Each cycle begins with one seller. The first cancel succeeds. Additional attempts have fresh command IDs targeting the already closed order and must return `NOT_OPEN`. No rejected attempt counts as a successful cancellation.
- `offered_per_s` uses the schedule window. `achieved_per_s` counts dispatched outcomes, including book rejects, over the window plus drain. Queue refusals have a separate count and latency. `wave_lag_ns` measures delay to the start of admission per wave. `from_wave_start_ns` measures the rest through each dispatch, including time behind peers. `response_ns` includes both. Never add or subtract independent percentiles.
- The histogram rounds nanoseconds upward by less than 0.8% and retains the exact maximum. Counts are exact. The objective flags compare scheduled responses with the simulator objectives in the [technical handoff](../spec/onemarket-technical-handoff.md). Timing on a shared laptop is advisory. Wrong outcomes, lost work, invalid schedules and replay differences fail the run.

The [journal comparison](../architecture/journal-groups.md) submits 256 commands as one ready script. It measures actual writes, syncs and mark publication at bounds of 1, 4, 16 and 64. Every run must have the same final files, replay, 128 fills, zero resting quantity and conserved units. The default comparison rotates trial order. `persist_ns` covers the writer, while `wall_ns` includes process launch and script processing. Neither is per-order latency.

## Recovery and escalation

Follow the [standby drill](../architecture/replica-drill.md) to inspect the active writer, receipt and term. A missing or divergent pin blocks promotion. Preserve the session and witness directories. Do not change expected hashes to clear an error. Investigate unexpected trade or settlement differences under the project's stop-line process. A failed timing goal warrants profiling and a rerun on a controlled host. No latency target permits skipping a durability barrier.

The [design](../architecture/load-and-recovery.md) and [measurements](../certification/load-and-recovery.md) define the boundary of these results. Shared-host fencing exercises publication of completed journals. Live cross-host recovery, broker collateral across instruments and actual DSE traffic require independent review and authorized inputs.
