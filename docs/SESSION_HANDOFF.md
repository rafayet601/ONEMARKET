# Session handoff (2026-12-21)

**Working objective.** Move OneMarket toward a deployable trading system with reliable read-only DSE market data. Prefer official DSE Market Data Service access. Verify the source, rights and latency, flag stale data promptly, and restore a consistent snapshot after interruption without missing or double-counting trades. Keep prices, orders and account state isolated. Measure failure and recovery before any claim of live readiness.

**Current milestone.** The local M0–M6 simulator has passed the
[offline acceptance suite](certification/M6-evidence.md#december-21-verification).
Of 220 milestone tasks, 181 are in review, 35 await stakeholder input and
four are held or depend on the supply-chain hold. No task or human gate
was promoted. The other 75 program tasks are deferred or out of phase.

Open `build/dashboard/OneMarket.html` to [trace an amended order](runbooks/dashboard.md#inspect-a-confirmed-order).
The private walkthrough bundle in
`build/verification/swarm.j5rkZ1Yv/OneMarket-Offline.zip` includes the
trading desk, Markets, Developer and the standalone SDK exercise. Extract
it and open `Start Here.txt`. The smaller developer ZIP from `make api-kit`
still contains only the two read-only pages and its example files.
Open `build/dashboard/Markets.html` for the [offline disconnect drill](runbooks/markets.md#reconnect-without-a-server).
Select **Simulate disconnect** and **Recover** at 240 to see a duplicate
ignored and a single advance to 241. Run `make browser-review` for a
separate [desktop review page](runbooks/dashboard.md#reproduce-and-test).
Edge passed all three offline suites at five widths, including the visible
disconnect and recovery drill. **Settlement → Start over** now resets the
reference feed and review case without changing practice orders. In
**Session replay**, **Session details** shows verified onboarding and
publication summaries.
All five symbols are fictional. The offline [demo ZIP](../dashboard/kit/README.md)
reproduced both watchlists at update 257. No DSE feed is connected.

In the latest [OMS comparison](certification/M2-evidence.md#december-20-paired-recheck),
all 12 warm p99 values met 250 µs, with a median of 63.979 µs. All 12
cold runs missed, with a median of 6.880 ms. The latency target remains open.

**Active sprint.** The [checkpoint board](pmo/pilot-sprint.md) tracks
local regression, Linux readiness, all six SIM results, independent review,
the [private rehearsal](partnerships/broker-pilot.md#private-rehearsal-checklist),
performance and release holds.

The repaired desk passed all 76 JavaScript checks. With Node available
the builder now checks the entire trading script before publication.
`make pilot-kit` rebuilds the private Linux handoff. Both CI and the
launcher recheck the named report and its summary digest. The latest
macOS run still has 0/6 connected results verified.

**Docker recovery completed on the Mac.** The Mac restart released the
deleted disk. Docker Desktop created a fresh `Docker.raw` and retained it
through the built-in update from 4.75.0 to 4.103.0. The dashboard showed
**Engine running**, **You are up to date** and an empty container list.
The VM log confirmed Engine 29.10.2 initialized. Free space measured
57,812 MiB, above the 4 GiB minimum. No further disk recovery is needed.

**Remaining access check.** The [read-only host check](runbooks/local-dev.md#check-local-docker)
passed CLI, Compose and configuration validation. The managed shell still
received access denied at the Docker socket, so `make docker-check` exited
nonzero. Recheck it in a regular Mac Terminal. Keep the socket private.
See `build/verification/desktop.fNDGZuvm/` for the dashboard observation,
daemon events, host check and 34 passing setup and recovery tests.
Both image holds remain open. The independent review still needs Cosign,
Trivy and registry access. No OneMarket services were started.

The full host check validates the rendered Compose configuration before
automatic startup. Seven image pins, eight distinct loopback ports and five
read-only bind files passed. A conflicting port, the disabled ClickHouse
user and an invalid object store key all failed in controlled checks.
See `build/verification/docker-host.HhXdsOkD/config.log` for these cases.

**Next checks.** On a listener-enabled Linux x86-64 host, use the
[private kit](pmo/pilot-sprint.md#private-linux-handoff) and run
`ONEMARKET_ENV=SIM bash tools/scripts/pilot_linux.sh` from the extraction.
For the [full checkout](runbooks/pilot-evidence.md#prepare-a-full-checkout), run `make pilot-preflight` and then
`make pilot-evidence`. Recheck the specific directory with
`make pilot-checkpoint PILOT_RUN=build/pilot/run.ID` using the same
Markets interpreter. The collector runs all six checks, including
[the two recovery trials](runbooks/posttrade.md#verify-process-recovery-on-linux)
on disposable Linux storage. Both recovery workloads passed locally on macOS.
The [release and pilot blockers](#remaining-priorities) remain open.

**Parallel tracks.** Evaluate software for a [broker pilot](partnerships/broker-pilot.md) and separate [developer distribution rights](partnerships/data-rights.md). The [broker introduction template](partnerships/broker-inquiry.txt) proposes a synthetic demonstration. The [DSE draft](partnerships/dse-distribution.txt) separates private testing, broker deployment and onward API rights. Both remain unsent. Retain the earlier [private inquiry](runbooks/dse-mds-inquiry.txt) as an alternative. Do not send both DSE drafts.

**Developer demo.** Run `ONEMARKET_ENV=SIM make api-kit`. In `build/dashboard/Developer.html` choose **Updates → Quickstart → Python SDK**. The [standalone kit](../dashboard/kit/README.md) in `build/dashboard/OneMarket-SIM.zip` can replay the same two updates without the repository. The [sandbox runbook](runbooks/developer-api.md) covers the [HTTP contract](../contracts/openapi/market-data.v1.yaml), [SDK](../sdk/python/README.md), [temporary keys](architecture/sandbox-access.md) and separate listener checks. [DSE access](runbooks/markets.md#dse-access) remains unconfirmed. Keep GAP-1, U-009 and both STOP-LINEs open.

Start with **Desk drill → Close and settle → Receipt timeline** in `build/dashboard/OneMarket.html`. The [five recorded stages](runbooks/dashboard.md#replay-the-closing-ledger) distinguish trade-date and settled balances and show why a repeated cash confirmation leaves the ledger unchanged. See [M6 verification](certification/M6-evidence.md#receipt-timeline-and-recovery) for the browser checks and certification limits. The [post-trade runbook](runbooks/posttrade.md) covers `make run-receipts` and `make bench-receipts`. [M4 evidence](certification/M4-evidence.md) covers recovery timing, reconciliation and the surveillance comparison. Results are local and synthetic.

The latest [portable review kit](certification/M0-evidence.md#december-20-review-kit) includes the Markets dependency pin. Its 118 offline tests passed. It also checks the returned plugin archive, scanner compiler versions, database timing, the publisher recipe and platform layers. Both STOP-LINEs remain open. The next external dependency is an isolated reviewer with trusted tools, registry access and independent evidence for both Linux architectures. Preserve all findings. No integration, promotion or owner approval has been recorded.

The [order flow exercise](runbooks/dashboard.md#trade-against-competing-orders) adds a separate NEXA trading account and competing limit orders. All 14 paths use the real SIM risk, matching and replay programs. Use the [dashboard evidence](certification/M6-evidence.md#interactive-order-flow) to distinguish those results from live acceptance. The [Docker review kit](certification/M0-evidence.md#december-15-image-configuration-and-scanner-database) now requires raw configuration and database metadata for each platform. Previous bundles without those files cannot satisfy the new checks. Both STOP-LINEs remain open.

The [working-order walkthrough](runbooks/dashboard.md#amend-an-open-order) covers a partial NEXA buy and an amendment with fresh queue priority. Local practice supports repeated changes of price and remaining size. The standalone file has two choices per working order. The [capacity and recovery results](certification/continuous.md#working-order-capacity-and-recovery) compare four 1,023-receipt histories. [Bounded risk replay](architecture/continuous-risk.md#rebuilding-a-long-archive) keeps the exit check for every new wave. Only sealed history can share a process. Full verification and both incident records remain separate gates.

The [trading workspace](runbooks/dashboard.md#recover-a-stale-book) now replays an interrupted market data feed. In **Session replay → Exchange**, deliver a late packet and verify recovery from the reference checkpoint. [M3 measurements](certification/M3-evidence.md#slow-subscriber-and-file-replay) cover the two local readers and the file replay memory comparison. [M0](certification/M0-evidence.md) records the refreshed portable review kit and outstanding image checks.

The owner authorized work through M6. The [offline simulator](runbooks/exchange-sim.md) builds and runs. See [M1 verification](certification/M1-evidence.md) and the [status ledger](../manifests/status.json). The December 20 recheck used the working tree on `cf19863` with prior local edits preserved. The [M0 follow-up](certification/M0-evidence.md) covers the current inventory check and the rerun against local history. Independent review is pending.

[STOP-LINE 1](incidents/STOPLINE-1.md) blocks Compose integration and release. The [replacement review](architecture/image-remediation.md#december-14-candidate-results) found zero High or Critical matches for the proposed QuenchWorks Kafka 4.3.2 and PostgreSQL 17.12 pins on amd64 and arm64. The new volumes are isolated from the old data. The [next four proposed services and tool replacements](architecture/image-remediation.md#third-review-round) await independent verification. The current Compose pins differ from the last scan inventory. [STOP-LINE 2](incidents/STOPLINE-2.md) covers all four pinned tool images. The Grafana recipe strips plugin signatures. Its pinned base is denied for launch and needs a [signed plugin rebuild](../deploy/grafana/README.md). Use `make review-kit` and follow the [isolated review procedure](runbooks/image-review-kit.md) with verified Cosign, Trivy and gpgv. The new [plugin preparation script](../deploy/grafana/prepare.py) authenticates and scans the platform-specific Prometheus package before producing a build context. Local requests for both architectures failed DNS resolution. No signed package was obtained. The existing [image inventory](certification/image-review.json) is historical. Both incident records are owner-managed.

See the [matching engine recommendation](architecture/matching-strategy.md) for the independent simulator, authorized vendor conformance tests and the evidence needed before considering a production build.

M2 offline batch, gateway and recovery are available via `make run-oms`. See [M2 review](certification/M2-evidence.md). M3 captures and reconstructs synthetic depth with `make run-feed`. [M3 evidence](certification/M3-evidence.md) and the [market data runbook](runbooks/market-data.md) cover local ClickHouse verification and remaining limits. M4 verifies settlement and surveillance against a completed broker session via `make run-posttrade`. See [M4 evidence](certification/M4-evidence.md). M5 adds synthetic investor access, identity callbacks, private status recovery and bilingual issuer publication via `make run-access`. See the [M5 runbook](runbooks/access-disclosure.md) and [M5 evidence](certification/M5-evidence.md). The M4 resume and evidence paths now reject stray dispatch files for sessions with no routed orders. The [M6 harness](runbooks/mvp.md) verifies two complete seeded runs with embedded ClickHouse, crash recovery and admission. See [M6 evidence](certification/M6-evidence.md) and the [matrix](../manifests/traceability.csv). Hold external promotion for human review.

The M1 restart restored Docker Desktop and the M1 project SBOM rescan passed. The engine timed out again in M3 and M4. M5 and M6 bootstrap also reported Docker unreachable. The pinned local macOS scanner passed its seven checks in M6. The embedded ClickHouse test is independent of Docker. The subsequent native Grype scan ran without the Docker daemon. All 14 native scanner integration tests passed historically. Both native override paths are now quarantined. The current controls reject skipped live tests. The full release scan remains outstanding. The local Go minimum is 1.25.

Use `make assess-scale` after changes to matching, risk, replay or settlement. See [measured limits and next experiments](architecture/prototype-scale.md). The risk gateway now uses a single bounded process per active offline batch. The [local benchmark and recovery drill](runbooks/load-and-recovery.md) cover the requested simulator performance work. Run `make certify` for the offline fixture suite. The broker and feed timing extensions run under `make bench-local`. The release incident remains open.

The [scheduled order benchmark](certification/continuous.md#scheduled-orders-and-worker-startup) is available through `make bench-stream`. Compare the new [price index](architecture/self-trade-index.md), [stream protocol](architecture/portfolio-stream.md) and [archive recovery tests](architecture/archive-recovery.md) before changing the commit boundary. Full replay remains expensive on many small waves.

## December 16 verification

The new [Markets controls](runbooks/markets.md#inspect-the-tape) allow
single-update replay and independent candle inspection. The packaged page
passed the [five-width Chrome checks](certification/M6-evidence.md#candle-inspection-and-single-updates).
Use **Earlier candle** to pin a time, then move the replay with **Next update**.
The session totals move forward while the chart retains the selected time.

The [reader tests and paired timings](certification/M3-evidence.md#reader-recovery-and-concurrency)
cover concurrent SIM reads, 83 API tests, four independent contract checks
and recovery after five process interruptions. Use `ONEMARKET_ENV=SIM make api-watchlist`
to replay the same range twice and continue to the closing snapshot. The local
test logs are under `build/verification/market-ops.gcHDepgv/`. This host denied
both TCP binds in `make test-api-loopback`.

### Reader and Markets build

At `5ed42c9` all 14 local stages of `make verify` passed through sanitizers,
including 206 dashboard Python and 34 JavaScript checks. The 31 logs in
`build/certification/sim.8r4tq_n_` matched the report and all 22 verdicts matched
[M6](certification/M6-results.json). The security requirement remains held.
Only the 99% cancel workload met every latency target in this smoke run.
`go test -count=1 -race ./...` passed in the 19 packages with tests. The
subsequent Docker changes passed `make lint` with 263 script and 14 guard tests.

`make verify` returned failure. Actionlint, Gitleaks and Syft refused execution
under STOP-LINE 2, blocking the secret controls and vulnerability scan.
`make test-integration` refused startup under STOP-LINE 1. Ten isolated Markets
transport checks passed. Two optional listener checks still require loopback
permission and an isolated installation of the pinned WebSocket wheel.

### Earlier full run

All 14 local stages of `make verify` passed through sanitizers. The dashboard passed 164 Python and 24 JavaScript tests. The 31 evidence logs in `build/certification/sim.lf6zjfod` matched their recorded hashes. The 22 checks agreed with [M6](certification/M6-results.json), including 19 verified in SIM, two local-only and one held. The [scale assessment](architecture/prototype-scale.md) matched the pinned journal, feed and ledger hashes at 8, 64 and 256 requests in all three runs per size. The local report is `build/scale/assessment.9_81f336/report.json`.

After the scanner updates, a separate lint run passed 249 script tests, 14 guard tests and the static checks. Go race tests passed for canonical JSON, the archive, OMS and settlement. The local logs are in `build/verification/receipts-long.MylzqbQ9/`.

**Full verification failed.** STOP-LINE 2 refused actionlint, Gitleaks and Syft before execution. Secret-scan controls and vulnerability scanning were blocked. The Grype pin is also denied. STOP-LINE 1 still prevents service launch. No release is authorized.

## Remaining priorities

The December 21 offline recheck passed 31 suites. The clean dashboard
build passed 225 Python and 76 JavaScript tests. See
[the current evidence](certification/M6-evidence.md#december-21-verification)
and the [checkpoint board](pmo/pilot-sprint.md). All six pilot stages
remain unverified. Full release verification remains blocked. The earlier
desktop and sanitizer checks are recorded with the December 20 results.

### P0 — Release blockers

- [ ] Start the [independent registry review](runbooks/image-review-kit.md)
  on an isolated host with at least 4 GiB free, working registry and trust
  service access, and independently verified Cosign and Trivy. This step
  can run without a Docker socket. The Grafana plugin review also needs
  trusted gpgv. Docker access is needed later for isolated integration.
- [ ] For [STOP-LINE 2](incidents/STOPLINE-2.md), verify replacement build
  tools on linux/amd64 and linux/arm64. Pass actionlint, Gitleaks and its
  controls, generate a fresh SBOM with Syft and run Grype.
- [ ] For [STOP-LINE 1](incidents/STOPLINE-1.md), verify the four service
  replacements including the signed Grafana plugin rebuild. Require all
  23 fresh scan reports and human clearance of both holds before isolated
  integration. Recheck `make verify`.

### P1 — Pilot blockers

- [ ] Complete TCP, WebSocket and browser acceptance with loopback
  support and the [pinned dependency](../dashboard/requirements-markets.txt).
  Include interruption and verified resumption.
- [ ] Obtain written DSE data rights and specifications and identify a
  broker sponsor for the [pilot](partnerships/broker-pilot.md).

These items confer no permission to contact a provider, change host
permissions, clear a hold or deploy.

## Orchestrator agenda

- [x] Bound concurrent SIM API reads, reject inconsistent cursors, reconcile a restarting watchlist and compare reply digests before and after indexing.
- [x] Exercise candle inspection, exact stepping, removal of closing depth on rewind, focus recovery and duplicate reconnects.
- [x] Exercise the offline disconnect control with verified snapshot recovery, duplicate delivery, cancellation during verification and terminal depth. The [visible Edge run](certification/M6-evidence.md#december-20-milestone-recheck) passed all five widths.
- [ ] Run `make test-api-loopback` where TCP listeners are allowed. Check simultaneous clients, a listener restart and rejection of the retired key.
- [x] Verify the isolated Markets viewer against all 3,600 SIM executions. Check duplicate refusal, bounded reconnect attempts, loss, recovery and terminal depth.
- [ ] Run `make test-markets-loopback` with the pinned wheel on a listener-enabled host. Exercise the browser against that socket through a server interruption.
- [ ] Obtain the provider's written specification and permitted-use terms. Build conformance tests from authorized samples and separately review production access.

- [x] Checked the five-stage receipt timeline in both display modes at five widths. Verified recovery after a lost acknowledgement, a competing writer and an interrupted batch. Rechecked identical economic results with [two controller versions](certification/M4-evidence.md#receipt-delivery-and-replay-cost).
- [x] Verified [512 trades through 1,024 revisions](certification/M4-evidence.md#full-history-and-restart) with one opening and 1,023 changed projections. Recovered from process death before any posting and after 255 trades had settled. Tested ambiguous publication, directory replacement, close errors and competing writers at the [archive boundary](architecture/archive-recovery.md).
- [ ] Repeat the recovery drills on a disposable Linux filesystem with stable local storage. Retain the trusted heads independently and recheck every archived byte, sync boundary, posting and balance. The current trials cover a running macOS host.

- [x] Added [retained SIM practice](runbooks/dashboard.md#keep-a-practice-session), a reviewed halt across all practice symbols and tests for uncertain writes, interrupted processes, stale tabs and lost HTTP replies. The [cost comparison](certification/continuous.md#retained-practice-restart) uses one local writer. Distributed ownership, live feeds and broker connectivity remain outside this demonstration.
- [ ] Screen all proposed services and build tools on a trusted host. The [full validation](architecture/image-remediation.md#full-validation) now binds both architecture reports to their original pinned index bytes. Both incidents remain open.

- [x] **Built the [interactive dashboard](runbooks/dashboard.md) for the stakeholder demo.** The five reference views use the [offline SIM journey](runbooks/mvp.md). Practice uses a separate matching session. Both are `SYNTHETIC_REFERENCE` and independent of Docker.
- [x] Added the seven-step desk drill, offline execution receipts and a connected session with multi-order cancellation, retry and stale-tab protection. The [paired measurements](certification/continuous.md#connected-practice-benchmark) separate ordinary order response from reset and recovery costs.
- [x] Verified the [offline and saved-session layouts](../dashboard/browser_check.js) at 1440, 1024, 768, 390 and 320 pixels in desktop Chrome. Checked symbol and buy/sell shortcuts, position weights and navigation from allocation back to the ticket. The saved-session layout replays simulator responses from an interrupted order lifecycle.
- [ ] Run `make test-browser` on a host that supports headless Chrome and loopback, then check physical touch interaction and full keyboard navigation. The real handler passed in-memory and socket-pair checks. The listener bind was denied here and the headless Chrome and Edge processes terminated with signal 6. Keep both incident holds in force.

| View | What the audience should see |
|---|---|
| Trading terminal | Submit a synthetic order and follow its effect on market depth, trade prints and candlesticks. |
| Desk drill | Follow a resting bid, partial fill, released cash, sale and rejection. Inspect the five receipt stages and resolve both simulated settlement exceptions. |
| Exchange control center | Inspect matching activity, throughput and latency from the selected run. |
| Broker dashboard | See buying power, positions and the reason an unfunded order was rejected. |
| Surveillance | Follow a flagged event through the evidence timeline to a review case. |
| Settlement | Trace a fill to its obligation, reconciliation and final holdings. |

Start with a walkthrough of one seeded session across all five views. Verify the displayed trades, balances and settlement totals against the run artifacts. Include a reset and replay that reproduces the same results. Keep both STOP-LINE holds in force.

## Toolchain (Apple M2, arm64, macOS 27)
| Tool | State |
|---|---|
| C++ | Homebrew clang 23.1.7 at `/opt/homebrew/opt/llvm/bin/clang++`. Apple clang's SDK libc++ lacks `<expected>`, `<print>`, `<source_location>`: do not use it. Link with `-L/opt/homebrew/opt/llvm/lib/c++ -Wl,-rpath,/opt/homebrew/opt/llvm/lib/c++`; set `CMAKE_PREFIX_PATH=/opt/homebrew/opt/llvm`. Harmless ld warning about macOS 27.2 dylib. |
| Ninja | 1.13.2 (Homebrew) |
| Go | 1.27.5 at `/opt/homebrew/bin/go`. Old 1.21.3 still at `/usr/local/go/bin/go`: ensure PATH picks Homebrew. |
| CMake | 4.4.3 |
| Docker | Desktop 4.103.0, Engine and CLI 29.10.2, Compose 5.8.1. Check socket access in the calling session before use. |
| Python | 3.9.6 + pyyaml 6.0.3 |
| make | GNU Make 3.81 (old; avoid 4.x-only features) |

## Human decisions
- Toolchain installs approved (llvm, ninja, go via brew).
- CI target: GitHub Actions (`.github/workflows/ci.yml`: build, tests, float-ban lint, SBOM via syft, secret scan).
- Creating custom subagents as needed: approved.

