# Markets replay

**SIM · SYNTHETIC_REFERENCE · Read-only.** This page plays one fictional session in BDT. It has no DSE connection or account access. It works offline without Docker, a login or an API key.

## Try a one-minute interruption drill

1. Open `build/dashboard/Markets.html` in Chrome. You can also select **Markets ↗** in [OneMarket](dashboard.md). Keep both HTML files together if you move them.
2. At update 240 of 720, select a symbol. Switch between one-, five- and fifteen-minute candles to see the same trades grouped over different periods. The displayed time belongs to the recording.
3. Press **Play**. Each update adds one execution per symbol. The speed control changes how quickly you receive updates. Backgrounding the offline tab pauses it.
4. Select **Simulate gap** before update 719. Note the frozen update count and prices. The next update is withheld and a later update arrives out of order. The page labels the last good picture stale and stops counting trades.
5. Select **Recover**. The page checks the recording and restores both updates once. Playback stays paused until you press **Play**. For example, a gap at 255 should leave you at 257 with one recovery.
6. Use **Jump to final snapshot**. Only this snapshot includes bid and offer depth. The simulator placed those orders after all 3,600 trades. Use **Restart replay** to return to 240.

If the page reports an unverifiable recording, reopen a fresh build in a browser with JavaScript and Web Crypto enabled. Do not edit the data or change a hash to clear the error. Closing the viewer leaves any practice orders in the other tab untouched.

## Reconnect without a server

Select **Restart replay** and then **Simulate disconnect**. The page marks
update 240 stale and freezes the session totals. Select **Recover**. The
viewer verifies a snapshot at 240, ignores a duplicate of 240 and accepts
241. Playback pauses at 11:00:01 with 1,694,750 shares and BDT
179,748,038.00 in turnover. Use **Restart replay** during recovery to
discard the pending result and reset the recovery count.

