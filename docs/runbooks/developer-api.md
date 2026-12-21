# OneMarket developer sandbox

**SYNTHETIC_REFERENCE · Local SIM only.** The five fictional symbols and all 3,600 executions come from the [verified recording](../architecture/market-stream.md). No account, API key, network access or subscription is needed to open the file. There are no order endpoints.

## Walk through the demo

Open `build/dashboard/Developer.html`. The explorer shows 31 saved responses and their previews without contacting a server.

1. In **Candles**, select AXIS at **#255**. The latest minute is partial. Open **Updates** to inspect trades 256 and 257 for its watchlist of FLUX, VELA and AXIS. Together they add 6,640 shares and BDT 710,060.00 in turnover.
2. Select **View #255** or **View #257** to inspect the corresponding quotes and cursor. After **View #257**, return to **Candles**. AXIS stays selected. Update 256 closed the previous minute and 257 opened a new partial candle.
3. In **Updates**, switch the watchlist to NEXA and ORBT. Expect an increase of 2,720 shares and BDT 281,996.00. Open **Quickstart** and select **Python SDK** for the two requests that reproduce the selected page. Each watchlist has its own cursor.

For a [broker meeting](../partnerships/broker-pilot.md), open `build/dashboard/Markets.html` in another tab. At 240, use **Simulate gap** and **Recover** without starting playback. NEXA moves from 339,610 to 341,320 shares traded while the price stays at ৳125.75. The [full recovery exercise](../../dashboard/api_recovery.py) separately withholds 256 and delivers 257 twice.

From the repository root, use the existing [local build tools](local-dev.md). The first command below builds the explorer independently of the larger dashboard journey.

```sh
export ONEMARKET_ENV=SIM
make api-explorer
make api-sdk
make api-recovery
make test-api
```

The [Python client](../../sdk/python/README.md) needs Python 3.9 or later and the standard library. `make api-sdk` walks from the snapshot at 255 through all 465 remaining frames. `make test-api` builds both pages and the offline kit before testing the SDK, HTTP handler, keys, recovery and archive. The independent schema check below has separate dependencies.

## Run the standalone kit

From the repository, `ONEMARKET_ENV=SIM make api-kit` writes `build/dashboard/OneMarket-SIM.zip`. Use this for a local walkthrough on a machine without the Go and C++ workers. Extract it to an empty directory. In that directory, run the following commands on macOS or substitute `sha256sum` for `shasum -a 256` on Linux.

```sh
shasum -a 256 -c SHA256SUMS
ONEMARKET_ENV=SIM python3 -B demo.py
```

Expect six matching checksums and **Matched snapshot 257**. [The demo](../../dashboard/kit/demo.py) uses only the 31 stored responses. It applies frames 256 and 257 to both watchlists, then compares prices, cumulative shares, turnover, candles and cursors with the recorded results before printing any trades. Open the extracted `Developer.html` and select **Quickstart → Extracted ZIP** for copyable CLI and Python examples. The archive includes the two pages, [its own instructions](../../dashboard/kit/README.md), SDK, example, contract and checksums. Only the full repository can rebuild the simulation or run the listener commands in Quickstart.

## Make a query offline

```sh
python3 -B -m dashboard.developer_api '/api/v1/instruments'
python3 -B -m dashboard.developer_api '/api/v1/quotes?symbols=NEXA,ORBT&at=255'
python3 -B -m dashboard.developer_api '/api/v1/candles?symbol=NEXA&interval=1m&at=255'
```

Each invocation rebuilds the verified synthetic session. For repeated requests, use a single in-process reader. This example reads exactly the two updates in the explorer's **Updates** tab.

```python
from dashboard.developer_api import Replay

reader = Replay.build()
symbols = "NEXA,ORBT"
snapshot = reader.get(f"/api/v1/quotes?symbols={symbols}&at=255")
cursor = snapshot["cursor"]
page = reader.get(f"/api/v1/updates?symbols={symbols}&cursor={cursor}&limit=2")
assert [row["sequence"] for row in page["updates"]] == [256, 257]
```

