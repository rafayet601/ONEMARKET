# Collect SIM pilot and Linux recovery evidence

**SYNTHETIC_REFERENCE · SIM only.** This local diagnostic grants no pilot,
release, deployment or network authorization. All existing reviews and holds
remain in effect.

## Run the private Linux kit

From the full checkout, run `ONEMARKET_ENV=SIM make pilot-kit`. Keep the
printed SHA-256 with the source revision. The command creates a private
`build/pilot-kits/kit.*/OneMarket-Linux-Pilot.tar.gz` for each invocation.
Compare the archive with its recorded digest before extraction. For the
[sprint archive](../pmo/pilot-sprint.md#private-linux-handoff), use the digest
on the board. A changed source or guide can change the archive digest.

Extract into a fresh private directory on a Linux x86-64 host with local
storage, Python 3.12 and venv, GCC and G++ 14, Go 1.25+,
Node with Fetch and TAP, Chrome or Chromium and loopback listeners.
Follow `START-HERE.md`. From that directory run

```bash
ONEMARKET_ENV=SIM bash tools/scripts/pilot_linux.sh
```

The [launcher](../../tools/scripts/pilot_linux.sh) installs the pinned
Python dependencies in the extracted tree, downloads and verifies Go
modules, and runs the checks below. It requires a new build directory
and rechecks the only report produced by that run. It requires exactly
one matching report digest in the local summary. Preserve failed runs
separately. The full checkout uses the individual commands below.

## Prepare a full checkout

Use a fresh source tree on disposable local Linux x86-64 storage. Check
the [build requirements](local-dev.md), install the [pinned history
wheel](market-data.md#embedded-clickhouse) and prepare the [Markets Python
environment](markets.md#optional-websocket-exercise). Use Node with Fetch
and the TAP test reporter, Chrome or Chromium, and a host that allows
ephemeral IPv4 loopback listeners. Stop manual demos before running tests.

From the repository root, use the same shell and interpreter throughout.
If the default Python already has the pinned Markets dependency, omit
the `export MARKETS_PYTHON` line.

```sh
export ONEMARKET_ENV=SIM
export MARKETS_PYTHON="$viewer_python"
make bootstrap
make pilot-preflight
```

Preflight reports each blocker it detects in one pass. It checks the
Linux architecture and filesystem tools, ClickHouse package metadata,
the Markets Python dependency and Node. It starts a headless browser
with a temporary profile and checks that JavaScript ran on a local page.
It also briefly listens on an ephemeral IPv4 loopback port. The full run
exercises the actual database, browser interactions and transport.

## Collect the six results

Run `make pilot-evidence`. Make builds the dashboard once.
The runner then executes the individual commands behind `test-pilot` and
`test-linux-recovery` sequentially against those files. A failed check leaves
the remaining checks enabled. On other operating systems the Linux drill
will fail, even if local browser and loopback checks pass.

| Stage | Evidence required in addition to exit code zero |
|---|---|
| API loopback | All declared tests pass, including the real IPv4 listener tests |
| Practice loopback | All TAP cases pass, with one explicit HTTP loopback confirmation from the connected desk and no skips or TODOs |
| Offline browser | All five widths for trading, retained state, Markets and the API explorer in headless Chrome or Chromium |
| Markets loopback | All transport cases pass, including the developer HTTP and WebSocket listeners |
| Markets browser | WebSocket stale state at 241 and verified resumption with equal totals at 242 |
| Linux recovery | Both interruption reports and matching verification lines, with historical balances and final hashes checked again against the M4 baseline |

The collector matches the unittest names and passing summaries against
the source modules. The practice confirmation must belong to the connected
desk test. An incomplete browser verdict cannot accompany a pass. If the
desktop review succeeds separately, keep that result with the offline
evidence. It cannot replace any of these six stages.

Each invocation prints a fresh `build/pilot/run.*/report.json` path. Inspect
`complete`, each stage's exit code, verification result and log SHA-256, and
the dashboard page hashes. The runner exits nonzero for incomplete evidence,
including changes to logs or pages during collection. A failed prerequisite
build or interruption can leave no report. Never reuse an earlier report in
its place. Read the adjacent logs locally for diagnostics. Preserve the
private run directory when comparing retries. Digests detect changes against
the recorded values and provide no independent signature or host attestation.

## Recheck the selected run

Record the report digest separately with the source snapshot identifier.
On the same Linux host, before rebuilding, replace `ID` with the exact
suffix from this invocation. Keep the original `MARKETS_PYTHON` setting.

```sh
sha256sum build/pilot/run.ID/report.json
make pilot-checkpoint PILOT_RUN=build/pilot/run.ID
```

Require exit zero, a matching digest and **COMPLETE (6/6 SIM stages
verified)**. The recheck reads only the named report, the six logs, the
current dashboard pages and the sources and fixtures used by the result
checks. It never chooses an earlier success or executes saved commands.
It revalidates historical evidence. Run a fresh collection after a source,
dependency or host change.

Linux CI starts with no `build/pilot` directory, installs the pinned
Markets dependency and runs the collector once after the dashboard suite.
Successful collection must yield exactly one run. CI reopens that run
with `make pilot-checkpoint` and requires exactly one matching SHA-256
in the job summary. The step fails on stale, incomplete, ambiguous or
changed evidence. The summary omits raw logs and private receipts.
Use a retained local run for an independent file review.
