# Concurrent market replay and restart

2026-12-16 · P04-E02, P04-E03 · Proposed for engineering review · SYNTHETIC_REFERENCE

## Reader isolation

Keep the [v1 API](api-sandbox.md), exact pinned recording and loopback boundary. One process serves a single immutable recording. A long request from one local program must leave room for another reader. Retain a separate [shared admission policy](sandbox-access.md) per keyed process. Validate each complete request before charging its one admission. Never place a key, a header, a cursor or response data in an operational metric.

Bound the HTTP server to four concurrent connections and one request per connection. Close excess connections before parsing and count each refusal. Use a monotonic deadline from admission, including partial headers. A gradually arriving request cannot extend the budget. Reclaim capacity on disconnection, timeout, submission failure and handler error. On shutdown, stop admitting requests, revoke the SIM key, unblock pending I/O and join workers. There is no new listener, public endpoint or trust in a client's clock. A local overload can surface as a transport error. Preserve the SDK's single bounded retry before a response and no automatic retry for a refusal.

Test with connected local sockets and real HTTP parsers. Hold a partial request, serve a complete request in parallel, exhaust capacity, release it and continue. Check quota sharing, expiry between connection and admission, non-disclosure of request contents, shutdown and resource cleanup. A successful socket-pair test leaves TCP and WebSocket acceptance open.

## Read cost

Build integer cumulative volume and turnover per symbol, plus completed one-, five- and fifteen-minute candles once after verifying the tape. A quote at sequence N reads exactly the prefix ending at N. A candle response returns independent copies of complete bars and calculates the last partial bar from the requested prefix alone. Keep update pagination unchanged. Compare results with the original controller and a separate calculation at every sequence, including all interval boundaries. Report startup cost separately from repeated reads.

## Restart boundary

Keep v1 cursors opaque to callers. The Python client can check the protocol's public binding of the session, ordered symbols and inclusive sequence before accepting any successful response. This is a consistency check, not authentication. Preserve server refusal semantics on an invalid request. Reject impossible integer totals, malformed pages and changed scopes before returning data.

An optional local reader should retain a checkpoint independently of the API process. Accept whole pages only. On restart, verify the saved scope, recording and cursor, reconstruct the exact last accepted quotes and bars, and compare a fresh snapshot at that position before resuming. This includes a terminal checkpoint. Validate each subsequent execution against independently pinned synthetic evidence, including aggressor side. An invalid page, provider error or exhausted quota must leave the previous accepted view intact. Publication must survive process death without mixing an earlier cursor with later totals. Retain an independently known position to detect rollback.

Test with all five instruments, incomplete candles at interruption, changed payloads, duplicate delivery, missing frames, process death before and after checkpoint publication, competing writers, key expiry, rate limiting and replay through sequence 720. Synthetic feed health stays unknown. No real data source, entitlement or trade submission enters these paths.

### Checkpoint protocol

Run the reader in its own private directory on a trusted local POSIX filesystem. Share the existing locked file publication routines with retained SIM practice, but use different filenames and reject each other's directories. Retain only the ordered symbols, pinned recording identity, verified quote snapshot and a digest of the full one-minute chart. The immutable local tape can reconstruct every bar. Never persist an API key, account data or server responses outside this schema.

Supply the last independently acknowledged sequence as `after`, initially zero, and the inclusive target as `until`. Reissuing a request with the same range permits recovery of any verified intermediate page within that range, including a fully committed result whose reply was lost. Refuse a position below the caller's floor, above the requested target or from a different symbol selection. The file alone cannot detect replacement by an earlier valid checkpoint. Retaining the high-water mark outside the directory remains the caller's responsibility.

Initialize at sequence one, where the snapshot represents one trade per symbol. Reconstruct the expected prefix from the local recording, check the entire checkpoint byte for byte, then confirm its quote snapshot with the SDK. On each page compare the ordered trades to the recording and reconcile running quotes against a fresh API snapshot. At the requested stop compare every one-minute candle with the API before publishing the final page. Repeat the quote and chart checks even on a retry that already reached the target. A storage error after replacement is ambiguous. Reopen under lock and retry the same range.
