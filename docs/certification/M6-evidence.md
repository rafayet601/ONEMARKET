# M6 offline simulator review

2026-12-21 · SYNTHETIC_REFERENCE · Final reviews pending

[Traceability](../../manifests/traceability.csv) · [Decision](../../adr/ADR-0011-offline-certification.md) · [Reference result](../../tests/fixtures/mvp/expected.json)

[Reproduction guide](../runbooks/mvp.md) · [Observed matrix](M6-results.json) · [Benchmark report](M6-benchmark.json)

## December 21 verification

`ONEMARKET_ENV=SIM make certify` passed all 31 offline suites. We checked
each retained log against the new report. Of the 22 traceability rows,
19 verified simulator behavior, two covered local checks and one remained
held. All six interruption trials restored 51 records. The report in
`build/certification/sim.v_s3w6ve/` has SHA-256
`9fde4b77d84225d1b3368d604065335b144c388a85c4fa717690379e35e340b6`.

A separate clean build passed 225 Python and 76 JavaScript dashboard
tests, including rejection of swapped executions and malformed desk
scripts. The three HTML pages and the developer ZIP matched the previous
build byte for byte. The macOS linker warned that the LLVM C++ library
targeted 27.2 while the build targeted 27.0. The build and tests completed.

Generated logs and demo files stay local. Follow the
[reproduction guide](../runbooks/mvp.md) to generate a fresh run. The
[connected pilot](../pmo/pilot-sprint.md) still requires Linux evidence.

## December 20 milestone recheck

The offline certification in `build/certification/sim.zax_vgpx/`
verified 22 traceability rows. All 31 log hashes matched, and all six
interruptions recovered 51 records. The report SHA-256 is
`a4b5f2fe74c9c285e256626b8d79cf123e1d15a8aed0f9ac61615f57fcb1dd1b`.
The dashboard rebuild passed 223 Python and 76 JavaScript tests after
the amendment warning was repaired. A new regression check compiles
the assembled classic script before replacing the saved page when Node
is available. It rejects a split string, duplicate declaration and
top-level return. See the [sprint board](../pmo/pilot-sprint.md)
for the separate 0/6 connected pilot result.

### Earlier run

The [pilot sprint](../pmo/pilot-sprint.md) repeated the offline suite
with the updated OMS session. Report `build/certification/sim.u5dcdgun/report.json`
has SHA-256 `c62ddcb7586369accc8b42ac31c8abc7152ce83cde476b255013b76309b04824`.
The independent readback matched all 31 log digests, 22 verdicts and
the pinned journals and state across the two seeded runs in
`build/mvp/journey.nuyt8x_r`, the reference and all six interruptions
in `build/mvp/crash.frjxeo71`. Every interrupted run restored 51 records.
The 19 verified SIM rows, two local checks and one held release check
are unchanged.

**Local regression.** All 14 local stages passed across runs in
`build/verification/sprint.gziDiT4j/`. Keep the results separate.

| Log | Result |
|---|---|
| `verify.log` | 12 local stages passed, including 169 Go unit tests, 19 Go properties and 20 C++ suites in both release and sanitizer builds. Lint and dashboard failed on this run. |
| `lint-recheck.log` | After consolidating the Make target list and using explicit path joins, 313 script tests, 14 guard tests and static checks passed. |
| `dashboard-recheck.log` | The first run stopped during low disk space. A fresh run passed 223 Python and 76 JavaScript tests with zero JavaScript skips, including rejection of swapped executions. |
| `race.log` | All 19 Go packages with tests passed race detection. |

Full `make verify` exited 2. STOP-LINE 2 denied actionlint, Gitleaks
and Syft. The scanner controls and vulnerability scan remain blocked.
The separate integration test refused startup under STOP-LINE 1.
The rechecks grant no clearance.

