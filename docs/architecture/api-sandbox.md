# Developer replay sandbox

P04-E02 and P04-E03 · SIM · SYNTHETIC_REFERENCE · Design for engineering review

The first [developer API pilot](dhaka-data-api.md) must work without a subscription, browser extensions, network access or credentials. The simulator supplies the same five fictional symbols as the [Markets viewer](market-stream.md). The shared technology can support a broker demonstration and a distributor evaluation. Neither grants access to actual exchange data.

## Boundaries

- Start only in SIM. Derive a private session from the existing verified projection. Reject a changed recording. Expose only the fictional catalog, aggregate prices, bars and trades. Keep account history and order routes separate. No external data source, persisted session or remote destination.
- Use the same read model for a command-line query, an optional IPv4 loopback HTTP listener and an offline explorer containing recorded JSON responses. Separate the listener from the practice account server. Require the correct local authority, bounded GET requests, no cookies or bodies, and no cross-origin browser access. The default mode rejects credentials. [Keyed mode](sandbox-access.md) accepts only a short-lived SIM key on this listener. The offline samples are intentionally public within the demo.
- The [Python SDK](../../sdk/python/README.md) can call a local replay or the fixed HTTP endpoint. It validates each response before advancing its session. The [offline kit](../../dashboard/kit/README.md) supplies the 31 stored responses through a fixture adapter. Its file list is fixed and both pages must match a fresh rendering of the verified tape. Checksums help detect damage. There is no signing or distribution step.
- Use the existing optional [local WebSocket server](markets-transport.md) for versioned streaming. Keep the original viewer protocol intact. Both transports should agree on the next sequence given the same cursor. A stream requires a snapshot cursor and never routes orders. The HTTP and CLI paths must work even when the pinned WebSocket library is unavailable.

## Read model

Expose `/v1/instruments`, `/v1/quotes`, `/v1/candles` and `/v1/updates`. The quote and candle replay position defaults to 240 of 720. Accept no future data beyond the requested position. A cursor binds the verified recording, the ordered symbol selection and the last delivered update. It detects mismatches, without granting privileges. Return a conflict requiring a fresh snapshot on invalid, stale-session or mismatched cursors. The same verified recording is one session across restarts.

Use BDT integer minor units and integer quantities. Indicate the SIM source and fixture time with an explicit offset. A historical simulation cannot establish the real feed's health or receipt time. Sessions replay a fixed four executions per minute per instrument. A bar is complete only when its last scheduled execution is included. Do not derive book depth from prints.

## Concurrent and returning readers

The [reader design](replay-readers.md) bounds simultaneous connections,
shares one quota and keeps historical reads independent. Index cumulative
shares and turnover by sequence. Reuse only completed bars and build any
forming bar from its verified prefix. Return detached rows to each caller.
The optional [watchlist client](../../dashboard/watchlist.py) keeps a private
checkpoint separate from the server and practice accounts. It needs a trusted
recording and an independently retained acknowledgement to detect rollback.

## Follow one watchlist through recovery

Keep the two recorded watchlists in their original order. Provide each with
its own update page based on the cursor at 255. Retain every existing sample.
Select the same group across Quotes and Updates. A candle belongs to the
group containing its symbol. Preserve that symbol until a user explicitly
chooses another symbol or watchlist. The response, path, CLI and Python SDK
example must all describe the same selection.

Before showing a match, apply updates 256 and 257 once each to copies of
the selected snapshot's quotes. Compare each last price, share count,
turnover in integer minor units and the returned cursor against snapshot
257. Check that the first update closes the forming minute and the next
starts a partial candle. Refuse inconsistent evidence. Show the watchlist
totals before and after recovery alongside the individual trades, with
controls to inspect both source snapshots. Keep historical health UNKNOWN.
Repeat the arithmetic independently in the extracted kit without a listener.
Check both symbol groups, copied examples, damaged recordings and layouts
down to 320 CSS pixels.

## Acceptance

Compare the beginning, interrupted and closing views with the original controller output. Reconcile the 3,600 executions against the minute bars. Withhold 256, observe 257 twice, freeze the client at 255, resume from its cursor and recover exactly once. Reject a request replayed under another session or symbol set. Test errors, invalid hosts and methods, bounded pagination, exhaustion and the CLI without a network. Track actual network and browser checks separately. No test here changes the [program ceiling](../../manifests/program.yaml) or resolves [U-009](../../manifests/unknowns.yaml).
