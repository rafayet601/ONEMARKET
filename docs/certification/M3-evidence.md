# M3 synthetic market data review

2026-12-20 · SYNTHETIC_REFERENCE · Offline engineering review pending

## December 20 stream recovery

The visible Edge run of the [offline review](M6-evidence.md#december-20-milestone-recheck)
passed the disconnect drill at all five widths. The replay froze at 240,
ignored the repeated update and advanced once to 241. The test also
restarted while verification was in progress. On the socket path, tape
generation now runs off the event loop and must finish before binding.
The 16 offline transport checks passed on Python 3.11. The two listener
cases require a separate run with TCP access.

The [offline disconnect drill](../runbooks/markets.md#reconnect-without-a-server)
uses the ordered receiver from the socket viewer. The [controller tests](../../dashboard/test_markets.js)
compare snapshot, duplicate and advancing messages with Python producer
bytes at 241 and 719. They check failed verification, expired deadlines,
restart during verification, and the final depth at 720. All 25 controller
and chart tests passed. This is in-memory replay evidence only.

The [stream test](../../dashboard/markets_server_test.py) drops update
719, delivers 720 twice and then 719 late. The last verified cursor stays
at 718. Each original and resumed page must match the single-update API
for the expected cursor. A deliberately corrupted page must fail even if
its totals still agree. The reader reconciles all five symbols at 720.

On Python 3.11, 23 checks passed across the transport, API recovery and
[browser harness](../../dashboard/test_markets_browser_reconnect.py) modules.
The two optional listener cases were separately attempted. Local TCP bind
was denied and the pinned WebSocket wheel was unavailable. The browser
probe has no real socket result. See the [rerun steps](../runbooks/markets.md#optional-websocket-exercise).

All four OpenAPI checks passed. The extracted demo ZIP passed all six file
hashes. Its standalone Python demo matched both watchlists at 257 after
recovering 256 and 257. The full reader drill reconciled 3,600 trades,
900 candles and 4,961,260 shares at 720. No external data was used.

## Developer sandbox

### Reader recovery and concurrency

`ONEMARKET_ENV=SIM make test-api` passed 83 tests. The four separate
[contract checks](../../dashboard/check_api_contract.py) passed.
[Connected socket pairs](../../dashboard/test_read_server.py) exercised real
HTTP parsers, four simultaneous connections, refusal before admission,
partial headers, deadlines, client disconnect and shutdown. The [keyed
reader](../../dashboard/test_watchlist_http.py) needed 36 requests for the
whole recording, with 3,600 trades and 900 one-minute candles. A quota
refusal during reconciliation at 251 left the verified checkpoint at 201.

The server now reserves all four workers before accepting connections.
Refusing the third thread during startup closed the socket and joined both
workers already started. After a successful startup, refusing any further
thread creation still allowed four concurrent reads. Two simultaneous first
responses with different sessions on one SDK client resulted in one accepted
session and one `session_changed` refusal.

The [restart drill](../runbooks/developer-api.md#restart-a-watchlist)
reproduced the file at 257 byte for byte on retry and closed at 720.
[Five forced stops](../../dashboard/test_watchlist_crash.py) interrupted
child processes at publication and acknowledgement boundaries. Starting from
619, the restarted reader found a complete checkpoint at 669, 719 or 720 and
replayed only the missing suffix. This exercised process death on one local
filesystem. Power loss, remote storage, exchange access and multi-host
failover remain untested.

The SDK also checks that at least one valid lot split explains a two-print
quote. For a final price of 10,000 minor units and 30 shares, a turnover of
102,050 would require an off-tick first trade. The [regression test](../../dashboard/test_sdk_integrity.py)
rejects this value and accepts the two adjacent feasible totals. The
watchlist independently reconciles longer histories against the recording.

`make test-api-loopback` attempted both [TCP scenarios](../../dashboard/api_listener_test.py).
This host refused both binds to `127.0.0.1`. The socket-pair results leave
these two tests and the separate WebSocket listener checks open.

### Indexed query comparison

The [parity test](../../dashboard/test_replay_index.py) checked all 720
positions for all five symbols and three bar lengths, including incomplete
bars and mutations to returned rows. The [benchmark](../../dashboard/bench_api.py)
also checked the length-prefixed encoded replies against fixed SHA-256 digests.
The [first five pairs](load/api-queries-5.json) and [eleven-pair repeat](load/api-queries-11.json)
matched the baseline digests on all 115,200 replies across both readers.

Each trial offered 720 requests in a single backlog. Service includes the
in-process query and JSON encoding. Response time also includes queueing
from batch start. The table uses service time in nanoseconds from the
eleven-pair repeat with alternating reader order on one arm64 Mac.

| Query | Previous median | Indexed median | Previous p99.9 | Indexed p99.9 |
|---|---:|---:|---:|---:|
| Five quotes | 171,334 | 22,541 | 379,917 | 49,500 |
| One-minute candles | 301,083 | 130,917 | 1,199,583 | 298,458 |
| Five-minute candles | 101,459 | 40,625 | 343,667 | 82,334 |
| Fifteen-minute candles | 67,458 | 26,167 | 304,083 | 58,500 |
| Single update, five symbols | 27,792 | 26,792 | 103,209 | 48,042 |

Index construction raised median setup time from 6,943,875 to 10,415,291 ns.
The first run also had worse tails for one-minute candles (p99.9 rose from
893,083 to 2,201,166 ns with a maximum of 18,471,416 ns) and updates (52,834
to 235,208 ns). The cause is unresolved. These samples establish no latency
guarantee. They exclude HTTP, concurrent clients and external data sources.

To repeat from the checkout with workers built, use the pinned pre-index source.

```sh
set -eu
private=$(mktemp -d build/reader-baseline.XXXXXXXX)
git show e524d64:dashboard/developer_api.py > "$private/prior.py"
ONEMARKET_ENV=SIM PYTHONHASHSEED=0 python3 -B -m dashboard.bench_api \
  --reference "$private/prior.py" --pairs 11
```

### SDK, local keys and standalone kit

The [Python SDK](../../sdk/python/onemarket.py) and [HTTP tests](../../dashboard/test_sdk_http.py) exercised anonymous and keyed requests over local socket pairs. After a discarded response the client read all 465 remaining frames from snapshot 255. Closing volume, turnover and candle totals matched. A quota refusal preserved the last accepted cursor. The [access tests](../../dashboard/test_sandbox_access.py) covered rotation, revocation, concurrent requests, a rolling minute and the exact one-hour expiration boundary. A separate noninteractive startup check refused to issue a key. These checks give no assurance of network or exchange availability.

In desktop Chrome the [Quickstart checks](../../dashboard/api_explorer_check.js) passed at 1440, 1024, 768, 390 and 320 CSS pixels for all 30 samples in both repository and ZIP modes. The browser used a clipboard stub. The [extracted demo](../../dashboard/test_api_kit.py) reproduced all 30 JSON responses under both path spellings with socket calls forbidden. The recovery example matched prices, shares, turnover and cursor at 257. Two local builds gave identical bytes and the six file checksums passed after extraction.

| Local output | SHA-256 |
|---|---|
| `Developer.html` with both Quickstart modes | `a181593e0d5d86a4538d9b9664a8ac82519a7bd49afa9bec5f12e9f372eb90de` |
| `OneMarket-SIM.zip` | `ec338d9018c3719cfda48c7392260cd3f0521c28dc401a9be7ebdc1e7aafdfc3` |

The first concurrent SDK check lost its controller during a build. The [updated builder](../../tools/scripts/build.sh) stages the tools and replaces each complete binary individually. The [publication tests](../../tools/scripts/tests/test_tool_publish.py) passed. A real rebuild completed alongside five SDK replays and 1,671 successful reads of the first 4,096 bytes of `sessionctl`. The executable changed during the test. This checks per-file availability only.

The local verification logs and browser fixture are under `build/verification/phase2.lU0pBYs1/`. The final dashboard run passed 164 Python tests, including the 41 API tests, and 24 JavaScript tests. The four independent contract checks passed separately. A README clarification changed the ZIP digest after the dashboard build. The table records the regenerated archive, checked with all 45 API and contract tests.

The full `make verify` run passed the offline fixture suite and all 20 sanitizer cases. It caught an incomplete Make target inventory. After correction, `make lint` passed separately with 234 script tests and 14 guard tests. [STOP-LINE 2](../incidents/STOPLINE-2.md) refused actionlint, Gitleaks and Syft. Secret scanner controls and the vulnerability scan could not run. [STOP-LINE 1](../incidents/STOPLINE-1.md) continues to block integration. The [in-memory transport exercise](../../dashboard/markets_server_test.py) passed ten cases. The host denied TCP binding, the pinned WebSocket dependency was absent, and the separate headless process exited with signal 6. No release, live data or distribution is approved.

### Original replay baseline

The [sandbox](../runbooks/developer-api.md) and the [read-only viewer](../runbooks/markets.md) use the same fictional session. The [recovery client](../../dashboard/api_recovery.py) reproduced 1,710 additional NEXA shares at an unchanged ৳125.75 between updates 240 and 242. When 256 was withheld, two deliveries of 257 left the watchlist at 255. Resuming from the original cursor restored 256 and 257 once. The client reconciled 3,600 trades, 900 one-minute candles, 4,961,260 shares and ৳528,301,216.00 in turnover with the uninterrupted session. These are simulated amounts.

The [HTTP and CLI checks](../../dashboard/test_developer_api.py) and [recovery checks](../../dashboard/test_api_recovery.py) passed all 12 tests. They included the actual HTTP parser on local socket pairs, scope mismatches, stale cursors, conflicting duplicates and every final one-minute bar. The [controller comparison](../../dashboard/test_markets.js) checked the displayed prices, volume, turnover and candles for all five symbols at 240, frozen 255, recovered 257 and final 720. All 30 explorer examples matched the [v1 contract](../../contracts/openapi/market-data.v1.yaml) under independent JSON Schema validation. This checks the schemas and example values. A dedicated OpenAPI linter was unavailable.

Desktop Chrome passed [30 examples](../../dashboard/api_explorer_check.js) at each of 1440, 1024, 768, 390 and 320 CSS pixels. Copy actions used a clipboard stub. The interactive walkthrough checked a partial bar at 255 and both recovery updates. The verified build reproduced `Developer.html` with SHA-256 `3cd7742f3c82906c88204aafa91188e737cc567085d63eb3eed56940b9ae6956`. Logs and the layout harness are in `build/verification/api.9ZeAIhYx/`.

Ten transport tests passed in memory. In the separate listener run the host denied HTTP binding and the WebSocket check refused startup without the pinned websockets 17.4 wheel. The headless Chrome process exited with signal 6. Both network paths and automated headless acceptance remain open. No live market data, broker access, distribution rights or release approval were obtained.

## Read-only Markets replay

The [five-symbol projection](../architecture/market-stream.md) was derived from a replayed SIM session with 720 updates and 3,600 trades. The [reader trial](load/markets.json) completed 46,080 of 46,080 requested updates across 64 serial passes. Snapshots at updates 1, 239, 240, 241, 360, 600, 719 and 720 combined with their remaining updates reproduced the full snapshot. The final SHA-256 was `69868798ad9608fd18c623a4089eebf16aa41c54b49982aec65dce719ca35a77`.

The local reader processed 77,871 updates per second in memory. The timer excludes SIM generation, projection, output comparison, networking, pacing and rendering. This measures a single reader on this machine and gives no estimate of DSE latency or concurrent client capacity. Reproduce with `ONEMARKET_ENV=SIM make bench-markets`.

Nine [server tests](../../dashboard/markets_server_test.py) passed in memory with Python 3.11. The tenth requires a real listener. The explicit network run stopped before binding because the required wheel was unavailable and PyPI name resolution failed. The [loopback procedure](../runbooks/markets.md#optional-websocket-exercise) is also configured in CI. The [browser checks](M6-evidence.md#markets-workspace) cover the offline page. An actual WebSocket session, DSE contract, entitlement and live connectivity remain unverified.

## Slow subscriber and file replay

See the [design](../architecture/feed-recovery.md), [reproduction steps](../runbooks/market-data.md#exercise-a-slow-subscriber) and [measured results](load/feed-staging.json). The C++ replay suite detected all 105 loss intervals and 13 adjacent reorders on the original 14-event fixture. The observer separately caught each single loss and refused late repair. The native unit suite passed 80 assertions. Embedded ClickHouse independently passed full replay, snapshot recovery and duplicate refusal.

The M6 fixture has 21 updates. Tests removed each update in turn, including the first and CLOSE. No incomplete reader returned a terminal book. The two-subscriber test exercised capacities 1 through 20 twice. With four slots, the paused queue refused 17 updates starting at 5. Receiving 6 before 5 kept the book invalid even after the gap filled. The healthy reader and the fresh reader using checkpoint 10 both finished with SHA-256 `3f1fbdfb5702e916da0ea37b431a93fdf195a938834876e0ef96f8dd285e4772`. Both were historical. The [dashboard](../runbooks/dashboard.md#recover-a-stale-book) projects each prefix and checks it against native reconstruction.

### Local measurements

| Commands | Updates | Fills | History bytes | Whole file peak, bytes | Stream peak, bytes | Refused by paused reader |
|---:|---:|---:|---:|---:|---:|---:|
| 256 | 321 | 64 | 167,772 | 542,927 | 21,253 | 289 |
| 4,096 | 5,121 | 1,024 | 2,682,294 | 8,667,445 | 20,147 | 5,089 |

Two runs on Darwin arm64 with Python 3.9.6 matched on all fields except elapsed times. The recorded report SHA-256 is `f4afdd06f82a981c65ca0e576ead0146dc01cf3b0c350f5e7a14d01e919c6b6b`. For both sizes the first missing update was 33. The paused reader failed even after late delivery. The fresh reader matched the primary and the pinned book. All fully reconstructed sessions ended flat.

`tracemalloc` measures temporary Python allocations during file staging only. The comparison reads, hashes, splits and rejoins the file. The streaming path also validates records and uses temporary disk space proportional to the selected range. Neither figure includes the exchange, C++ readers, capture, ClickHouse, OS cache or disk use. The publisher waits for each primary acknowledgement, and the secondary pause is deterministic. The timings cannot establish network throughput, production tail latency or distributed failover.

## Original reference capture

[Runbook](../runbooks/market-data.md) · [Decision](../../adr/ADR-0008-synthetic-market-data.md) · [Golden manifest](../../tests/fixtures/md/expected.json) · [Tick history](../../tests/fixtures/md/expected.ndjson)

The verified M1 journal produces 14 ticks. The book contains a bid of 10 units at 995 ticks and an ask of 50 at 1010 after five executions totaling 140 units. Capture independently compares the depth projection with exchange orders and checks trade counts and volume. The market data hash covers aggregate depth and stream state. The exchange hash also covers private order state and command history.

| SHA-256 | Reference |
|---|---|
| Tick history including line endings | `c93501e993c2d1c866e66310e3fe0bb09c00c9b73bb99d85e449f87f83fc858c` |
| Checkpoint after tick 7 | `17a07a24d92b745520ffc27e24bd8fd8b5b7513acb76ec33d2fc22ff63febade` |
| Reconstructed state | `18587f1336ad3ec3824e34f66b5b5c2adaa1f1dc55532d55e72bb805cd6efa54` |

## Verification

| Check | Observed result |
|---|---|
| [Loss and replay campaign](../../tests/chaos/market_data.py) | Detected all 105 nonempty contiguous loss intervals on the 14-tick fixture, including tail loss, and all 13 adjacent reorders. Each of 14 duplicate deliveries was harmless. All 13 checkpoint positions reproduced the golden state. Three captures had identical hashes. |
| [Sequence and integrity](../../cpp/md_reconstructor/book_test.cpp) | No regression, 32-entry reorder limit, permanent invalidation after failure, trusted checkpoint required. Malformed inputs, tampering, stream mixing and unauthorized reads fail. |
| [Go cross-check](../../tools/schemactl/fixture_test.go) | All 14 canonical ticks validated against the closed schema. Go independently derived every event ID. Five schemas, six valid and 51 invalid samples. |
| [Historical warehouse](../../tests/integration/history.py) | Embedded ClickHouse 26.11.1.1 stored the entire stream. A separate process replayed it with file history unavailable. Injecting a duplicate row caused refusal. The M2 journal replayed with one execution of 60 units and no resting depth. |
| [M2 regression](../../go/oms/batch_test.go) | Missing pre-dispatch evidence, invalid clock, forced automation and ambiguous CLI inputs refused. Original crash and retry cases still pass. |

Local commands included `make bootstrap run-sim run-oms run-feed test-history seed-synthetic test-unit test-property gen-contracts lint`, `go test -race -count=1 ./...`, `bash tools/scripts/build.sh asan-ubsan` and `ctest --preset asan-ubsan`. Logs under build are local and ignored by Git. The final run covers 10 C++ unit and six property suites, 59 Go unit and 14 property tests, 59 lint and 11 guard tests. The sanitizer run covered all 16 C++ suites.

## Open gates

[STOP-LINE 1](../incidents/STOPLINE-1.md) still blocks Compose integration and release. The integration target refused the flagged image before startup. Docker timed out on the separate scanner check. A checksum-verified native Gitleaks 8.30.1 scan found no working-tree leaks. Docker scanner self-tests, updated SBOM and full image verification remain unconfirmed for M3. No Git history or remote CI run exists. No licensed protocol, continuous live feed, external entitlement, redistribution, service authentication, throughput target or human approval is claimed. U-001 and U-009 remain open.
