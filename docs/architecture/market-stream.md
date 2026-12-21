# Five-symbol SIM market replay

P04-E02 · P02-E05 · Design for review · SYNTHETIC_REFERENCE

## Source and scope

Only `ONEMARKET_ENV=SIM` may project [the local market](../../dashboard/market.py). The caller runs `build_market()` first. It checks the paired order receipts and the 80 resting orders, then replays the private controller archive. Its portfolio head identifies the final receipt. The projection never obtains credentials, opens connections, accepts external data or submits orders. It grants no real market access or display rights. It remains separate from the single-instrument [historical feed exercise](feed-recovery.md).

Keep the source intact. Verify the complete fixed catalog before exposing any prefix. Require the sessionctl source, fixture date 2026-12-12, synthetic label, effective risk limits and one consistent lowercase SHA-256 receipt head. Check the five issuer identities in their original order, previous closes, and all 3,600 execution IDs, sides, integer prices, quantities and fixture times. The incoming order number is twice the one-based print index within each instrument. Reduce each group of four executions to a minute OHLCV bar, then reconcile the full-session figures. The final book has eight price levels per side, one tick apart and strictly outside the last price. Require positive whole lots, including the two smaller NEXA asks.

Also pin the complete input encoded as compact, sorted JSON. Its SHA-256 is `5e2e1137739318ad597b659116ce801b6a8b97c5d8b2e8c3eb7fa43c406104a5` for portfolio head `9769021822ad7bff7256425d5639d59b32faef8a70e6685a15d7649811f64f26`. This catches coordinated edits that preserve internal arithmetic. A fixture revision needs independent replay and review of the new pin. The pin cannot replace controller verification.

## Read model

`project(market)` creates a plain JSON object with schema `onemarket.sim.markets.v1`, label, date, receipt head, symbols, frames and final depth. Symbols contain just symbol, name and previous close. Each of 720 frames holds a fixture second of day followed by five price, quantity and aggressor side triples in catalog order. Each minute has updates at seconds 1, 17, 36 and 56, starting at 10:00. One price tick unit equals one BDT minor unit in this fixture. Times carry no real venue or transport meaning.

The caller keeps the complete projection private and passes it unchanged to both readers. `snapshot(tape, n)` returns the metadata and first n frames with kind `snapshot` and sequence n. `tick(tape, n)` returns only kind `tick`, head, sequence, frame n and depth. Both accept exact integers from 1 through 720. Depth is null before 720 because the simulator placed its quotes only after matching every trade. At 720 the last frame includes the five verified books in symbol order. Never infer earlier depth, future prices or volume. Responses own their nested arrays.

## Verification

From the repository root with the local SIM workers already built, run `ONEMARKET_ENV=SIM python3 -B -Werror::ResourceWarning -m unittest dashboard.test_market dashboard.test_market_stream`. The tests compare every frame and the final depth to a freshly replayed SIM session. They reject malformed identities, clocks, numeric types, price or quantity increments, inconsistent summaries, altered books and coordinated edits. They check sequence boundaries, isolation of returned data and refusal outside SIM.

For this fixture the projected tape occupies 74,838 bytes in compact sorted JSON with SHA-256 `95f15b6a083fe041fe83e296a8bfec0531d634fb289b1c71e4b1ba000ea5f4f4`. The largest snapshot and tick measured 74,871 and 1,323 bytes respectively, before any transport framing.
