# Optional access control for the SIM replay API

This exercise adds an opt-in keyed mode to the [local HTTP sandbox](api-sandbox.md). The default sandbox stays keyless. A key has no meaning outside its server instance and gives no rights to external data. The loopback, request validation and SIM restrictions still apply.

## Lifecycle

Create one `Access` instance per keyed server. In SIM, `issue()` returns `om_sim_` followed by 32 random bytes encoded as 64 lowercase hex characters. Retain only the SHA-256 digest. Deliver the value once to the local operator and keep it out of URLs, logs, files, examples and browser assets.

Issuing another key replaces the previous one and resets the quota. A key expires exactly one hour after issuance on the monotonic clock. Requests cannot extend its life. Revocation clears the digest and quota even during shutdown. An expired or revoked server stays locked until another key is issued. Restarting creates an empty instance.

## Request checks

After local request checks and before replay, pass every Authorization header value to `authorize()`. Accept exactly one `Bearer <key>` value. Compare digests in constant time. A missing, malformed, wrong, revoked or expired key gets the same `401 invalid_key` response and consumes no quota.

Allow 60 admissions per rolling minute by default. Under one lock, discard admissions at least 60 seconds old, check capacity and record an accepted request. Count admissions even if route validation subsequently fails. At capacity return `429 rate_limited` and the positive whole seconds until the oldest admission expires, rounded up for `Retry-After`. A refusal leaves the window unchanged. Rotation and revocation stop future admissions without canceling a request already admitted.

Keep this state separate from the deterministic session, cursors and fixture clock. Exercise exact expiry, staggered quota boundaries, concurrent admission, rotation and revocation with an injected monotonic nanosecond clock. No listener or external account is needed.