The [checkpoint board](../pmo/pilot-sprint.md#six-pilot-results)
separates pilot acceptance from these offline results. Two private
source archives matched byte for byte. A fresh extraction on macOS
used the existing ClickHouse wheel and Go cache. The three dashboard
pages matched the demo ZIP, and all 369 archived file digests matched
before and after the pilot attempt. The local CI summary and the
explicit recheck both reported **0/6** for `run.ymq2b0_n`.

The earlier run in `build/certification/sim.1bsbx8d0/report.json` passed
after the [certification checks](../../tools/cert-harness/matrix.py)
were tightened. Report SHA-256 was
`44ba8fb327b564308553aadf0a6178b8030604716dc3961fb3d10fb8c07d9c30`.
All 31 log hashes matched. The report agrees with the archived matrix
on every field except the run-specific log entries. The 22 rows cover
19 verified SIM checks, two local checks and the supply-chain hold.
Release authorization remains false.

In `build/mvp/journey.mik9z_pa` both runs matched the pinned state.
In `build/mvp/crash.0ey1vxzr` the six interruptions retained 1, 1, 6,
1, 27 and 51 durable records respectively. Each restored 51 records.
The independent readback compared all nine states, journal directories
and final marks, including the uninterrupted crash reference. The harness
also requires all 20 CTest names, complete Python summaries and no skipped
Go subtests. The [fresh review kit](M0-evidence.md#december-20-review-kit)
passed its offline controls.

Local checks are under `build/verification/swarm.j5rkZ1Yv/`.
`final-verify.log` records 14 passing stages through sanitizers, including
292 script tests, 14 guard tests, 168 Go unit and 19 Go property tests,
223 dashboard Python and 76 JavaScript tests. All 20 C++ suites passed
in release and with ASan/UBSan. A separate race run passed 19 Go packages.
The recheck followed a lint failure on path expressions corrected with
`joinpath`. The final `make verify` exit status was 2. STOP-LINE 2 denied
actionlint, Gitleaks and Syft, blocking the secret controls and vulnerability
scan. The separate integration preflight refused STOP-LINE 1. No images
were launched.

The local `OneMarket-Offline.zip` in that directory contains the three
tested pages, a walkthrough and the developer example. All eight file
digests matched after extraction. The Python exercise matched both
watchlists at 257. The archive SHA-256 is
`0cd83af62c72d84b29aac8932364903477c2b34e0b800f98348d45b72746f7f8`.
This local demo has no distribution or production approval.

In the one-second smoke run `build/bench/local.p_3ly8s9/`, five of eight book
profiles exceeded at least one latency target. Overload completed 124,000
offers and refused 76,000. At 20,000 offers per second, scheduled OMS and
risk p99 was 13.60 ms including startup and 66.25 µs after warmup. These
are measurements on a shared laptop, with no pilot capacity claim.

The earlier certification in `build/certification/sim.umrlyg3h/report.json`
matched all prior verdicts, matrix and state hashes. All 31 logs matched
their recorded digests. Only the run-specific evidence entries differed
from the archive below. The report hash was
`b420cee73e19f43f2df789fd456eb632fc5cc4d29c9d852004dc393016031097`.
See the [six paired risk trials](M2-evidence.md#december-20-oms-and-risk-latency)
and [disconnect drill](M3-evidence.md#december-20-stream-recovery).

The [observed matrix](M6-results.json) comes from
`build/certification/sim.l4__sz8d/report.json` (SHA-256
`6c296c0abbba27e8366010140f76000c709f1180dc0c9f19214d86499c0ce19a`).
All 31 log digests were recomputed against the report. The 22 verdicts
match the prior reference. Nineteen are verified in SIM, two cover local
behavior only and REQ-SC-001 remains held. Its links now cover both
incidents, changing the matrix hash. Earlier comparisons below refer to
the matrix at the time of each run. Release authorization remains false.

| Milestone | Tasks in review | Observed locally | Outstanding |
|---|---:|---|---|
| [M0](M0-evidence.md) | 16/25 | Build, contracts, seeded fixture, lint and offline review kit | Independent scans, signed provenance, clean CI and owner clearance |
| [M1](M1-evidence.md) | 15/20 | 27 process kills, checked segment close, reference comparison and replay | Hardware durability and review |
| [M2](M2-evidence.md) | 30/30 | OMS recovery, risk controls, shared holds and receipt history | Connected terminal acceptance |
| [M3](M3-evidence.md) | 20/25 | 105 of 105 loss intervals, 13 adjacent reorders, embedded ClickHouse and watchlist recovery | Real loopback, browser recovery and authorized data |
| [M4](M4-evidence.md) | 30/40 | Paired postings, two interrupted 1,024-revision histories and surveillance evidence | Linux recovery and external approvals |
| [M5](M5-evidence.md) | 45/50 | Callback authority and bilingual filing lineage | Partner and regulatory acceptance |
| M6 | 25/30 | Identical seeded journeys and six crash recoveries with 51 records each | Full release checks and human decisions |

Counts show tasks awaiting review out of the total assigned to each
milestone. Sign-off remains pending. The remaining
35 stakeholder tasks and four supply-chain tasks retain their original
states. The other 75 program tasks are outside these milestones.

The seeded session produced 21 ticks, two settlements, four review cases
and two filing versions. The state SHA-256 remained
`27338676a8d97f1bab18e03e3d143029851282282f3d789837a2cbf0bd145804`.
Release and ASan/UBSan each passed 20 C++ tests. Go passed 166 unit and
19 property tests. The separate race run passed 19 packages with tests.

**Performance remains informational.** In the [one-second local smoke run](load/sim-dec20.json),
the steady book completed 200,000 offers with a scheduled p99 of 2.751 µs.
Poisson arrivals reached 11.08 ms p99. Three of eight book profiles missed
at least one target. The overload case completed 124,000 and explicitly
refused 76,000. At 20,000 offers per second, OMS plus risk recorded
11.78 ms p99 with startup and 104.708 µs after warmup. This shared laptop
run cannot support production latency or capacity claims.

**Full verification failed.** The original `make verify` run overlapped
a benchmark fixture update and caught an incompatible practice snapshot
digest. After preserving the v1 digest and pinning the complete event
history separately, both affected stages passed on rerun. `make lint`
passed 272 script and 14 guard tests. `make test-dashboard` passed 218
Python and 72 JavaScript tests. Two builds produced identical trading,
Markets and developer pages and identical ZIP bytes. See `verify.log`,
`lint.log` and `dashboard.log` under `build/check-dec20/`.

[STOP-LINE 2](../incidents/STOPLINE-2.md) refused actionlint, Gitleaks
and Syft. Secret scanner controls and the vulnerability scan remain
blocked. [STOP-LINE 1](../incidents/STOPLINE-1.md) refused integration.
The scoped engineering reviews of journal persistence, listener isolation,
replay, order history, benchmark integrity and CI did not grant approval.

**Follow-up checks.** The rebuilt dashboard passed 221 Python and 75
JavaScript tests. All three page digests matched across two builds.
Lint passed 283 script tests, 14 guard tests and the static checks
after three ambiguous path expressions were rewritten using `joinpath`.
See `dashboard-recheck.log` and `lint-final.log` under `build/next-sim/`.
The engineering reviews covered gateway compatibility, reconnects,
evidence collection and the SIM boundary. No human decision changed.

**Pilot limits.** The [evidence runner](../runbooks/pilot-evidence.md)
recorded zero of six stages verified in `build/pilot/run.jg1wt0rw/report.json`
and again in `build/pilot/run.zivjxwmx/report.json`. All six log hashes and three
HTML hashes matched. Loopback binding returned EPERM, the pinned WebSocket
wheel was unavailable, headless Chrome exited with signal 6 and the
Linux recovery test correctly refused Darwin. The practice test now
requires a loopback-only confirmation for pilot evidence. Successful
in-memory handler output cannot meet this requirement.

**Desktop review.** An initial hidden tab suspended the Markets viewer
at update 240. In a visible Microsoft Edge tab, the [offline review page](../runbooks/dashboard.md#reproduce-and-test)
reported **3 of 3 sections passed**. The trading and retained desks,
Markets and Developer passed at 1440, 1024, 768, 390 and 320 pixels.
The desk checked order history, reference access and filings, keyboard
focus and two passes through settlement. Start over restored update 4 and
the first case without changing practice history. Markets ignored the
duplicate at 240, resumed at 241 and canceled a second recovery on restart.

The tested file was `build/verification/swarm.j5rkZ1Yv/Review.html`.
All three input pages matched the rebuilt dashboard byte for byte. The
independently regenerated harness differed only in the temporary retained
session ID. These in-browser assertions do not establish physical touch,
headless Chromium or live WebSocket acceptance.

The new Linux and browser checks are wired into
[CI](../../.github/workflows/ci.yml). There is no configured remote or
reported runner result. The [threat model](../threat-model/threat-model.md#optional-sim-listeners)
describes the local trust boundary.

## Developer sandbox verification

December 15 · SYNTHETIC_REFERENCE · SIM only · REVIEW

See the [sandbox checks](M3-evidence.md#developer-sandbox) for the local API, browser walkthrough and network limits. The [five-symbol replay](../runbooks/developer-api.md) and trading workspace retained the prior Markets and OneMarket HTML hashes. The build also generated the offline developer explorer.

`make verify` passed 14 stages, including 135 dashboard Python tests, 24 JavaScript tests, 168 Go tests and 20 C++ tests in each of the release and sanitizer builds. Recomputing the 31 suite log hashes in `build/certification/sim.4k1uzht4/report.json` found no omissions or skips. The report SHA-256 was `5748c53eccfbe5d8e7a9ef56ebf086d64d18f27112139f37c4b8730347ac23ab`. The journey, matrix and results matched the [reference](M6-results.json). Nineteen requirements are VERIFIED_SIM, two are LOCAL_ONLY and REQ-SC-001 remains HELD. Release authorization is false.

**Full verification failed.** [STOP-LINE 2](../incidents/STOPLINE-2.md) refused the flagged actionlint, Gitleaks and Syft images. The secret scanner controls and vulnerability scan were blocked. [STOP-LINE 1](../incidents/STOPLINE-1.md) still holds service integration and release. No service or tool was promoted. See `build/verification/api.9ZeAIhYx/verify.log` and `cert-check.log`.

## Markets workspace

### Candle inspection and single updates

December 16 · SYNTHETIC_REFERENCE · SIM only · REVIEW

Desktop Chrome reported `PASS markets 1440,1024,768,390,320` for the
[packaged viewer checks](../../dashboard/markets_browser.js). At each
width the tests used actual plotted coordinates, checked the OHLC readout,
exercised pointer, keyboard and candle buttons, recovered a gap and checked
that the final depth appeared only at update 720. The touch event is
synthetic. No physical phone was tested.

With the packaged file open separately, Chrome's accessibility tree
reported NEXA candle 179 at 12:58 with 10,290 shares while the session
remained at 720. Rewinding to 719 removed the bid and ask rows and changed
the last candle from 9,320 shares to a partial 7,180. A separate manual run
kept the 10:59 close pinned through a gap at 241 and recovery to 243.

The [renderer tests](../../dashboard/test_market_chart.js) and
[controller tests](../../dashboard/test_markets.js) passed all 17 cases.
They include a stationary mouse on a rescaling chart, preservation of
keyboard focus, a double recovery request during snapshot verification
and a repeated frame with no forward progress. The WebSocket cases use
simulated connections and Python-generated messages. TCP acceptance is open.

| Artifact | SHA-256 |
|---|---|
| `Markets.html` | `11a6f38f8b89d8c0aa816d87af89472bbbec77fbb1c20a41900c0911d82fe151` |
| `OneMarket-SIM.zip` | `af748a3f9c03a2ebc6d6a412e939b96b947a5f2dc8fea242e339bbd8204abfee` |

The local browser test page and Node output are in
`build/verification/market-ops.gcHDepgv/`. The [runbook](../runbooks/markets.md#inspect-the-tape)
describes the two independent controls.

### Original viewer

December 15 · SYNTHETIC_REFERENCE · SIM only · REVIEW

The [Markets viewer](../runbooks/markets.md) and original trading workspace rebuilt with the same hashes as the files opened in desktop Chrome. The [Markets assertions](../../dashboard/markets_browser.js) passed at 1440, 1024, 768, 390 and 320 CSS pixels. The [workspace assertions](../../dashboard/browser_check.js) passed at the same widths with both offline data and recorded retained-session replies. The Markets link opened the separate tab. During manual playback the screen froze at 255 when 256 was withheld. One recovery reached 257 in the paused state. Restart returned to 240.

| Packaged page | SHA-256 |
|---|---|
| Markets.html | `afecb327abd63695f9d4458a1538e3ae6cf269dfd0149be252ad0d1d1093a64c` |
| OneMarket.html | `3d81d69f2dcbe70990c13defbcb84163bec503da25c25aaa0bd8571645082f2a` |

The [controller tests](../../dashboard/test_markets.js) used Python-generated messages in a simulated socket. The initial 240 updates plus 480 increments matched the original five-instrument results. Tests covered duplicates, gaps, late callbacks, invalid startup, malformed messages, stalls, retry limits and a close immediately after the final tick. See [M3](M3-evidence.md#read-only-markets-replay) for the separate local reader and server tests.

Rehashing all 31 suite logs from `build/certification/sim.dxpziayr/report.json` verified their recorded checksums. No suite was skipped. Report SHA-256 was `e0d3db250503652d86f1731f2d5234a1dd2fa7f81422793de0f2e30c7dc40b09`. The matrix, journey digest and 22 results agree with the [reference](M6-results.json). Nineteen requirements are VERIFIED_SIM, two are LOCAL_ONLY and REQ-SC-001 is HELD. Release authorization is false.

Local logs and the two interactive layout harnesses are under `build/verification/markets.2Ss7j2RV/`. The optional TCP practice test passed 16 cases and failed one on a denied bind. The separate headless Chrome check exited with signal 6 before returning a document. Neither check is covered by the interactive Chrome results. The WebSocket dependency and network test remain outstanding. No live exchange session was attempted.

**Full verification failed.** Fourteen `make verify` stages passed, including 230 script tests, 14 guards, 13 recovery tests, 20 C++ tests in both release and sanitizer builds, 168 Go tests, 122 dashboard Python tests and 23 JavaScript tests. A separate Go race run passed 168 tests. Go vet and embedded ClickHouse replay also passed.

[STOP-LINE 2](../incidents/STOPLINE-2.md) prevented actionlint, Gitleaks and Syft from running. The dependent scanner tests and vulnerability scan were blocked. The separate Grype check also refused its flagged image. Both Compose configurations validated, but Docker socket access was denied. The independent review stopped before screening because trusted Cosign was unavailable. Trivy and gpgv were also missing. [STOP-LINE 1](../incidents/STOPLINE-1.md) stopped integration before launch. See `final-verify.log` and `gates.log`. No image was cleared.

## Receipt timeline and recovery

December 15 · SYNTHETIC_REFERENCE · SIM only · REVIEW

The new [receipt suite](../../tools/scripts/check_receipts.py) ran in certification. The independent recheck of `build/certification/sim.205zki2d/report.json` verified all 31 log digests and found no omitted or skipped suite. SHA-256 was `e297c1def730e955ff71e6d04004839f5c5362e22eb5c9950939b49e4443b462`. The matrix, journey and 22 row results matched the [previous reference](M6-results.json). The journey hash remained `27338676a8d97f1bab18e03e3d143029851282282f3d789837a2cbf0bd145804`. Nineteen rows are VERIFIED_SIM, two LOCAL_ONLY and REQ-SC-001 remains HELD. Release authorization is false.

The [Desk drill](../runbooks/dashboard.md#replay-the-closing-ledger) has its own NEXA session, distinct from the [M4 two-instrument fixture](M4-evidence.md#receipt-recovery-on-a-closed-portfolio). The [timeline tests](../../dashboard/test_receipt_timeline.py) inspect the raw archive, verify each projected state and reject conflicting and rehashed false results. A separate check of the final HTML verified five unique receipt heads, four economic states, all per-stage counts and balances, and equality with the existing final ledger. Stages 2 and 3 share the same ledger. The last receipt head is `e9e7614f9074b67d8dc4130b6381cd959d75edcd1040b98ebb689980f473e58e`.

The standalone page rebuilt during `make verify` was byte-identical to the file inspected in Chrome, SHA-256 `d87f999b651c86d0f05db602b79f0bae870d2a52d63ff56f95754325eb85f5c6`. It retained 185 opening choices, 130 amendments and the same 14 competing-order paths and order flow digest. Desktop Chrome returned `PASS 1440,1024,768,390,320 retained 1440,1024,768,390,320` for the [layout assertions](../../dashboard/browser_check.js). The second set uses recorded controller replies. Manual walkthrough confirmed two open exceptions on the cash-only delivery. Repeating cash left ৳25,000 and 100 shares. The purchase moved settled balances to ৳17,296 and 160 shares. The sale completed both trades at ৳21,146.50 and 130 shares.

The [M4 report](M4-evidence.md) compares five paired trials of the original and optimized controllers. The manual runbook replay also matched the original six-revision receipt and one-shot settlement. Logs and local recheck scripts are under `build/verification/recovery.mmXZyJ3j/`. The tester used `final-audit.py` for certification, `workspace-check.py` for the embedded data, `layout-check.html` for Chrome and `manual.sh` for the documented replay.

### Verification outcome

Fourteen `make verify` stages passed. The run covered 230 script tests, 14 guards, 13 recovery tests, 20 release C++ tests, 20 ASan/UBSan tests, 168 Go tests, 107 dashboard Python tests and 17 JavaScript tests. A separate run passed all 168 Go tests under the race detector. Go vet and embedded ClickHouse replay also passed.

**Overall verification failed.** [STOP-LINE 2](../incidents/STOPLINE-2.md) blocked execution of actionlint, Gitleaks and Syft, leaving the scanner controls and vulnerability scan blocked. [STOP-LINE 1](../incidents/STOPLINE-1.md) refused separate integration before launch. The [portable review kit](M0-evidence.md#scanner-rebuild-evidence) passed its offline checks. No new image was cleared. The previously retained binary archive and SBOMs still have their original hashes.

The optional TCP run passed 16 JavaScript tests and failed one when this host denied `socket.bind` with EPERM. The separate headless browser exited with signal 6 before returning a document. Keep both checks open for a host that can run them. The interactive Chrome checks above used the same layout assertions. See `final-verify.log`, `loopback.log`, `headless.log`, `go-race.log`, `vet.log`, `warehouse.log` and `gates.log` in the verification directory above.

## Interactive order flow

December 15 · SYNTHETIC_REFERENCE · SIM only · REVIEW

The [walkthrough](../runbooks/dashboard.md#trade-against-competing-orders) covers a separate NEXA account with 15 competing limit orders. The [generator](../../dashboard/flow.py) produced 14 paths, each with 18 displayed steps including the opening state. The [independent audit](../../dashboard/test_flow_audit.py) checked 246 commits and 14 fresh terminal replays. Six hold decisions reuse the last receipt without repeating the last print. Every path has the same external requests. Neither the duration of a step nor fill likelihood is a venue estimate.

| Buy 100 | First fill | Full fill | Executed shares | Gross BDT | Buying power BDT |
|---|---:|---:|---:|---:|---:|
| Join, keep | 13 | 17 | 100 | 12,835.00 | 12,165.00 |
| Improve, keep | 2 | 7 | 100 | 12,840.00 | 12,160.00 |
| Improve, cancel | 2 | — | 50 | 6,420.00 | 18,580.00 |
| Improve, replace | 2 | 6 | 100 | 12,843.50 | 12,156.50 |
| Cross | 1 | 1 | 100 | 12,846.00 | 12,154.00 |

The HTML rebuilt by `make verify` matched the file tested in Chrome byte for byte, SHA-256 `dbe6ea6e4063165e76f5c7be0d0d3a9ce688a11ee6bbcb51a92090feb06d9c40`. Its order flow projection hashed to `057044e9398927d747549ee689cf8f2f25f7641a0b2105756732e24c105e5248` with sorted keys and compact JSON. The original 185 practice responses and 130 amendments are still available. See `build/verification/flow.EW1FQ2Ul/workspace-check.json` for the 14 terminal heads.

Desktop Chrome passed the browser assertions at widths of 1440, 1024, 768, 390 and 320 pixels in the offline file and the retained-session fixture. The initial browser test expected a table before any trade. The corrected check explicitly requires an empty tape before the first execution and a populated table afterward. Manual review confirmed a pause at 50 filled, a ৳6,420 hold, amendment from order 17 to 23, zero remaining hold and the comparison after step 17. The retained fixture uses recorded controller replies.

The certification report `build/certification/sim.hk5gd236/report.json` had SHA-256 `94de58144ff6859dadae3cdf0c496b56cc361fcdd110464b19048b02fd39a327`. All 30 log digests matched. The journey, matrix and 22 results matched [M6-results.json](M6-results.json). Of these, 19 are VERIFIED_SIM, two LOCAL_ONLY and one HELD for REQ-SC-001. Release authorization is false.

Fourteen stages of `make verify` passed. The run covered 222 script tests, 14 guards, 13 recovery checks, 20 C++ tests in release and 20 under ASan/UBSan, 154 Go tests, 103 dashboard Python tests and 16 JavaScript tests. All 154 Go tests also passed with the race detector. Go vet and embedded ClickHouse replay passed. In the separate TCP run, 15 checks passed and the listener failed at `socket.bind` with EPERM. The standalone headless browser exited with signal 6. The real handler and streaming worker passed over a test transport.

Overall verification failed. [STOP-LINE 2](../incidents/STOPLINE-2.md) denied actionlint, Gitleaks and Syft. Scanner controls and the vulnerability scan remain blocked. [STOP-LINE 1](../incidents/STOPLINE-1.md) refused the separate integration test before startup. See [Docker review evidence](M0-evidence.md#december-15-image-configuration-and-scanner-database). The full output and additional checks are under `build/verification/flow.EW1FQ2Ul/` in `final-verify.log`, `go-race.log`, `vet.log`, `warehouse.log`, `headless.log`, `loopback.log` and `gates.log`.

## Working order amendments and bounded replay

December 15 · SIM only. The [operator walkthrough](../runbooks/dashboard.md#amend-an-open-order) and [design](../architecture/order-amendment.md) cover a price or size change on a single working order. The connected desk replaces an order only after risk authorization. The [OMS tests](M2-evidence.md#december-15-order-changes) demonstrate failure before publication. The [settlement checks](M4-evidence.md#amendments-in-a-closed-portfolio) include fills before and after an amendment in a single wave. Browser amendments are single-ticket operations. Each practice session is independent of the historical reference journey.

The packaged dashboard had SHA-256 `106548b8a144e04467a31ee099fd72730bb4002e26e69838c74d66e016f633a7`. The original 185 outcomes remain available alongside 130 simulator-backed amendments and 65 subsequent cancellations. Desktop Chrome passed the offline and retained fixtures at 1440, 1024, 768, 390 and 320 pixels after correcting a narrow layout. Manual review confirmed 80 NEXA shares at ৳128.45 followed by 20 at ৳128.50. The replacement receipt showed ৳12,846 gross, ৳12,154 buying power and the link from order 17 to 19. The HTML contains precomputed alternatives. Only local practice accepts arbitrary valid limits.

The [capacity comparison](continuous.md#working-order-capacity-and-recovery) includes four independently checked 1,023-receipt histories, a 512-order halt and a separate paired replay test. [Recovery](../architecture/continuous-risk.md#rebuilding-a-long-archive) now uses one risk process per bounded group of sealed records. New submissions still require a separate successful process exit. Late failure tests covered both rotation and the last worker before readiness.

Evidence is in `build/verification/amend.U7n6q8va/` with the final rerun in `replay/`. The certification report `build/certification/sim.nh7i6ezo/report.json` has SHA-256 `af766709266f84d3150d51f189f0a73d23f4b5530850aa4d37b45ca4a512378c`. All 30 log hashes matched. The journey, matrix and 22 result rows matched [M6-results.json](M6-results.json), including 19 VERIFIED_SIM, two LOCAL_ONLY and one HELD for REQ-SC-001. Release authorization remains false.

The final desk checks passed 95 Python tests and 14 JavaScript tests, including the real HTTP handler and streaming worker over a test transport. All 154 Go tests also passed under the race detector. Go vet and embedded ClickHouse checks passed. The final [scale diagnostic](../architecture/prototype-scale.md) in `build/scale/assessment.rtlj9432/report.json` matched all nine earlier journal, feed and ledger hashes. The separate TCP test failed because the sandbox refused the loopback bind. Standalone headless Chrome exited with signal 6. The in-page desktop Chrome check used the exact final HTML and a retained-session response fixture. The restricted host cannot demonstrate the full TCP and headless path.

Fourteen stages of `make verify` passed, including 215 script tests, 14 guard checks, 13 recovery checks and all 20 C++ tests in release and ASan/UBSan builds. The overall command failed. [STOP-LINE 2](../incidents/STOPLINE-2.md) refused actionlint, Gitleaks and Syft. Secret scanner controls and vulnerability scanning remained blocked. Grype was separately denied. [STOP-LINE 1](../incidents/STOPLINE-1.md) refused integration before service startup. See [current Docker evidence](M0-evidence.md#december-15-platform-layer-and-package-verification). The existing release archive and SBOMs were left untouched.

## Market data interruption exercise

The [Exchange walkthrough](../runbooks/dashboard.md#recover-a-stale-book) uses the [two-reader exercise](M3-evidence.md#slow-subscriber-and-file-replay). The final dashboard had 185 verified practice outcomes and SHA-256 `7e88bc7a84f9895082ea7102167ecc8e642c7c3f30b9da4055030da7c2a4f388`. This matches the file checked in desktop Chrome. The browser assertions passed at widths of 1440, 1024, 768, 390 and 320 pixels in both the standalone view and the retained-session fixture. Manual review also confirmed frozen depth at update 4, continued invalidity after late delivery of 5 and explicit recovery to the matching final book at 21. The HTML contains historical results. It never publishes a live quote.

Evidence lives under `build/verification/feed.6eSGjj2G/`. The December 15 certification report `build/certification/sim.w4w7mtzg/report.json` had SHA-256 `49b1e33465e34ad31a922a923c0dd43467303ab09ec93ea4a3dcf659f2f7a6f6`. All 30 evidence hashes and the pinned journey, matrix and result rows matched. The tally remains 19 VERIFIED_SIM, two LOCAL_ONLY and one HELD for REQ-SC-001. Release authorization remains false.

Fourteen `make verify` stages passed in `final-verify.log`. The run included 213 script tests, 14 guard checks, 13 recovery tests, all 20 C++ tests in both release and ASan/UBSan builds, 142 Go tests, 87 Python dashboard tests and 12 JavaScript tests. A separate Go race run passed all 142 tests. The linker warned that the local libc++ was built for macOS 27.2 while the target was 27.0.

Full verification failed. [STOP-LINE 2](../incidents/STOPLINE-2.md) denied actionlint, Gitleaks and Syft. The secret scanner controls and vulnerability scan remained blocked. [STOP-LINE 1](../incidents/STOPLINE-1.md) refused the separate integration target. See [Docker review](M0-evidence.md#december-15-signed-plugin-filename-and-review-kit) for the refreshed kit and checks. The optional socket test could not bind the loopback server (`EPERM`). The independent headless Chrome launch exited with signal 6. Desktop Chrome exercised the in-page assertions. An unrestricted host is still needed for the actual socket and headless checks.

## Retained trading desk

The earlier `make verify` log is `build/verification/restart.MrstHZgd/audited/final-verify.log`. Fourteen stages passed, including 203 script tests, 14 guard checks, 13 recovery checks, 20 C++ suites in release and under ASan/UBSan, 142 Go tests, 81 dashboard Python tests and 11 JavaScript tests. A separate race run passed all 142 Go tests. The build still returned failure. [STOP-LINE 2](../incidents/STOPLINE-2.md) refused actionlint, Gitleaks and Syft, leaving the secret controls and vulnerability scan blocked. [STOP-LINE 1](../incidents/STOPLINE-1.md) refused integration before startup. See [image review evidence](M0-evidence.md).

The December 15 run produced `build/certification/sim.w17xzy59/report.json` with SHA-256 `3d91817d749dec08efe27639c00b54d471bab2e7d852968a054f28d8ca68bcac`. All 30 recorded log hashes matched. The journey, matrix and 22 results matched [M6-results.json](M6-results.json). The matrix still has 19 VERIFIED_SIM, two LOCAL_ONLY and one HELD for REQ-SC-001. Release authorization is false.

The [desk recovery design](../architecture/desk-recovery.md) and [walkthrough](../runbooks/dashboard.md#keep-a-practice-session) cover the optional single-writer SIM server. Evidence for this run is in `build/verification/restart.MrstHZgd/`. Repeating the same two-instrument exercise from a fresh private store produced byte-identical `desk-walkthrough.json` summaries. The SHA-256 was `9dbafa48db336fbe7a9dcb3cdb854bd695144a6f78e8610b2c18850f45fbe4c5`.

| Confirmed operation | Cash held | Stock held | Buying power | Executions |
|---|---:|---:|---:|---:|
| Opening | ৳0 | 0 | ৳25,000 | 0 |
| NEXA buy 150 at ৳128.50 | ৳1,285 | 0 | ৳5,729 | 2 |
| ORBT sell 50 at ৳86.50 and restart | ৳1,285 | 50 | ৳5,729 | 2 |
| Halt and restart | ৳0 | 0 | ৳7,014 | 2 |
| Delayed copy of the first buy | ৳0 | 0 | ৳7,014 | 2 |

The final portfolio stayed at receipt four. The delayed buy returned the original decision at receipt two. The [controller interruption tests](../../dashboard/test_desk_crash.py) killed the desk after intent publication, after journal commit and after confirmation, for both a partial fill and a halt. Only an uncommitted intent remained pending on restart. Tests also covered contention, mismatched fixtures, metadata corruption, ambiguous writes, receipt rollback and a halt with 512 working orders. The [HTTP checks](../../dashboard/test_transport.py) used anonymous local socket pairs for dropped replies and malformed requests. These checks do not establish power-loss durability, distributed recovery or authenticated network access.

Desktop Chrome passed the [layout checks](../../dashboard/browser_check.js) at 1440, 1024, 768, 390 and 320 pixels for both the offline HTML and a replay of simulator replies from a recovered partial fill through a halt. The packaged HTML had SHA-256 `9a4f1838d67a0c41a9699bcac9d793b77e4a3193bdf2a8abcf56ab15660d79c2` and 185 verified outcomes. Manual checks also covered switching from the ORBT sell ticket back to NEXA with keyboard shortcuts, position weights and navigation from the allocation panel. A real TCP listener could not bind in this sandbox and headless Chrome exited with signal 6. Headless CI, networked interaction, physical touch and human acceptance remain unverified. [Timing results](continuous.md#retained-practice-restart) cover the local order path.

## Desk drill and session recheck

The December 15 run produced `build/certification/sim.etqqul9t/report.json` with SHA-256 `9d70df0a73204ff519e7503559c907683df199f8f5b8c86416bbc02c7df7eb41`. The 30 log hashes, matrix digest, journey hash and all 22 results were checked independently. The matrix has 19 VERIFIED_SIM, two LOCAL_ONLY and one HELD requirement, REQ-SC-001. Release remains unauthorized.

The verification logs are under `build/verification/desk.E3wajZcF/`. In `final-verify.log` the offline stages passed, including 189 script tests, 14 guard tests, 13 recovery tests and all 20 C++ suites in release and under ASan/UBSan. A separate Go race run passed all 142 checks. Module verification passed. `make verify` failed at actionlint, Gitleaks and Syft. Live secret controls and the vulnerability scan were blocked. See the [M0 recheck](M0-evidence.md#december-15-inventory-binding-and-kit-recheck).

The [dashboard](../runbooks/dashboard.md) passed 47 Python and nine JavaScript tests. Connected tests used the HTTP handler in memory and the real streaming controller. They verified two instruments with the same order number, preserved two fills through a bulk cancel and released both cash and shares. A reset rotates the practice ID independently of the reproducible opening hash. The [paired benchmark](continuous.md#connected-practice-benchmark) records the latency tradeoff.

The generated `OneMarket.html` had SHA-256 `50dd0833ac35124bf91d885f81ce472dc5afb04aec0fa6f6ef64abf72ad9a61a`. Desktop Chrome displayed the watchlist, chart, depth, order ticket and seven-step drill. A 100-share practice buy filled 80, held ৳2,569 and left ৳12,155 available. After replay, canceling 20 shares from Portfolio restored ৳14,724. The separate drill settled two trades with 130 shares, ৳21,146.50 and zero exceptions. Opening the [test document](../../dashboard/browser_check.py) in desktop Chrome returned `PASS 1440,1024,768,390,320`. This exercised the offline app in five viewport sizes, including the reference replay and theme switch.

The standalone headless Chrome and Edge processes aborted with signal 6 here. The loopback listener could not bind due to a host permission error. The networked flow, headless CI run, physical touch interaction and human acceptance remain unverified. These checks cannot clear the Docker incidents.

## Workspace and recovery recheck

The December 15 [scheduled session](continuous.md#scheduled-orders-and-worker-startup) and recovery changes passed all 30 offline suites at `build/certification/sim.f4wsk7iq/`. Report SHA-256 is `a1b4bfe6f1c2951374c3a0982388f843c3aabbb9f2b436c29c3488be44a3f449`. All suite log digests, the matrix and the combined journey hash were checked independently. The reference still has 19 VERIFIED_SIM, two LOCAL_ONLY and one HELD requirement. The scheduled admission test accounted for 96 offered instructions, 48 accepted and 48 refused. All six M6 crash points recovered. The 13 local recovery tests include competing writers and lost replies.

The local verification directory is `build/streams/verification.0SUFjdre/`. All 20 C++ suites passed in release and under ASan/UBSan. All 142 Go checks passed again under race detection. The 187 script tests and 14 guard tests passed. `make verify` failed at actionlint, Gitleaks and Syft under [STOP-LINE 2](../incidents/STOPLINE-2.md). The live scanner controls and fresh project scan could not run. The direct Grype check refused its pin as well. Service integration still requires [STOP-LINE 1](../incidents/STOPLINE-1.md) clearance.

The separate [dashboard test](../runbooks/dashboard.md) exercises the real local matching controller, the checked M6 journal and settlement evidence, simulated HTTP requests and the JavaScript in the generated file. It covers 120 tickets and 65 cancellations. The default market has 64 fully resting orders, 31 full fills, one partial and 24 rejections across independent resets. The two-level local example filled 140 shares and released the remaining 10 on cancellation. These are practice cases. The table below describes a separate reference account.

The test environment refused the loopback bind. The browser preview opened the file title but remained blank and the browser controls timed out. The generated SVG chart was checked separately. Visual and interactive browser acceptance remains pending.

## Reference run

The SIM profile uses seed `20261212`. The synthetic clock places admission after signed approval and before consent expiry. It trades on December 15 and settles on December 17 using the draft gross calendar. Those dates are fixtures. No live business date or market rule was inferred.

| Evidence | Observed |
|---|---|
| Onboarding | One case, five signed decisions, 600 simulated seconds to approval. Both tracking requests had an owner, status and times. |
| Order entry | 14 requests, 12 routed orders, one idempotent retry, one unfunded rejection |
| Exchange and feed | 51 journal records, 21 ticks, two executions for 70 units. File, ClickHouse and checkpoint replay agreed. |
| Client A | 60 shares, 41,000 BDT minor units, no holds |
| Post-trade | Two settled obligations, zero exceptions. Wash, spoofing, layering and excessive cancellation cases went to review only. |
| Disclosures | Two linked revisions. English and Bengali content matched the signed sources. |
| Journal SHA-256 | `fb0184fb43422579f38243f159d855a6ca86b5a793a4aae77183677b33563d95` |
| Combined state SHA-256 | `27338676a8d97f1bab18e03e3d143029851282282f3d789837a2cbf0bd145804` |

The [driver](../../tools/cert-harness/journey.py) compares two new sessions and the pinned reference. The alternate-seed test changes the exchange identity while preserving the client balance. The M5 follow-up checks an independently retained checkpoint for each private history. Truncating the last vault or publication record now fails the M6 checks even if the remaining prefix is valid. The standalone M5 stores still need an external checkpoint against operator rollback.

## Fault and acceptance results

- The [campaign](../../tools/cert-harness/campaign.py) killed the fault-only process before sync, after sync and after publication of the first fill group. Its second set covered the first and final snapshot marks with the broker's 64-group bound. The six surviving record offsets were 1, 1, 6, 1, 27 and 51. Every restart restored all 51 records. Journal files, snapshots, broker receipts, trade tape, settlement report, private case, issuer revisions and combined state matched the reference.
- The exchange recovery suite separately exercised 23 kills, partial writes, storage barriers and corruption. The feed campaign detected 105 of 105 loss intervals and all 13 adjacent reorders. Nine local replica and routing tests passed. These are local process and file checks. They cannot certify a second site or external service failover.
- `make certify` ran 22 offline suites after the M0 review fixes. The [matrix](../../manifests/traceability.csv) covers all 12 minimum requirements and RI-01 through RI-10. The report records 19 VERIFIED_SIM rows, two LOCAL_ONLY checks for product refusal and shared-host fencing, and one HELD release requirement. SHA-256 values for all 22 logs, the source matrix and the reference state were independently recomputed. Logs are under `build/certification/sim.l_dr9tc4/` locally.
- A clean source snapshot passed 14 C++ unit and six property suites in release and under ASan/UBSan. Go passed 86 unit and seed checks, 18 property tests, race detection and module verification. Twelve harness tests, 66 lint tests and 11 guard tests passed. Local logs are `build/m6-clean-release.log` and `build/m6-clean-asan.log`. The snapshot digest is `fb37a3a7be2baea5d641a9a1f2400fa8eb886d18141fa04a4d4f54bfbfe5f63f`. These results cover the 416-file source snapshot before later concurrent broker and image-screening edits and this final evidence note.
- The first sanitizer pass used a continuity binary built before its new OPEN operation and test arrived. The clean build compiled matching sources and passed the continuity suite. The Make ceiling regression now checks the implemented journey and certification recipes in place of its former expectation of a stub. All forbidden-environment checks remain.

### Docker remediation recheck

The December 15 follow-up added a Grafana plugin suite. All 29 offline suites completed in `build/certification/sim.5m1p8xvg/`. The SHA-256 of `report.json` is `7bce0a056cdf41a4291ecd6219a0afd1f1243102550e508a8d27133cf2f9068e`. All 29 suite logs matched the recorded digests. The journey hash, traceability matrix hash and 22 row results matched the checked-in reference. Nine plugin tests use synthetic verifier and scan responses. No signed plugin or running service was assessed. REQ-SC-001 is still held.

Earlier on 2026-12-15 the [offline harness](../../tools/cert-harness/matrix.py) completed 28 suites. New coverage includes native scanner quarantine, replacement recipes, archive and SBOM publication, and the portable review kit. The run at `build/certification/sim.o_8lzigy/report.json` has SHA-256 `b4d994f80578c794b7387b31ed33ea031ba1fd72aa303661608fc021dd047458`. All 28 log hashes and the matrix hash were recomputed. The journey hash and all 22 row results matched the earlier reference. Nineteen rows remain VERIFIED_SIM, two LOCAL_ONLY and one HELD for REQ-SC-001. The service and scanner fixtures give no live clearance. See the [December 15 recheck](M0-evidence.md#docker-remediation-recheck) for the remaining gates.

On December 14 the additional image review and four-service control suites brought the local run to 24 suites. All 24 log hashes in `build/certification/sim.h7669vab/report.json` were recomputed. Report SHA-256 was `7e30e2fd706e6df37cdf351c1625c4420deb9f1bae46eabcec78d9f77a725276`. The journey, matrix and 22 row results match the earlier checked-in report. Nineteen results cover the simulator, two are local only and REQ-SC-001 remains held. The new tests used synthetic registry and CLI responses. No replacement container was started.

### Follow-up on the committed foundation

The run on the working tree based on `ba11e54` retained the reference seed, both hashes and the six crash results above. All 20 C++ suites, 105 Go unit tests, 18 property tests and three fuzz seed suites passed. The [continuous session checks](continuous.md) verified settlement replay and an 8,704-request rollover workload. Inventory validation checked 295 task records. The image, Kafka and PostgreSQL control suites ran locally with fixtures. The harness now checks the log and input hashes before publishing the report and verifies both fresh session states against the observed witness and golden state. They give no evidence of a successful service startup.

[Foundation verification](M0-evidence.md) includes the updated native scanner and local Git checks. The [new image candidates](../architecture/image-remediation.md#december-14-candidate-results) passed severity screening on both architectures. Other service matches and [STOP-LINE 2](../incidents/STOPLINE-2.md) keep the release gate closed. The timing table below describes the original full benchmark. The recheck used one-second load profiles.

The two certification reruns agreed on the journey, six crash recoveries and 22 traceability results. Their short steady-book profiles at 200,000 offers/s recorded p99.9 scheduled responses of 444.4 µs and 18,612.2 µs. Both exceeded the 150 µs objective. Neither refused a steady-profile request. The values are from `build/certification/sim.lcs8_s5q/load.log` and `build/certification/sim.l_dr9tc4/load.log`. The laptop was shared, and the first run overlapped registry scans. Timing is informational in this profile. Passing the suite establishes accounting and replay, with latency qualification still open. See [matching engine strategy](../architecture/matching-strategy.md).

### Earlier workspace rerun before the first Git commit

After concurrent broker edits compiled, the expanded `make certify` passed with all 20 C++ tests, 95 Go unit tests, 18 Go property tests and three fuzz seed suites. The new continuous portfolio fixtures initially used directories that failed the private archive check. With dedicated private archives, the tests passed. A separate live run passed race detection, 80 lint tests and 11 guard tests. See `build/m6-certify-extended.log` and `build/m6-extended-verification.log`. Seed 42 reproduced its own journal and state in two runs with the same final economics and different event identities.

The continuous settlement changes that arrived during certification received a separate check. The settlement package passed under race detection and both instruments reconciled identically after restart in `build/m6-continuous-settlement.log`. These extra checks are outside the saved suite counts.

The local scanner initially mistook the SHA-256 of the access log for a credential. The report now names the file and digest explicitly. The native scanner and all seven scanner tests passed without any rule change. At this earlier checkpoint there was no project history for a history scan. The per-suite logs and raw samples remain local under `build/`.

## Local performance

The [full report](M6-benchmark.json) contains the command schedule, timing quantiles, compiler flags, host observations, hashes and overload counts. The run used the Apple M2 development laptop on a shared scheduler. The probe reported the architecture and eight logical CPUs. Some hardware fields were unavailable to the process and are marked unknown. No CPU isolation or controlled power state is claimed. The results apply to the binaries at measurement time. They do not establish production capacity.

Eight five-second book profiles offered 8,000,000 commands. There were 7,620,000 dispatched outcomes and 380,000 explicit queue refusals, all in the intended overload profile. No offers went unaccounted for. All four persistence policies produced identical durable evidence. Median sync-inclusive persistence time for 256 commands was 1,417 ms at one group and 64 ms at the 64-group bound.

| Local profile | Offered/s | Completed/s | p50 µs | p99 µs | p99.9 µs |
|---|---:|---:|---:|---:|---:|
| Steady book | 200,000 | 200,000 | 0.13 | 32.00 | 1,212.42 |
| Saturated hot queue | 200,000 | 124,000 | 10.56 | 6,553.60 | 26,738.69 |
| OMS including risk worker startup | 20,000 | 20,000 | 25.17 | 10,058.83 | 10,100.04 |
| OMS after one setup order | 20,000 | 20,000 | 24.17 | 150.92 | 271.88 |
| Opening waves of 50 | 20,000 | 20,000 | 747.54 | 8,543.54 | 8,944.83 |
| Feed processing | 20,000 | 20,000 | 8.83 | 46.33 | 136.54 |
| Checkpoint plus seven ticks | 2,000 | 2,000 | 75.38 | 250.25 | 906.79 |

Timing starts at the scheduled arrival. The cold OMS p99 exceeded the 250 µs objective. The separate warm run measured one 8.1 ms setup order outside its subsequent 2,000 scheduled arrivals and met the p99 objective. The feed met its p99 objective. The steady book missed the p99.9 objective. Six book profiles missed at least one response objective. Keep cold starts and opening bursts visible when evaluating changes. The rejection, retry and outage probes each accounted for 2,000 decisions with zero, one and zero new orders respectively.

## Review boundary

The SIM suite has no release authority. [STOP-LINE 1](../incidents/STOPLINE-1.md) blocked `make test-integration` before Compose startup. No Docker image clearance, full release SBOM, provenance, external vendor approval or remote CI result is claimed. The checkout has no configured remote. Vendor acceptance under U-002, cross-site recovery under U-004, external depository integration under U-005 and real data handling under U-010 remain open. The ledger preserves engineering review and human gates.
