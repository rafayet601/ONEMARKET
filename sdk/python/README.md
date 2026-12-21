# OneMarket Python client

Phase 2 · Design for review · SYNTHETIC_REFERENCE · Python 3.9+ standard library

The client reads the four [v1 market data operations](../../contracts/openapi/market-data.v1.yaml) in SIM. A trusted local callable takes a canonical GET path and returns a status and decoded dictionary. Without a callable, the client uses HTTP directly on IPv4 loopback port 8767. It supports no remote URL, proxy, redirect or order method. The SDK keeps session state in memory. The optional [watchlist reader](../../docs/runbooks/developer-api.md#restart-a-watchlist) owns its local checkpoint.

## Run offline

With the existing SIM workers built, run `ONEMARKET_ENV=SIM python3 -B -m sdk.python.onemarket` from the repository root. This rebuilds the synthetic session through the controller without a listener. The equivalent application code follows.

```python
from dashboard.developer_api import Replay
from sdk.python.onemarket import ReplayClient

client = ReplayClient(Replay.build().respond)
symbols = ["NEXA", "ORBT"]
catalog = client.instruments()
quote = client.quotes(symbols, at=255)
bars = client.candles("NEXA", "1m", at=257)
page = client.updates(symbols, quote["cursor"], limit=2)
print([row["sequence"] for row in page["updates"]])  # [256, 257]
for row in client.iter_updates(quote, limit=50):
    print(row["sequence"], row["trades"])
```

Both reads start at the same quote. Choose a single page or the complete iterator when accumulating volume. For recovery, use `updates()` and save its returned cursor together with the state for the **whole page**. The iterator checks each page before yielding individual rows. Event times are simulated, receipt times are absent and feed health is unknown.

## What a successful read verifies

Keep cursors opaque. The first valid response pins the session. For quotes and successful continuations, the SDK checks the full v1 cursor against the session, ordered symbols and sequence. A page starts immediately after the requested cursor. Only frame 720 can complete a page. An empty page must retain the cursor at 720. Iterating a terminal snapshot validates and pins it without making another request. A new symbol selection needs a fresh quote. Use a new client for a different recording.

If two simultaneous first calls validate different recording identifiers, only one can pin the session. The other fails with `session_changed`. Any custom transport shared across threads must support concurrent calls. Consume each update iterator from a single reader.

The SIM fixture has one execution per symbol per frame. Integer prices range from 100 to 20,000 BDT minor units in steps of 5. Each execution is 10 to 100,000 shares in lots of 10. The SDK checks cumulative volume against the frame count, turnover against the price bounds and last trade, and each candle against its interval, volume and available prints. A partial candle can change. These checks cannot authenticate the source or detect every possible trade substitution.

For exact recovery, follow the [restart exercise](../../docs/runbooks/developer-api.md#restart-a-watchlist) in the full checkout. The reader compares each incoming trade, including its side, with the pinned recording and verifies quotes after each page. It compares all one-minute bars at the target, even when retrying an already completed range. Preserve the last acknowledged sequence separately and reuse the same private state directory, symbols and original range after an uncertain failure.

## Use with a prepared recording

Place `onemarket.py` beside a partner demo. Only the optional repository demo imports the controller. Given a trusted mapping named `examples` from request path to response object, a standalone process with `ONEMARKET_ENV=SIM` can read the same data offline.

```python
from onemarket import ReplayClient

recording = {"/api" + p if p.startswith("/v1/") else p: body
             for p, body in examples.items()}

def recorded(path):
    if path in recording:
        return 200, recording[path]
    return 404, {"source": "SIM", "label": "SYNTHETIC_REFERENCE", "error": "unknown_route"}

client = ReplayClient(recorded)
snapshot = client.quotes(["NEXA", "ORBT"], at=255)
print(client.updates(["NEXA", "ORBT"], snapshot["cursor"], limit=2))
```

Supply only the requested examples or include every continuation page for full iteration. An absent path is a refusal. The SDK never switches a custom transport to HTTP.

## Optional loopback reads

Use `ReplayClient()` against a separately started local sandbox. Pass an optional `token=` to the HTTP read only when that sandbox requires it. The client accepts only a disposable SIM key with the prefix `om_sim_` and 64 lowercase hexadecimal digits. It sends the key solely as a Bearer header for that call, including pages while iterating. Use the [hidden prompt](../../docs/runbooks/developer-api.md#try-a-temporary-sim-key). Keep keys out of files, logs, URLs, command lines and environment variables. A loopback address cannot authenticate a process.

HTTP reads have a three-second socket timeout and a 256 KiB body ceiling. The server admits four concurrent connections with an absolute three-second deadline each. At capacity it closes additional connections before checking credentials or charging quota. The SDK can retry a transient connection failure once before receiving a response. A refusal, rate limit, malformed response or unexpected sequence stops processing. Catch `ReplayError` for all SDK failures, `APIError` for server refusals, `ProtocolError` for invalid responses and `TransportError` for failed delivery. Inspect `.code` and `.status` without logging request headers or cursor values.

On HTTP 429, `APIError.retry_after` gives the required wait in seconds, from 1 through 60. A missing or malformed delay raises `ProtocolError`. The client never retries that refusal automatically. The two-value recording transport carries no headers, so its errors expose `retry_after=None`.

Run `ONEMARKET_ENV=SIM python3 -B -m unittest dashboard.test_sdk dashboard.test_sdk_integrity dashboard.test_sdk_http dashboard.test_watchlist_http` to check controller responses, split pages, cursor binding and keyed restarts. The HTTP tests use connected socket pairs. TCP and provider connectivity require separate checks.