This drill sends the recorded messages through the WebSocket viewer’s
verification code in memory. It exercises the application’s recovery rules.
Only the [loopback exercise](#optional-websocket-exercise) tests a real
socket. **Simulate gap** still exercises the separate case of a missing
update followed by an out-of-order update.

## Inspect the tape

While paused, use the chevrons on either side of **Play** to move by one
update across all five symbols. The opening snapshot is update 240. Press
**Next update** 15 times to reach 255 precisely, then try **Simulate gap**
and **Recover**. At 257 compare the same two updates with the
[developer example](developer-api.md#restart-a-watchlist).

The controls below the chart change only the candle being inspected.

| Action | Result |
|---|---|
| Hover over the price or volume plot | Preview that time. Move away to return to the latest candle. |
| Click or tap a bar | Pin its time while new trades arrive. The quote and time and sales still follow the session. |
| Use the chevrons beside **Pinned** or **Latest** | Move by one candle, including on narrow screens. |
| Focus the chart and use the arrow keys | Move by one candle. Page Up and Page Down move ten. Home selects the first. |
| Select **Latest** or press End or Escape on the chart | Follow the newest candle again. |

The readout shows start time, open, high, low, close and volume in shares.
**Partial** means some scheduled trades in that bar have yet to arrive.
At 241 NEXA's 11:00 one-minute bar contains 930 shares. It closes at 244
with 3,540. The crosshair marks the selected close. The right-hand tag
keeps the session's last price. Changing symbol or interval, rewinding
and restarting return to the latest candle.

## Rebuild and test

From the repository root, prepare [embedded ClickHouse](market-data.md#embedded-clickhouse) for the existing offline journey. Then run the following commands.

```sh
export ONEMARKET_ENV=SIM
make test-dashboard
make bench-markets
```

`make dashboard` alone builds both files. `make test-dashboard` also runs Python and Node checks. `make bench-markets` measures unpaced in-memory replay and checks recovery at eight positions. See [M3 measurements](../certification/M3-evidence.md#read-only-markets-replay) and [M6 browser observations](../certification/M6-evidence.md#markets-workspace).

## Optional WebSocket exercise

To test scheduling, slow clients and admission limits locally with Python
3.11 or newer, run `ONEMARKET_ENV=SIM make test-markets-transport MARKETS_PYTHON=python3.11`.
This uses controlled clocks and connected socket pairs. It opens no listener
and needs no WebSocket package. The two listener tests below are separate.

This separate local server streams the same synthetic trades. Use a machine that permits local listeners and can install the [pinned dependency](../../dashboard/requirements-markets.txt). Use Python 3.11 or newer in a dedicated environment.

```sh
export ONEMARKET_ENV=SIM
python3.11 -m venv build/markets-venv
viewer_python="$PWD/build/markets-venv/bin/python"
"$viewer_python" -m pip install --require-hashes --only-binary=:all: --no-deps -r dashboard/requirements-markets.txt
make test-markets-loopback MARKETS_PYTHON="$viewer_python"
make markets-local MARKETS_PYTHON="$viewer_python"
```

With the same interpreter, run
`make -k test-pilot MARKETS_PYTHON="$viewer_python"` for the full SIM
listener and browser checks. The command also needs the embedded ClickHouse
wheel for the default Python interpreter, Node and Chrome or Chromium.
Stop any manual demo before testing. A failed stage keeps the exit code
nonzero while independent checks continue.

`make test-markets-browser MARKETS_PYTHON="$viewer_python"` isolates the
[browser reconnect check](../../dashboard/markets_browser_reconnect.py).
A test listener closes the first socket after update 241. The browser must
freeze that sequence, request a snapshot at 241, verify it and accept 242
once. The test checks aggregate volume and turnover, NEXA price and candle
volume against uninterrupted replay. It keeps the listener process running.
Also test a full manual server restart as described below.

After a successful test and startup, open `http://127.0.0.1:8766/` on that same computer. Keep the numeric address. The [local server](../architecture/markets-transport.md) verifies it and the page origin. Stop with Ctrl+C. Do not expose the server to a network.

To exercise recovery, interrupt the server during playback. On a dropped connection, inconsistent message, excessive backlog or five seconds without a verified update, the viewer stops at the last verified sequence. It retries after 0.5, 1 and 2 seconds. If it remains unavailable, restart the server and choose **Recover**. The client checks a replacement snapshot at the last accepted sequence before displaying any more increments. A duplicate contributes no volume. A failed server test leaves the offline file usable.

During a reconnect, **Verifying** means a replacement is being checked.
A second click leaves that check in progress. **Waiting** after verification
means the snapshot is valid but the next new update has yet to arrive.
Duplicate frames do not extend the five-second timeout or reset the retry
budget. The socket sets the pace and has no manual step controls.

Hide the socket tab during playback, then return to it. The tab releases
its connection while hidden and rechecks the last verified sequence on
return. A delayed verification cannot refresh an expired quote. Offline
replay pauses when hidden and resumes when you press **Play**.

The listener admits eight connections including handshakes and page loads.
Up to four readers can play at once. If delivery falls a second behind its
schedule the affected connection closes with 1013. The viewer reconnects
from the last verified update. A developer client should also resume using
its verified cursor. See the [stream contract](../architecture/markets-transport.md#admission-and-send-deadlines).

## DSE access

For the local prototype see the [developer sandbox](developer-api.md). The two proposed commercial paths have separate [broker pilot](../partnerships/broker-pilot.md) and [distribution licensing](../partnerships/data-rights.md) materials. The [broader DSE inquiry](../partnerships/dse-distribution.txt) addresses these paths together.

The [DSE product list](https://www.dse.com.bd/products) advertises real-time market data. The linked [MDS data sheet](https://www.dse.com.bd/api/pageDocuments/file/iMDS-1.pdf) describes a delayed service. No real-time account, endpoint, permitted use or price has been confirmed for this project.

The [inquiry template](dse-mds-inquiry.txt) is intended for an approved contact at [DSE Market Operations](https://www.dse.com.bd/contact). It asks which tier is available for private evaluation, whether a broker sponsor is needed, the fees and rights, which fields are supplied, and how to obtain the specification, samples and a test account. Sending it requires the account holder's approval. A reply or a website price does not grant a license.

Before any live connection, resolve [GAP-1](../architecture/context-map.md) and [U-009](../../manifests/unknowns.yaml) with the data owner. Establish permitted display, retention and replay, delivery delay, sequence rules, trading calendars, corrections and the recovery procedure. Keep credentials outside source control and the browser. Validate a separate provider adapter against authorized samples, including interruptions and revocation. Require the [program's signed production authorization](../spec/onemarket-technical-handoff.md) and release checks. The current [SIM ceiling](../../manifests/program.yaml) stays in force. Never substitute synthetic data for an unavailable provider.
