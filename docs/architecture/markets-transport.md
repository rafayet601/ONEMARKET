# Local market replay transport

P04 · Proposed · SYNTHETIC_REFERENCE · SIM only

## Scope

Serve a single local viewer from IPv4 loopback on port 8766 by default.
Require `ONEMARKET_ENV=SIM`. On startup, build the synthetic market once,
project its tape and render a self-contained page using the same tape's
identity. Startup failure leaves the viewer unavailable. The transport has
no external source, credentials, order methods, practice state or persistence.
The process accepts only a local port option.

## Browser contract

The original viewer uses `/stream`. The [developer sandbox](api-sandbox.md) adds `/v1/stream?symbols=NEXA,ORBT&cursor=CURSOR` on the same local server with the same origin, player limit and one-way policy. It requires a matching quote cursor. Versioned clients already hold a snapshot, so they receive only subsequent single-update pages and a normal close at the end. See the [versioned client guide](../runbooks/developer-api.md#optional-listeners). The following rules describe the original viewer.

* Accept only the exact numeric host and bound port. Serve the page at
  `GET /` with no query or upgrade. Reject a foreign origin, extra host
  or origin values, request bodies and authentication headers.
* Upgrade only `GET /stream` or `GET /stream?after=N` from the exact
  page origin. N is canonical decimal from 1 through 719. The library
  additionally validates the WebSocket handshake. Reject all other paths.
* Each connection begins with a complete snapshot at sequence 240 or
  the greater requested sequence, then one incremental JSON text message
  every 250 milliseconds through sequence 720. Send a normal close after
  the last frame. Each client has an independent cursor. Reconnection
  never depends on server-side client state.
* Constrain scripts to the delivered page and connections to its local
  stream. Disallow framing, remote resources and caching. Disable
  WebSocket compression. Bound handshake time, buffered frames, write
  time and concurrent players. Reject client application messages.
  Loopback and origin controls do not authenticate other local processes.

## Viewer freshness and visibility

Give the opening snapshot and each subsequent advance a five-second
monotonic deadline. Start the next deadline at the accepted message's
arrival. Time spent queued or verifying a digest consumes that budget.
The timer detects silence. Independently check the socket identity and
deadline on receipt, when queued work starts and after asynchronous
verification, before changing the visible prefix. At or past the deadline,
freeze the last verified picture and use the existing bounded reconnect
policy. Neither a duplicate nor a delayed timer can renew an expired view.
These timings measure the local SIM reader, not market event age.

An initially hidden page waits to connect. Hiding an active socket viewer
or putting it in the back/forward cache releases the connection, cancels
timers and preserves the accepted sequence. On return to a visible page,
verify one fresh snapshot at that sequence before accepting increments.
Ignore callbacks from the previous connection. Keep the retry count and
require manual recovery after exhaustion. Completed sessions stay complete.
Offline playback continues to pause when hidden and needs an explicit Play.

Exercise these boundaries with a controlled monotonic clock, delayed
digest completion, suspended timers and overlapping visibility and page
lifecycle events. Check both the opening state and a populated view.

## Offline disconnect exercise

On the verified offline page, **Simulate disconnect** stops playback and
freezes the current sequence N (240 through 719). Keep the stale state
visible until the reader chooses **Recover** or **Restart replay**.
Recovery feeds a snapshot at N, a repeated tick N and the next tick N+1
through the socket controller's existing ordered receive queue. Derive
the frame and depth pins from the verified recording before delivery.
Use the same schema, sequence, digest, deadline and duplicate checks as
the socket viewer. Keep controls frozen until the new tick passes. Count
one recovery and pause at N+1, or show the closing book at 720.

Restart cancels pending work and returns to 240. A failed verification
leaves the last accepted update frozen for another manual retry. Preserve
the separate skipped-update exercise and the listener's automatic retries.
Keep the disconnect control exclusive to offline SIM with connections
blocked by the page policy. This tests browser recovery in memory. It
provides no evidence about HTTP, WebSocket handshakes or network delivery.

## Admission and send deadlines

Use a private admission count for each listener. Admit at most eight TCP
connections to the WebSocket library's handshake and response handlers,
including pending handshakes, ordinary GET requests and closing sockets.
Abort excess connections before scheduling a handler. Release the slot on
transport loss. The kernel listen queue is separate. Retain the tighter
four-player limit at upgrade and again at handler entry.

For both streams, schedule increments on a per-reader monotonic clock from
handler start. The viewer's initial snapshot is due immediately. Update n is
due n × 250 ms from start. Limit catch-up to twice replay speed and close
with 1013 when delivery is a second late, including time spent encoding,
waiting and sending. Check the clock again after a send, even if cancellation
could not interrupt it. A slow reader must reconnect using its last verified
sequence. Never discard intermediate updates to hide a delay.

Check capacity, cleanup and independent fast and stalled readers with
controlled clocks. Keep separate loopback tests to verify the pinned
[connection factory](https://github.com/python-websockets/websockets/blob/17.4/src/websockets/asyncio/server.py)
and the actual TCP protocol.

## Dependency and checks

Use Python 3.11 or newer and the hash-pinned pure Python wheel for
[websockets 17.4](https://pypi.org/project/websockets/17.4/#websockets-17.4-py3-none-any.whl).
Earlier releases are affected by
[GHSA-6m5v-9gmr-5665](https://github.com/python-websockets/websockets/security/advisories/GHSA-6m5v-9gmr-5665).
Require the precise release before importing the server. The
[upstream server implementation](https://github.com/python-websockets/websockets/blob/17.4/src/websockets/asyncio/server.py)
supports same-port HTTP responses and an asynchronous WebSocket handler.
Use a dedicated environment with the existing SIM controller binaries.

```sh
python3.11 -m pip install --require-hashes --only-binary=:all: --no-deps -r dashboard/requirements-markets.txt
ONEMARKET_ENV=SIM python3.11 -B -m unittest -v dashboard.markets_server_test
ONEMARKET_ENV=SIM ONEMARKET_TEST_LOOPBACK=1 python3.11 -B -m unittest -v dashboard.markets_server_test
ONEMARKET_ENV=SIM python3.11 -B -m dashboard.markets_server --port 8766
```

The first test command exercises request handling and message order in
memory. The second also binds a temporary IPv4 loopback port for real HTTP
and WebSocket checks. A successful in-memory run alone cannot certify
network behavior. No step authorizes live data or trading.