## Restart a watchlist

From the full checkout with the SIM workers built, run this offline exercise in one shell. Each command starts a new reader. The repeated range simulates losing the reply for 257. Keep the directory path and the last acknowledged sequence separately from the checkpoint.

```sh
set -eu
export ONEMARKET_ENV=SIM
state=$(mktemp -d "$PWD/build/watchlist.XXXXXXXX")
printf '%s\n' "$state"
python3 -B -m dashboard.watchlist --state "$state" --after 0   --until 255
python3 -B -m dashboard.watchlist --state "$state" --after 255 --until 257
python3 -B -m dashboard.watchlist --state "$state" --after 255 --until 257
python3 -B -m dashboard.watchlist --state "$state" --after 257 --until 720
python3 -B -m dashboard.watchlist --state "$state" --after 720 --until 720
```

At 255 NEXA shows **354,100 shares** at BDT 126.10. Both reads through 257 show **355,260 shares** at the same price. At 720 expect **983,090 shares** at BDT 128.40 and 180 complete one-minute bars. Rechecking 720 compares the quotes and all charts again without requesting more trades.

- Use one private directory (mode 0700) per watchlist on a trusted local POSIX filesystem. Keep it separate from practice accounts. A single writer holds the lock. The default selection includes all five symbols. For a smaller watchlist add the same `--symbols NEXA,ORBT` in the same order on every invocation.
- Set `--after` to the last sequence you independently acknowledged, initially zero. Advance it only after a successful exit and a matching `Verified through` result for the inclusive `--until` target. An older valid file alone cannot tell you whether a newer acknowledgement was lost.
- After an interrupted write, missing reply or failed request, preserve the directory and retry the **original range** once the cause is resolved. Reuse the path instead of running `mktemp` again. The [reader](../../dashboard/watchlist.py) verifies `watchlist.json` against the pinned recording, rechecks its snapshot and continues from the last whole page. If the file is missing after an acknowledgement, outside the requested range or inconsistent, stop and investigate. Never lower the acknowledged sequence to force recovery.

For a listener exercise append `--http` with `make api-local`, or `--keyed` with `make api-keyed`. The keyed reader prompts privately each time. All modes need the same local recording to verify incoming trades. A fresh five-symbol run from 0 through 720 costs **36 requests** without retries, including 15 update pages, 16 quote checks and five final chart reads. The five separate commands above cost 64 in total. If running them keyed within one minute, expect a possible 429 and follow the wait instructions below.

## Read the contract

The [OpenAPI file](../../contracts/openapi/market-data.v1.yaml) describes four HTTP GET operations. The explorer uses the shorter `/v1/` alias. Both forms return the same data.

After building the explorer, run `python3 -B -m unittest -v dashboard.check_api_contract` in a local environment with PyYAML and jsonschema 4 supporting Draft 2020-12. This optional [independent check](../../dashboard/check_api_contract.py) reads the packaged JSON and validates the operations, parameters, response schemas and error shapes without importing the server.

| Resource | Required parameters | Optional parameters | Result |
|---|---|---|---|
| `/api/v1/instruments` | None | None | Fictional names, tick size, lot size and previous close |
| `/api/v1/quotes` | `symbols` | `at` | Last trade prices, cumulative volume, turnover and resume cursor |
| `/api/v1/candles` | `symbol`, `interval` of `1m`, `5m` or `15m` | `at` | Open, high, low, close and volume for each interval through the selected position |
| `/api/v1/updates` | `symbols`, `cursor` | `limit` from 1 to 50, default 50 | The next page of ordered trades, updated cursor and completion flag |

