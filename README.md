# OneMarket

**Follow a simulated order from risk checks to settlement, then replay it after a crash.**

OneMarket is an independent research project exploring exchange infrastructure
for the Dhaka equities market. A C++23 matching engine, Go order management
system and Python replay tools share one deterministic trading session.
All instruments, orders and balances are synthetic. There is no live
exchange connection or real order routing.

[Run the demo](#run-the-demo) · [Inspect a trade](#inspect-a-trade) · [Verification](#verification) · [Pilot checklist](docs/pmo/pilot-sprint.md)

```mermaid
flowchart LR
    A[Order] --> B[Go OMS]
    B --> C{Pre-trade risk}
    C -->|Allow| D[C++ order book]
    C -->|Reject| E[Order receipt]
    D --> F[Execution journal]
    F --> G[Market data replay]
    F --> H[Settlement and surveillance]
    G --> I[Offline dashboard]
    H --> I
```

## Run the demo

Use macOS on Apple silicon or Linux x86-64 for the pinned
[embedded ClickHouse package](docs/runbooks/market-data.md#embedded-clickhouse).
Install a C++23 compiler with `<expected>`, CMake 3.28+, Ninja, GNU Make,
Go 1.25+, Python 3.9+ with venv, and Node.js 20+.
See [local setup](docs/runbooks/local-dev.md#set-up) for compiler details.
The offline demo runs without Docker.

From a fresh checkout, run these commands in Bash.

```bash
export ONEMARKET_ENV=SIM
python3 -m venv build/venv
source build/venv/bin/activate
python3 -m pip install --require-hashes -r tools/scripts/requirements.txt
python3 -m pip install --require-hashes --no-deps --only-binary=:all: \
  --target build/md-python -r tools/replayctl/requirements.txt
make bootstrap
make api-kit
```

Open the generated HTML files directly in a modern browser.
Keep the files together so the links between views work.

| File under `build/dashboard/` | What to try |
| --- | --- |
| [OneMarket.html](docs/runbooks/dashboard.md) | Place a preset order, inspect a partial fill and close the session. |
| [Markets.html](docs/runbooks/markets.md) | Simulate a disconnect at update 240. Recover to 241 and check that the duplicate was ignored. |
| [Developer.html](docs/runbooks/developer-api.md) | Inspect recorded API responses and reproduce a watchlist using the [Python SDK](sdk/python/README.md). |
| [OneMarket-SIM.zip](docs/runbooks/developer-api.md#run-the-standalone-kit) | Extract the two read-only viewers and a standalone recovery exercise. |

## Inspect a trade

1. In **Trade**, select **NEXA → Buy → Ask → 100**. Review and confirm.
   The first 80 shares fill at ৳128.45 each. The unfilled 20 reserve ৳2,569.
2. [Amend the remaining order](docs/runbooks/dashboard.md#amend-an-open-order)
   and inspect both order IDs in **History**. Compare quantities, prices
   and execution IDs against the tape.
3. In **Close and settle**, [replay the receipts](docs/runbooks/dashboard.md#replay-the-closing-ledger).
   The duplicate cash receipt appears in the audit trail. The ledger posts it once.

For custom prices, use `make dashboard-local`. To reopen a verified practice
portfolio after a restart, use `make dashboard-retained`. Both require
permission to bind a local listener.

## Verification

| Scope | Reproduce | Latest local evidence |
| --- | --- | --- |
| [Offline acceptance](docs/certification/M6-evidence.md) | `make certify` | 31 suites. All six interruption trials restored 51 records. |
| [Dashboard](docs/runbooks/dashboard.md#reproduce-and-test) | `make test-dashboard` | 225 Python and 76 JavaScript tests passed. |
| [Code and build checks](docs/runbooks/local-dev.md) | `make lint` | 348 script tests and 14 guard tests passed. |
| [Connected pilot](docs/runbooks/pilot-evidence.md) | `make pilot-preflight` | 0 of 6 stages verified. A complete Linux x86-64 run is pending. |

The [latency comparison](docs/certification/M2-evidence.md#december-20-paired-recheck)
used 12 paired runs at 20,000 orders per second. Median scheduled p99 was
**63.979 µs warm** and **6.880 ms cold**. Every cold run missed the
250 µs objective. These local timings end at the risk decision and exclude
matching, durable publication and settlement.

**Release is on hold.** [Service images](docs/incidents/STOPLINE-1.md)
and [build tools](docs/incidents/STOPLINE-2.md) require independent review
and human clearance. Keep the Compose stack stopped. The
[image review guide](docs/runbooks/image-review-kit.md) explains the
separate verification process.

## Explore the system

| Area | Design and evidence |
| --- | --- |
| Orders and matching | [Reference book](docs/runbooks/exchange-sim.md) · [Risk and recovery](docs/certification/M2-evidence.md) · [Continuous sessions](docs/architecture/continuous-risk.md) |
| Data and replay | [Sequenced feeds](docs/runbooks/market-data.md) · [Order history](docs/architecture/order-history.md) · [Load and recovery](docs/runbooks/load-and-recovery.md) |
| Post-trade | [Settlement and surveillance](docs/runbooks/posttrade.md) · [Onboarding and disclosures](docs/runbooks/access-disclosure.md) |
| Reproducibility | [Seeded journey](docs/runbooks/mvp.md) · [Traceability matrix](manifests/traceability.csv) · [Scale assessment](docs/architecture/prototype-scale.md) |
| Scope and decisions | [Architecture decisions](adr/README.md) · [Supply chain](docs/architecture/supply-chain.md) · [Open requirements](manifests/unknowns.yaml) |
