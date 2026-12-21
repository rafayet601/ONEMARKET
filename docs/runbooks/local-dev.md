# Local development

## Set up

Needed: CMake 3.28+, Ninja, Go 1.25+, Python 3.9+ with PyYAML, and a C++23 compiler with `<expected>` (gcc 13+, Homebrew LLVM on macOS, or clang 19+ with libstdc++). Docker is optional for building and testing. The first Go build downloads two modules.

```bash
test -e .env.local || (umask 077 && cp -n .env.example .env.local)
make bootstrap
```

`make bootstrap` checks versions and installs nothing.

### Check local Docker

On macOS, double-click [Docker Setup.command](../../Docker%20Setup.command)
in Finder to start Docker Desktop if needed and check OneMarket's local
configuration. For a read-only check from the project directory run
`make docker-check`. Starting Docker Desktop can change the active
context, so the launcher checks the endpoint again after startup.
Neither path changes socket permissions or launches the OneMarket stack.

**If Docker Desktop storage reports an open, deleted `Docker.raw`, keep
Docker and the Mac running.** macOS can [reclaim the disk after the last
open reference closes](https://developer.apple.com/library/archive/documentation/System/Conceptual/ManPages_iPhoneOS/man2/unlink.2.html).
The launcher disables automatic startup when it detects this condition
or cannot inspect open files. An engine that still responds can help
with recovery. In a Terminal with access to the local engine, use
`docker ps -a`, `docker volume ls` and `docker image ls` to identify
what needs saving. Keep the listing private. Follow Docker's
[backup guide](https://docs.docker.com/desktop/settings-and-maintenance/backup-and-restore/)
for the running engine. Save needed volume data separately and verify
the backups on other storage before closing the VM. The stopped-VM copy
procedure requires a disk file that still exists.

Look for four successful lines covering the Docker CLI, Compose, the
configuration including observability, and the local engine and container
listing. The current configuration has seven pinned services, eight
distinct ports on 127.0.0.1 and five read-only configuration files.
The check reads resolved settings in memory without printing credentials.
It rejects conflicting published ports, missing or writable configuration
mounts and invalid ClickHouse or object store settings before the launcher
tries to start Desktop. It does not reserve ports or probe for unrelated
processes already using them. Check for any storage warnings as well.
Bootstrap keeps Docker optional for offline simulator builds.

If the engine reports access denied, run the same check in your normal
Terminal. If it succeeds there, that terminal has access while the
restricted session does not. If both fail, check that Docker Desktop
reports a running engine and inspect `docker context ls`. The local
endpoint must use a Unix socket. Keep the socket private.

The [image reviews](image-review-kit.md) still apply after a successful
host check. The scanner and integration preflight require at least 4 GiB
free on the workspace volume. Use a sufficiently provisioned host and
retain the earlier evidence.

The [trading workspace](dashboard.md) and `make verify` also need the [embedded ClickHouse wheel](market-data.md#embedded-clickhouse) and a recent Node.js with its built-in test runner and Fetch API. Browser acceptance in CI requires Chrome or Chromium and permission to bind the loopback interface.

Apple clang does not work: its SDK libc++ has no `<expected>`. The build finds Homebrew LLVM by itself.

| Override | Effect |
|---|---|
| `CXX`, `CC` | use this compiler. Use a fresh build directory after changing it. Preserve scan evidence. |
| `ONEMARKET_LLVM_ROOT` | LLVM prefix on macOS when it is not in a standard Homebrew location |
| `GO` | use this Go. Otherwise `/opt/homebrew/bin/go`, then `PATH`. Versions below 1.25 are refused. |

## Make targets

| Target | Does |
|---|---|
| `bootstrap` | checks the toolchain and `ONEMARKET_ENV` |
| `docker-check` | verify the local Docker CLI, Compose, Engine access and static service configuration without starting services |
| `build` | C++ `release` preset and all Go packages |
| `test-unit` | CTest label `unit`, and Go tests not named `TestProperty*` |
| `test-property` | CTest label `property`, and Go tests named `TestProperty*` |
| `lint` | lint self-tests, environment check, float ban, pin check, inventory and task evidence, ADR rules, guard hook tests, gofmt, go vet |
| `gen-contracts` | `schemactl check`, then `gen_vectors.py --check`, which compares the test vectors, sample manifest and values quoted in the ADRs with their generator |
| `review-kit` | builds the [local review archive](image-review-kit.md) and prints its SHA-256 |
| `review-images` | [independent registry review](../architecture/image-remediation.md#third-review-round) with trusted Cosign and Trivy |
| `test-integration` | blocked by both STOP-LINE records |
| `sbom` | packages the build and writes `build/sbom/onemarket.cdx.json`. Needs Docker. |
| `verify` | bootstrap, lint, contracts, tests, sanitizers, actionlint, secret scan and live controls, SBOM, vulnerability scan, then a summary. Needs Docker and network access. |
| `down` | stops OneMarket containers. `DOWN_VOLUMES=1` also deletes their data. |
| `seed-synthetic` | generates a synthetic duplicate execution, compares every byte with the golden file and writes `build/fixtures/duplicate-execution.json` |
| `run-sim` | [run and replay the synthetic exchange](exchange-sim.md) |
| `run-oms` | [route a synthetic broker batch and verify recovery](../certification/M2-evidence.md) |
| `run-feed` | [capture and verify synthetic market data](market-data.md) |
| `test-history` | [test embedded ClickHouse history](market-data.md#embedded-clickhouse), requires the pinned optional wheel |
| `run-posttrade` | [verify the synthetic settlement ledger and surveillance cases](posttrade.md) |
| `run-access` | [replay synthetic onboarding and publish bilingual issuer revisions](access-disclosure.md) |
| `assess-scale` | [measure offline book latency and batch costs](../architecture/prototype-scale.md) and check all nine baseline hashes |
| `run-multi` | [verify four instrument journals and standby takeover](load-and-recovery.md) |
| `run-continuous` | [carry live orders across waves, recover, reconcile shared collateral and settle two instruments](../architecture/continuous-risk.md) |
| `test-recovery` | [inject faults and verify stale writers are fenced](../architecture/replica-drill.md) |
| `bench-local` | [measure open-loop traffic and durable batch costs](load-and-recovery.md) |
| `run-mvp` | [repeat the complete SIM journey](mvp.md), including embedded ClickHouse |
| `dashboard`, `dashboard-local` | build the [offline workspace](dashboard.md) or run a single-user practice portfolio on loopback |
| `dashboard-retained` | run [saved practice](dashboard.md#keep-a-practice-session) and replay the private local archive before accepting orders |
| `api-explorer`, `api-kit` | build the [developer explorer](developer-api.md) or both offline viewers, a standalone Python demo, the SDK and checksums in a ZIP |
| `api-sdk`, `api-recovery` | page through the SIM recording or exercise a missed trade and duplicate delivery |
| `api-watchlist` | [checkpoint, retry and resume](developer-api.md#restart-a-watchlist) the five-symbol tape with a fresh local reader at each step |
| `bench-api` | time the in-process quote, candle and update queries and check the reply digests |
| `test-api-loopback` | test simultaneous clients and HTTP listener replacement on ephemeral IPv4 loopback ports |
| `api-local`, `api-keyed` | serve read-only SIM requests on IPv4 loopback port 8767 with anonymous or [temporary key access](developer-api.md#try-a-temporary-sim-key) |
| `test-api`, `test-dashboard` | build the kit and run focused API checks or the full dashboard suite without a network listener |
| `test-browser-offline` | check packaged pages in Chrome at five widths without a listener |
| `test-markets-browser` | [verify a browser reconnect](markets.md#optional-websocket-exercise) over an actual loopback WebSocket |
| `test-pilot` | run the API, practice, browser and Markets listener checks in SIM. Use `make -k test-pilot` to report independent failures together |
| `pilot-kit` | build the [private Linux pilot archive](pilot-evidence.md#run-the-private-linux-kit) and print its SHA-256 |
| `pilot-preflight`, `pilot-evidence`, `pilot-checkpoint` | [check Linux prerequisites, collect six SIM results and recheck one named run](pilot-evidence.md) |
| `test-linux-recovery` | [interrupt and recover two full receipt histories](posttrade.md#verify-process-recovery-on-linux) on Linux |
| `test-loopback`, `test-browser` | exercise the connected flow over HTTP, then check offline interactions and layout at five viewport widths |
| `bench-dashboard` | compare scheduled practice tickets, reset, retry and recovery in both controller modes |
| `test-crash` | six end-to-end journal recovery cases in SIM |
| `test-cert`, `traceability` | SIM acceptance tests and static matrix checks |
| `certify` | run the offline SIM fixture suites and produce the evidence matrix |

The release build stages Go tools in a private directory under `build/`. An unsuccessful compilation keeps the previously installed tools. Each validated executable replaces its old path atomically, so an existing SDK reader can finish while a new reader opens the replacement. A forced interruption during publication can leave a mixture of complete versions. Rerun `make build` before relying on the set. Service binaries in `build/go` are separate.

### Reading verification results

- `NOT_IMPLEMENTED (M<n>)` always exits non-zero. So does `make verify` while any of its steps is unimplemented.
- `SKIPPED` means the requested operation did not run. Integration checks image clearance, disk space and the local endpoint before probing the daemon. A hold or failed prerequisite stops integration with a nonzero exit. If a later daemon probe fails, integration can report a skip. `down` skips when Docker is unreachable.

- `adr-history: SKIPPED` means there is no commit to compare with, or the clone is shallow. The format, numbering and index checks still ran.
- `adr-history: ok` says what was compared and how many ADRs were Accepted there. With 0 Accepted, the check protected nothing yet.

Every target refuses to run unless `ONEMARKET_ENV` is `DEV` or `SIM`. That includes `down`, because `DOWN_VOLUMES=1` deletes data and a wrong environment is a reason to stop and look. To stop the containers without fixing the setting:

```bash
docker compose -p onemarket -f deploy/docker-compose.yml --profile observability down
```

Three checks have no Make target of their own:

```bash
bash tools/scripts/build.sh asan-ubsan && ctest --preset asan-ubsan
bash tools/scripts/secret_scan.sh
bash tools/scripts/vuln_scan.sh    # use a dedicated scanner host with ample free space after make sbom
```

The registry scanner may unpack several gigabytes of image data. On a low-space workstation use the offline checks in the [M1 report](../certification/M1-evidence.md). They do not clear the release gate.

## Services

**[STOP-LINE 1](../incidents/STOPLINE-1.md) is open. Do not start the Compose services.** Use `make run-sim` offline. The addresses below describe the configured stack for review.

| Service | Address | Login |
|---|---|---|
| PostgreSQL | `localhost:5432` | `onemarket` / `onemarket` |
| Kafka | `localhost:9092` | none |
| ClickHouse | `http://localhost:8123` | `onemarket` / `onemarket` |
| Object store (S3 API) | `http://localhost:9000` | `onemarket` / `onemarket` |

For metrics, add `--profile observability` before `up` and name `otel-collector prometheus grafana`. Send OTLP to `localhost:4317` or `:4318`, then open Grafana at `http://localhost:3000` or Prometheus at `http://localhost:9090`. Traces and logs only reach the collector's own output.

- Running `docker compose` directly skips the `ONEMARKET_ENV` check.
- Services run as non-root with no Linux capabilities.
- Every port binds to 127.0.0.1. If one is taken, set the matching `*_PORT` variable from `deploy/docker-compose.yml` in `.env.local`.
- Kafka does not create topics automatically.
- Preserve existing data volumes. The proposed images use fresh named volumes. See [image remediation](../architecture/image-remediation.md) for the entrypoint and permission changes.
- [STOP-LINE 2](../incidents/STOPLINE-2.md) blocks the four current Docker tool images. The offline SIM suite and Compose configuration validation remain available. After clearance, `make test-integration` checks an acknowledged Kafka message and a PostgreSQL commit across restart in separate disposable projects. A third project verifies ClickHouse reads and writes, signed S3 requests, access denials, the Grafana plugin signature and a Prometheus query. The [Grafana review base](../../deploy/grafana/README.md) cannot pass launch review.
- The core services are capped at about 2 GiB in total, and the observability profile adds up to 0.9 GiB. If a service exits with code 137, give Docker more memory.
- The collector image has no shell, so it has no container healthcheck. Check `up{job="otel-collector"}` in Prometheus.

## Adding code

- **C++:** add targets in that component's `cpp/<component>/CMakeLists.txt`. Link `onemarket_options` for the compile policy and register tests with `onemarket_add_test`.
- **Go:** one module, `onemarket`, at the root. Name property tests `TestProperty*`.
- **Integration tests:** Go tests in `tests/integration` with the build tag `integration`.

## Check the baseline inventory

Run `python3 tools/scripts/gen_backlog.py --check` for the read-only inventory check used by lint and offline certification. It compares the [inventory](../architecture/baseline-inventory.md) and [context map](../architecture/context-map.md) and verifies gate owners, references, task defaults and paths cited by the live ledger. The [generated backlog](../../manifests/backlog.yaml) holds initial states. Consult [status.json](../../manifests/status.json) for current work.

After a human changes the program or stakeholder register, review the affected plan entries and run `python3 tools/scripts/gen_backlog.py` to regenerate. It preserves existing task records and refuses to drop recorded task IDs. Compare the diff and rerun the read-only check. A newly blocked existing record needs explicit reconciliation in the ledger. A cleared gate cannot approve a task automatically.

## When the float lint fails

It denies every float type, literal and floating-point math function in `cpp/`, `go/`, `contracts/`, `db/`, `config/`, `tests/` and `tools/`, whatever the file is called. `math.Sqrt` and `std::sqrt` are findings even without a float in sight; `math.MaxInt64` is not. Use integer minor units or ticks.

A value that is not booked, such as a benchmark percentile, can be listed in `tools/scripts/float_allowlist.json` with a reason and the name of the person or role that reviewed it. Copy the token exactly as the lint prints it. Paths and expressions that name booked values are refused.

In Python, `folder / name` looks like a division. The lint recognizes a path when one side is text, `str(...)`, `Path(...)` or an f-string. Otherwise write `folder / str(name)`, or list the expression.

Three samples in `contracts/events/samples/` exist to prove floats are rejected. They are named in `FLOAT_SAMPLES` in `tools/scripts/lint_no_float.py`, and the lint fails if one of them loses its float. To add another, list it there and in the sample manifest as rejected by the `lexical` layer.

The lint cannot see SQL inside Go or C++ strings, or Go's `encoding/json` decoding a number into `any`, which produces a `float64`. Decode into typed structs. In Python files it also rejects `/`, `float`, and imports of `random`, `numpy`, `decimal`, `math`, `cmath` and `statistics`, but not `json` decoding `1.5`. In shell scripts it finds `awk`, `bc`, `dc` and `%f` formats, but not programs inside strings.

## Scanner quarantine

Leave `ONEMARKET_GITLEAKS_BIN` and `ONEMARKET_GRYPE_ARCHIVE` unset. The earlier native executables are quarantined under STOP-LINE 2. A hash of an affected binary cannot establish security. The four old Docker tool digests and their known platform manifests are also blocked.

Run `make review-kit` locally to prepare [independent screening](image-review-kit.md). The kit includes the proposals and offline controls. It does not contain private settings, project history, incident clearance files or build results. After independent review and promotion of replacement pins, use `make verify`. Review the full scan as described in [image remediation](../architecture/image-remediation.md#full-validation) before seeking both owner decisions.