- Use one to five distinct, uppercase symbols separated by commas. `at` is an inclusive position from 1 to 720, default 240, independent of wall time. The requested position stays fixed until the caller advances it.
- `price_scale` is 100. An integer price of `12575` means ৳125.75. Volume counts shares. Turnover is in BDT minor units. The last bar is marked `partial` until its final scheduled trade arrives.
- `event_time` belongs to the simulation. `received_at` is null. `health` is `UNKNOWN` because the recording has no external heartbeat. Never interpret an unchanged last price alone as evidence of an outage.
- After saving a whole page, reuse its cursor with the same ordered symbol list. If a message arrives out of order, freeze the last verified view and read again from that cursor. Ignore identical repeats. On a conflicting repeat or HTTP 409 `snapshot_required`, request a fresh snapshot. A completed replay has no further trades.
- HTTP 400 indicates an invalid query, 403 a failed local request check, 404 an unknown path, 405 an unsupported method and 414 an oversized target. The maximum path plus query length is 512 ASCII characters.

## Optional listeners

On a machine that permits local listeners, run `ONEMARKET_ENV=SIM make api-local` and use a second terminal for the following request.

```sh
curl --fail 'http://127.0.0.1:8767/api/v1/quotes?symbols=NEXA,ORBT&at=255'
```

The local HTTP/1.1 server accepts only the matching numeric host and port. Omit credentials, cookies and request bodies. Stop with Ctrl+C. Keep this single-user demo on loopback.

The [HTTP server](../architecture/replay-readers.md) handles up to four connections at once, one request each. Its three-second deadline covers the whole connection from admission, including partial headers. Additional bytes do not extend it. At capacity the server closes excess connections before parsing or charging quota. A client may see a transport failure without an HTTP response. Allow outstanding requests to finish before resuming from the last verified cursor. HTTP 429 instead means the shared key has exhausted its rolling quota.

### Try a temporary SIM key

Stop `api-local` first. Start `ONEMARKET_ENV=SIM make api-keyed` in a private terminal with no session recording. It requires an interactive standard error stream and displays a new random key once after binding. In a second terminal at the repository root, run `ONEMARKET_ENV=SIM python3 -B`. Paste the following example into that interpreter and enter the disposable key only at the hidden prompt.

```python
from getpass import GetPassWarning, getpass
import warnings
from sdk.python.onemarket import ReplayClient

client = ReplayClient()
with warnings.catch_warnings():
    warnings.simplefilter("error", GetPassWarning)
    q = client.quotes(["NEXA", "ORBT"], at=255, token=getpass("Temporary SIM key: "))

print(q["sequence"], q["source"])
```

Expect `255 SIM`. If hidden input is unavailable, stop and use a private terminal. Keep keys out of URLs, command lines, environment variables, files, logs and browser pages. This mode rehearses client behavior on a local machine. It does not provide encryption, multi-user access or exchange entitlements. The other offline tools and the separate WebSocket exercise are unaffected.

| HTTP result | Action |
|---|---|
| `401 invalid_key` | Check for a missing, duplicate or expired bearer header. Restart the server for a fresh key. The old key expires after one hour or at shutdown. |
| `403 local_get_required` | Check the exact loopback address, request headers and selected server mode. The default server rejects credentials. |
| `429 rate_limited` | Wait the positive number of seconds in `Retry-After` or `APIError.retry_after`, then repeat the request with the last accepted cursor. The limit is 60 admissions per rolling minute. |

See [access lifecycle](../architecture/sandbox-access.md) for timing and quota details. The SDK makes no automatic retry on these refusals.

### Separate WebSocket process

For the separate WebSocket process, follow [the pinned installation and loopback test](markets.md#optional-websocket-exercise). A local client can open `ws://127.0.0.1:8766/v1/stream?symbols=NEXA,ORBT&cursor=CURSOR` with Origin `http://127.0.0.1:8766`, substituting the matching quote cursor. Each JSON message has the same shape as an updates page with `limit=1`. Do not send application data. The service closes normally after the final update. The existing `/stream` viewer still uses its own snapshot format.

**Verification limits.** In-process and socket-pair tests can check message handling when local listeners are unavailable. They cannot establish TCP or provider connectivity. See [evidence](../certification/M3-evidence.md#developer-sandbox) and the [rights worksheet](../partnerships/data-rights.md) before considering any external data.
