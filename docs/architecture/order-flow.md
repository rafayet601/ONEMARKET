# Interactive order flow • SYNTHETIC_REFERENCE

## Design for review

Give a trader a reproducible way to see price priority, FIFO and the opportunity cost of waiting. Keep this activity isolated from the ordinary ticket, saved accounts and historical market. Use NEXA's verified practice depth, a 100-share manual buy or sell and three entry limits (join, improve one tick or cross). Run a fixed two-sided sequence of competing marketable limit orders from a third participant in the existing SIM. At a common checkpoint, a working trader may keep their place, cancel the remainder or replace it with a marketable limit. Playback advances only the precomputed tape and pauses for user decisions. Every path uses the same external instructions.

Use the real Go session controller, C++ risk and matching path, sealed archive verification and independent final replay. Derive depth, executed trades, shares ahead, holds and available resources from confirmed records. Reject inconsistent paths, future leakage into displayed state or calculations with fractional money. Compare actual gross against arrival midpoint using signed minor units. Do not assume settlement or realized profit. Keep the archive temporary and ship a self-contained, bounded read-only projection. Test determinism, decision boundaries, FIFO partial fills, price improvement, full execution, canceled holds, replay integrity, responsive controls and isolation from the user's practice session. Neither a network service nor a trade route is needed. This work grants no release authority.

## Receipts and replay

P02-E01 and P02-E05 · SIM only · REVIEW

[Generator](../../dashboard/flow.py) · [Independent audit](../../dashboard/test_flow_audit.py) · [Trader walkthrough](../runbooks/dashboard.md#trade-against-competing-orders)

1. Verify the source label, instrument, date, historical head, closing price and regenerated book. Seed a fresh single-instrument archive with the original maker, a manual trader and one participant for the fixed tape. The last participant must consume liquidity without leaving a working order. Every request goes through the existing controller.
2. Use the same 15 external requests for both sides and every choice. Step 0 is the seeded book and step 1 is the entry. Four incoming orders lead to the decision at step 5. If the trader waits or is already filled, step 6 keeps the previous receipt and clears the incremental prints. Cancel and replace each commit one new wave. The final eleven incoming requests complete the tape.
3. Verify the opening hash, sequence, previous digest, submitted wave, stored bytes, decision, rule identity and trade priority. Check the book's open-order digest and recompute account balances. Require a new process to reproduce the terminal receipt of every path. The [audit](../../dashboard/test_flow_audit.py) independently reconstructs each path from controller replies and compares depth, queue position, prices, cash, shares and holds.
4. Render only the chosen prefix through the decision. Show the alternatives for that side after completion. The HTML contains all projections, so anyone inspecting the file can read the outcomes in advance. There is no server enforcement of hidden information. The player's clock does not measure order latency.
5. Use integer BDT minor units throughout. Buy advantage is executed quantity times the opening midpoint less gross value. Sell advantage reverses that sign. Unfilled shares never contribute. The separate settlement exercise remains under **Desk drill**.
