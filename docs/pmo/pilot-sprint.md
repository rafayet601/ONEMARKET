# OneMarket pilot verification sprint

21 December 2026 · SIM only · SYNTHETIC_REFERENCE

**Goal** — Prove that one fresh Linux build can serve the simulated desk,
recover a watchlist after a disconnect and restore settlement history after
both interruptions. Keep the six results together and recheck them before
review. The [operator guide](../runbooks/pilot-evidence.md) gives the exact
commands.

| Checkpoint | Owner | Evidence needed to advance | Current result |
|---|---|---|---|
| 1. Local regression | Lead and QA | Offline suite, deterministic replay, crash recovery and dashboard tests pass | [31 suites, 225 Python and 76 JavaScript tests passed](../certification/M6-evidence.md#december-21-verification) |
| 2. Linux setup | Platform | Fresh source tree, pinned dependencies, bootstrap and pilot preflight succeed on Linux x86-64 | [Launcher verified offline](#private-linux-handoff), Linux host unavailable |
| 3. Pilot run | Platform and post-trade | All six rows below pass in the same run with unchanged logs and pages | Blocked, 0/6 verified on macOS |
| 4. Evidence review | Independent QA | Reopen that run with `make pilot-checkpoint`, match its digest and retain the logs privately | Awaiting a complete run |
| 5. Desk rehearsal | Product and QA | Record gap, disconnect, recovery and reset observations on the synthetic watchlist | [Reference values checked](../partnerships/broker-pilot.md#private-rehearsal-checklist), reviewer observation pending |
| 6. Performance | OMS | Compare the same workload before and after, rerun risk, property and race checks | [All 12 warm runs met the p99 target. All 12 cold runs missed it.](../certification/M2-evidence.md#december-20-paired-recheck) |
| 7. Release review | Security and human reviewers | Both holds cleared by humans, full verification and isolated integration pass | Held |

## Six pilot results

| Stage | Required observation | Latest rehearsal |
|---|---|---|
| API loopback | Run every listener test through a real IPv4 socket | Bind denied |
| Practice loopback | Confirm the connected desk test exercised HTTP, with no skipped tests | Bind denied |
| Offline browser | Pass all four UI cases at five widths in headless Chrome or Chromium | Chrome exited on signal 6 |
| Markets loopback | Pass every transport test, including both real listeners | Bind denied and pinned wheel missing |
| Markets browser | Show stale data at 241, resume once and match totals at 242 | Missing `websockets==17.4` |
| Linux recovery | After both interrupted writes, verify historical balances and final hashes against retained M4 evidence | Requires Linux. Both [saved macOS trials](../certification/M4-evidence.md#december-20-restart-drills) passed the stricter recheck |

## Private Linux handoff

From a full checkout, run `ONEMARKET_ENV=SIM make pilot-kit`. The command
prints the private archive path and digest. The December 20 archive had SHA-256
`72f5de1634c67f92b567d23b2b3c7ff2e79ddab9e95698f76181b8bcb6ac1621`.
Verify the digest for your specific build before extracting into an empty
private directory. A source change can change the digest.
Read `START-HERE.md` and follow the [Linux setup guide](../runbooks/pilot-evidence.md#run-the-private-linux-kit).
From the extracted root on the approved host run

```bash
ONEMARKET_ENV=SIM bash tools/scripts/pilot_linux.sh
```

The launcher checks the 372 input hashes, reopens the single fresh run and
requires the report digest to match the summary exactly once. The launcher
tests use simulated commands. Docker is optional for the pilot.
Bootstrap includes the host check and warns
when the engine is unavailable. Use the full checkout for Compose and
release checks.

The nine Go programs cross-compiled for Linux x86-64. The C++ build, browser
and six-stage run on Linux are still pending. See
`build/verification/cross.eCWyvT7c/go-linux.log` and the macOS preflight in
`build/verification/preflight.jwHQjcPz/preflight.log`.

## Latest macOS rehearsal

The named checkpoint for `build/pilot/run.6ntkddd2` rejected the incomplete
run. All six log hashes and three page hashes matched. Collection and
recheck used `MARKETS_PYTHON=python3.11`. See `pilot-summary.md` and
`checkpoint.log` under `build/verification/parallel.7Ql58JPr/`. The
independent offline desk check in `build/verification/deskqa.kWpFy3x6/`
reached update 720 through both replay paths with the same five symbols
and 4,961,260 shares. A real WebSocket reconnect and a human desk
observation remain outstanding.

## Previous macOS rehearsal

The rehearsal log directory is `build/verification/sprint.gziDiT4j/`.
See `pilot-summary.md` and `pilot-checkpoint.log`. The checkpoint
correctly rejected `rehearsal/build/pilot/run.ymq2b0_n/report.json`.
All six log hashes and three page hashes matched. Keep this failed
run separate from the next Linux collection.

The [current image review kit](../certification/M0-evidence.md#december-20-review-kit)
serves a separate review. Keep both kits and local logs private.

## Separate decisions

- Keep [STOP-LINE 1](../incidents/STOPLINE-1.md) and
  [STOP-LINE 2](../incidents/STOPLINE-2.md) open pending the
  [image review](../runbooks/image-review-kit.md). All 23 fresh scan
  reports and human clearance are required before integration.
- Keep demos synthetic. An external pilot needs a sponsor, written data
  rights and applicable approvals. No stakeholder decisions, outreach,
  deployment or real connectivity are part of this sprint.
- Recheck scheduled tail latency under dedicated load before a capacity
  claim. Local benchmarks measure only the workloads named in their reports.
