# M1 exchange simulator review · 2026-12-13

**Offline simulator ready for review.** [STOP-LINE 1](../incidents/STOPLINE-1.md) blocks the container stack and release. M1 received authorization to proceed. ADR acceptance, engineering reviews and the M2 checkpoint are still pending.

## December 20 segment recovery

The [journal](../architecture/journal-groups.md) now checks the close result
on each writable numbered segment. The [fault test](../../tests/chaos/simulator.py)
injects an error just after closing a rolled segment and again after closing
the final segment. Neither failure may return a result or success statistics.
The durable watermark survives. Resume and replay must match the reference
bytes without repeating the completed work.

Release and ASan/UBSan `exchange_recovery` passed on macOS, including 27
process kills. The release property model and sanitizer book unit tests
passed. The [scale assessment](../architecture/prototype-scale.md) matched
the journal, feed and ledger pins in three runs each at 8, 64 and 256
requests. See `build/scale/assessment._2yzyhfb/report.json`.
The [book comparison](../architecture/tail-latency.md) now records compiler
metadata per executable and identifies missing baseline metadata explicitly.
No performance gain is inferred from the code change alone.

## Reproduction

From the project root run the following with the repository toolchain. Go 1.25 or newer is required.

```bash
make bootstrap build test-unit test-property gen-contracts seed-synthetic run-sim lint
go test -race -count=1 ./...
bash tools/scripts/build.sh asan-ubsan
ctest --preset asan-ubsan
```

The [runbook](../runbooks/exchange-sim.md) explains custom sessions and journal recovery. The [fixture](../../tests/fixtures/sim/session.json) and [golden report](../../tests/fixtures/sim/expected.json) use seed 20261212. Each run produced 38 records, 16 outcomes and five executions. The quantity identity is 390 submitted = 60 resting + 50 canceled + 2 × 140 traded.

| Digest | SHA-256 |
|---|---|
| Journal chain | `ac142724a2001cf563a9b89edbf376aedcf6c7deb996be8f3c1a369a85afd605` |
| Final state | `ed06af386d3ff6b99f1c3ea0ed4d59431e6870c93d807c1e7bd8ef6667ba8f04` |

## Checks and limits

The final offline run passed 9 C++ unit and 5 property suites in release and under ASan/UBSan, 49 Go unit and 11 property tests, the Go race run, 59 lint self-tests and 11 guard tests. See `build/m1-offline.log` locally.

- [Reference comparison](../../tests/property/order_book_properties.cpp) covers 20 seeds × 500 commands plus retries. It checks executions, price-time priority, live orders and quantity conservation against a linear scan.
- [Disk and crash tests](../../tests/chaos/simulator.py) independently decode binary records, verify CRC-32C, sequence and hash, compare three complete runs byte for byte and exercise 4 KiB and 64 KiB segments. They cover 13 process kills, three partial group boundaries, a torn write, invalid snapshots with recomputed checksums, deletion, corruption, exclusive locking and forbidden environments. These tests do not simulate power loss or distributed fencing.
- [Schema tests](../../tools/schemactl/fixture_test.go) independently validate all 21 golden outputs in Go. The shared contracts contain four schemas, five valid samples and 39 invalid samples. The C++ and Go libraries exercise the date, time and 64 KiB boundary vectors.
- The output is a synthetic single-instrument reference. No performance claims, production interfaces or live rule approvals. The adapter is disabled pending U-001.

## M0 follow-up

Local lint, ADR format and index checks, environment refusals and supply-chain controls were exercised. The initial full verification caught an outdated count of canonical ID samples. The corrected test derives IDs for all six examples. Gitleaks detected no working-tree leaks and its seven Docker tests passed on the initial scan. Git history checks have no baseline. No remote CI run or signed provenance exists.

The initial SBOM identified GO-2026-5970 and GO-2026-6629 in x/text v0.14.0. The module was upgraded to v0.41.0 and checksums verified. After restarting Docker Desktop, the rebuilt project SBOM included v0.41.0. Its offline Grype rescan returned zero matches using the 2026-12-13 06:22 UTC database (`build/m1-rescan/sbom.json`). The separate registry image scan is incomplete. The registry scan ran out of local disk during ClickHouse analysis. The partial image findings alone block release. The local simulator uses no service images. Review [incident 1](../incidents/STOPLINE-1.md) and the [threat-model updates](../threat-model/threat-model.md) before enabling integration.
