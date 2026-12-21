# OneMarket trading workspace

For a read-only watchlist, open **Markets ↗**. The [Markets drill](markets.md) replays 720 updates and shows what happens when one goes missing. That tab has no practice order or account access.

**SYNTHETIC_REFERENCE · SIM only.** Five fictional instruments trade against a seeded limit book in BDT. The calendar, times, issuer names, prices and rules are fixtures. No route to a broker or external exchange exists.

From the repository root, install the [embedded ClickHouse wheel](market-data.md#embedded-clickhouse) used by the [seeded journey](mvp.md). The offline file needs a modern browser with JavaScript enabled. The test command additionally uses Node's built-in test runner. There are no npm dependencies.

```bash
export ONEMARKET_ENV=SIM
make dashboard
```

Open `build/dashboard/OneMarket.html`. It contains verified simulator responses for one initial order, one optional change and cancellation of any remainder. Choose the best bid, midpoint or best ask, then 10, 50, 100 or 250 shares. Use **Reset practice** to try another order. Reloading also restores the opening account. The page makes no network requests.

## Practice a trade

1. Select **NEXA**, **Buy**, **Ask** and **100**. In **Review buy order** check the estimated fill at ৳128.45, the 20 remaining shares and the hold before confirming.
2. Check **Order receipt** and **Open orders**. The engine fills 80 shares for ৳10,276. The unfilled order reserves ৳2,569. The receipt stays on NEXA even when you change charts. The diamond in the book marks a level containing your order. The depth columns show price, shares at the level and cumulative shares within the seven displayed levels on that side.
3. Compare **Fills**, **Time & sales** and **Portfolio**. You hold 180 shares and have ৳12,155 buying power. Cancel the remaining 20 shares. The executed trade stays booked. Buying power rises to ৳14,724. The order history shows 80 filled, zero remaining and a canceled status.
4. Reset and try selling 250 shares from the 100-share opening position. Confirm the risk test and check **Rejected** for the reason. No shares or cash move.
5. Choose **Replay** on the chart. Scrub or play the tape at 1, 5 or 15 market minutes per second. Only completed minutes contribute to the prices, chart, watchlist and prints. Trading is locked until you return to practice. The historical tape has no intervening depth snapshots, so replay shows prints only.

The price chart supports 1, 2, 5 and 15 minute intervals, a line or candles, volume, a 20-bar moving average and a crosshair. Use keys **1–5** to select a symbol, **B** or **S** to select the side and **Esc** to leave the expanded chart. No shortcut submits an order.

## Trade against competing orders

Open **Order flow** in either dashboard. The [NEXA exercise](../architecture/order-flow.md) uses a separate 100-share position and ৳25,000. It never changes **Trade** or **Portfolio**. The initial book matches practice. A third account now trades against it. The same incoming orders arrive in each run.

1. Choose **Buy → Improve**. Check the ৳128.40 limit, one tick above the best bid. Select **Buy 100 at ৳128.40**. Switch between cumulative **Depth** and **Quotes**. The trade tape shows the incoming side and flags your executions in blue. **Pause** and the arrow let you inspect one step at a time.
2. At step 5, the simulator has filled 20 shares and then 30 at your limit. Another 50 remain open, with ৳6,420 held. **Keep queue position** waits for more sales. **Cancel 50 shares** leaves your first two fills intact and releases the hold. **Replace at ৳128.50** trades the remainder against 30 at ৳128.45 and 20 at ৳128.50. Follow order 17 to 23, check the ৳12,843.50 gross and confirm ৳12,156.50 buying power.
3. At the end, compare seven paths for that side. **Join** starts behind 1,340 shares at ৳128.35. Keeping the order fills it at steps 13, 15 and 17 for a total of ৳12,835. **Cross** fills all 100 at step 1 for ৳12,846, including 20 at the second ask. The ৳11 difference comes from this specific tape. The fixture does not estimate the probability of filling a real order.
4. Restart and choose **Sell → Join**. The original ask has 80 shares ahead, then 30 at the pause. Cancel and check that all 100 shares are available again.

The step counter marks the order of events. Playback speed changes only the display interval. Changing tabs pauses playback. Waiting at the decision generates no trade or new receipt. Advantage is the gross difference against the opening midpoint on executed shares only. An unfilled order has no advantage value. Fees, settlement, elapsed exchange time and realized profit are outside this exercise.

## Amend an open order

1. Start from a fresh session. Confirm a **NEXA** buy for **100** shares at the **Ask** of ৳128.45. Order 17 fills 80 and reserves ৳2,569 for the remaining 20.
2. Select **Amend** in the receipt or **Open orders**. Compare the current and proposed terms. **Reduce size** leaves 10 shares working, with ৳1,284.50 held. The initial 80 shares stay booked.
3. Before confirming, switch to **Buy at ask**. The next ask is ৳128.50. Buying the remaining 20 costs ৳2,570. The preview shows ৳12,154 buying power and zero residual hold.
4. Select **Confirm amendment**. **History** links order 17 to order 19. **Fills** shows the two prices. Total cost is ৳12,846. The portfolio now holds 200 NEXA shares including the original 100.

The local server accepts custom limits and multiple changes. Enter the new number of **open** shares, excluding previous fills. Limit increases use only available resources plus that order's old hold. A successful change receives a fresh number and loses queue priority under the synthetic price-time rule. A risk denial leaves the original working order, hold and queue position intact. The review stays bound to one instrument and one receipt even if another instrument has the same order number. An uncertain reply requires checking the original request.

The offline file offers two recorded alternatives per working order. For a single lot, the passive option moves the limit by one tick. The aggressive option caps its quantity at the opposite best level and available resources. Confirming either ends this choice. You can still cancel a resting replacement. See the [controller design](../architecture/order-amendment.md).

## Inspect a confirmed order

After the amendment above, open **History** and choose either #17 or #19.
The [order details](../architecture/order-history.md) combine both versions.
Check 100 filled shares at a weighted average of ৳128.46, a gross value of
৳12,846 and zero cash held. In **Fills**, select a specific execution to
highlight it in the same timeline. The receipt number shows when each
change was confirmed. The receipt section gives the session hash.

A canceled remainder releases the hold without increasing the filled
quantity. If order versions or fills disagree, the workspace withholds the
details. Reopen the verified session before relying on that history.

## Follow an order to settlement

Choose **Desk drill** in either mode. Its separate NEXA account lets you revisit seven recorded states. The [exercise](../../dashboard/scenario.py) uses the matching, risk and settlement programs. It covers one instrument because the synthetic settlement calendar does not cover the whole practice watchlist.

1. Start with 100 shares and ৳25,000. Bid for 100 at ৳128.40 inside the spread. Check the new best bid and ৳12,840 hold.
2. Process an incoming sale of 60 shares. The trade costs ৳7,704. The remaining 40 shares still reserve ৳5,136. Cancel them and check that the fill remains in history.
3. Sell 30 shares at ৳128.35. The proceeds are ৳3,850.50. An attempt to buy 200 more shares fails the buying power check without moving collateral.
4. Select **Close and settle**. **Gross settlement** opens at stage 5, with both trades settled, 130 shares, ৳21,146.50, no holds and no open exceptions.

### Replay the closing ledger

In **Receipt timeline**, select **1 Trade date**, then use **Next receipt** to step through the five records. **Previous receipt** goes back one stage. You can also select any stage directly. On a narrow screen the labels shorten to **Trade**, **Cash**, **Repeat**, **Buy** and **Sale**. Use **Tab** or **Shift+Tab** to move between controls and **Enter** or **Space** to activate one. The number keys are shortcuts only in **Trade**.

The trade-date position stays at **৳21,146.50 and 130 shares** throughout. The settled balances change only when both legs of an individual execution have been confirmed. The trade date is December 12, 2026. Stages 2–5 show successive deliveries on the December 15 due date.

| Stage | Recorded delivery | Settled cash | Settled shares | Settled trades | Pending | Open exceptions |
|---|---|---:|---:|---:|---:|---:|
| 1 · Trade date | None | ৳25,000.00 | 100 | 0 | 2 | 0 |
| 2 · Cash confirmed | Cash for both trades | ৳25,000.00 | 100 | 0 | 0 | 2 |
| 3 · Duplicate cash | Buy cash repeated | ৳25,000.00 | 100 | 0 | 0 | 2 |
| 4 · Buy settled | Securities for the 60-share purchase | ৳17,296.00 | 160 | 1 | 0 | 1 |
| 5 · Sale settled | Securities for the 30-share sale | ৳21,146.50 | 130 | 2 | 0 | 0 |

Under **Settlement receipts**, check **Cash leg** and **Securities leg** for the buy `C-123456-18-1` and sale `C-123456-20-1`. Before the due date, missing confirmations leave a trade pending. On the due date, a missing leg creates an open exception. **Reconciliation** stays **Matched** because the ledger accounts for each obligation, including unresolved ones.

Expand **Revision #… · SHA-256** and compare stages 2 and 3. The repeated cash confirmation has a new delivery ID, so **Receipt** changes. **Ledger state**, **Confirmations** and both settled balances stay identical. **Session details** also shows the selected revision digest.

The [receipt replay](../architecture/posttrade-recovery.md#desk-presentation) reads five fixed synthetic records. It cannot submit confirmations or move funds. **Restart** and **Replay from open** return to the opening book and leave **Trade** and **Portfolio** untouched. Closing the book again opens stage 5.

## Practice with custom prices

```bash
ONEMARKET_ENV=SIM make dashboard-local
```

Open `http://127.0.0.1:8765/` on the same machine. Use one trusted browser tab. Reloading retrieves the last confirmed portfolio and any outstanding receipt while the server runs. **Reset practice** starts a new session. Stop with Ctrl+C. Never expose or proxy the listener. The environment must permit loopback binding.

- Submit multiple limits and cancel individual remainders. A NEXA buy for 150 at ৳128.50 sweeps 80 at ৳128.45 and 60 at ৳128.50. The second price adds ৳3 to the immediate cost compared with buying all 140 at the best ask. Ten shares rest at the limit. Canceling releases ৳1,285.
- Before canceling those ten shares, post an ORBT sell for 50 at ৳86.50. In **Open orders**, review **Cancel all**. Verify the instruments, cash and shares before confirming. One simulator request cancels both remainders, preserves the two NEXA fills and restores buying power to ৳7,014. At 512 working orders, amend an existing order or cancel a remainder to open another slot.
- Post a bid inside the spread, then try selling into your own bid. The simulator rejects the crossing order. If a receipt is missing, check the original request before choosing **Retry original request**. A batch cancel retries as a single batch. New orders are blocked until recovery or reset. A stale session requires a refresh and a fresh review.
- This is a single-operator training session with a finite book. There is no background flow after the seeded quotes. Practice fills update the last price, the trade tape and a single post-history bar. Day P&L marks holdings at the last simulated trade plus trade-date cash, compared with the opening portfolio at the previous close. No fees, taxes or corporate actions are modeled. Practice does not settle at an external depository.

**Portfolio allocation** marks the five positions at their last simulated trades and includes trade-date cash. Select a symbol to return to its chart. **Working orders** shows the remaining buy and sell values at the limit prices. In the two-order example the screen should show ৳1,285 in buys and ৳4,325 in sells. Canceling both restores availability without changing portfolio value.

**Halt trading** shows how much cash and stock a halt would release across all symbols. Confirming cancels every working remainder and locks that practice session in one controller step. Fills stay booked. Review the portfolio or start a new session. **Cancel all** allows further trading. The desk reserves room for a halt at receipt 1,022, leaving the next step for the halt and the final controller slot for closure.

## Keep a practice session

```bash
ONEMARKET_ENV=SIM make dashboard-retained
```

Visit the same loopback address and check **Saved locally** and the receipt number. The temporary server above discards its archives on normal shutdown. The retained server keeps an owner-private directory at `build/dashboard/practice` and permits only one local writer. Use a trusted local filesystem supporting directory sync and locking. Cleaning `build` also removes saved sessions.

1. Place the NEXA order above. Before canceling, record the receipt number, two fills and ten working shares. Stop with Ctrl+C, repeat the command and refresh the page. The desk replays the controller archive and verifies the current receipt before accepting another request.
2. If the server stopped after saving an intent, the controller may already have committed it. A matching receipt restores the result. If only the intent exists, review **Check request** and choose **Retry original request** to send that exact request. Refreshing never submits it. An unresolved request blocks replacement and reset.
3. Confirm **Halt trading**. Restart again and verify the fills remain, the ten-share reserve has been released and the ticket is locked. **New session** rotates the active session. The old generation stays on disk. Allow space for each reset and archive the entire directory with the server stopped before removing saved data.
4. If storage verification fails, stop the server and preserve the directory. Investigate the local disk, permissions, current metadata and controller archive together. Do not edit the receipt, delete a tail or retry with a new order key to force progress. See the [recovery design](../architecture/desk-recovery.md) for the trust boundary.

The [local handler](../../dashboard/practice.py) requires the literal loopback host and same-origin JSON posts. `/api/session` reads the confirmed portfolio. Mutations include the receipt hash, `X-Practice-Session` and exactly one `Idempotency-Key`. Use the ticket key for an order or individual cancel, and `HALT/<head>`, `CANCEL_ALL/<head>` or `RESET/<head>` for controls. An exact late delivery can return the original disposition alongside the current portfolio. Reusing an order key with a different request fails. A reset rotates the session ID even when the opening hash repeats. These checks prevent stale requests across resets. They provide no user authentication. The server fixes the account, rule pack, executable and archive location.

## Read the reference journey

**Session replay** has its own synthetic account, seed `20261212` and reference dates. It never consumes practice orders.

### Recover a stale book

1. In **Session replay → Exchange**, inspect the bid and ask at update 4. Select **Simulate feed gap**. Reader one finishes. Reader two loses update 5 and receives update 6 on reconnect. Its last confirmed prices stay visible, with the sequence controls locked.
2. Select **Deliver late update**. The expected sequence advances to 7. Depth still carries a warning because the reader lost continuity.
3. Select **Recover from #10**. A fresh reader loaded the checkpoint and applied the remaining 11 updates. Confirm **Recovery verified** at 21. The ordered feed, recovered book and pinned final state all agree.
4. Select **Restart**, choose update 20 and repeat the gap. There is no later packet when CLOSE is missing. Recovery is still required.

The page displays [precomputed reader results](market-data.md#exercise-a-slow-subscriber). Each step reflects a verified historical book. The practice chart has its own minute tape and account.

### Reference records

| View | What to check |
|---|---|
| Trades | SIM-3 and SIM-7 total 70 shares and ৳710. |
| Exchange | 51 journal records, 21 feed events and 12 routed orders. A separate historical load sample identifies its own report hash. |
| Broker | 14 requests include one retry without a second posting and one insufficient-cash rejection. |
| Surveillance | Four labeled cases remain pending human review. Evidence uses exchange sequence numbers, distinct from feed sequence numbers. |
| Settlement | Trace each execution through both simulated legs on December 17. The ledger reconciles with zero exceptions. The reference client holds 60 shares and ৳410. |

From **Settlement**, choose **Start over**. **Trades** shows the same two
executions, **Exchange** returns to update 4 and **Surveillance** selects
the first case. Switching views normally keeps the selected case and any
unresolved gap. Neither action changes your practice account.

Open **Session details** in the replay to inspect the two other parts of
the verified journey. One synthetic application completed five simulated
approval stages in 600 seconds. Both FX and repatriation requests were
tracked. The issuer published an original filing and a linked amendment
in English and Bengali. Only aggregate counts, timing and languages appear
here. The viewer never opens the onboarding vault or filing archive.

## Reproduce and test

`make test-dashboard` builds the workers, runs two independently verified journeys, regenerates the [synthetic market](../../dashboard/market.py) and exports the HTML. It checks 3,600 matching-engine fills, 900 one-minute bars and 80 opening quotes. The 120 preset orders include 65 with cancelable remainders. Each outcome comes from the same controller used by local practice. The [evidence reader](../../dashboard/evidence.py) checks both runs against pinned proofs and omits identity records, private accounts and vault contents.

| Command | What it exercises |
|---|---|
| `make test-dashboard` | Python checks and the [packaged JavaScript](../../dashboard/test_app.js) with a small DOM adapter. The connected test uses the actual HTTP handler and streaming simulator over in-memory requests. Included in `make verify`. |
| `make test-loopback` | Repeats the JavaScript tests against a temporary loopback listener on a dynamically allocated port. Requires permission to bind locally. |
| `make test-browser-offline` | Check all three packaged pages in Chrome without binding a listener. The retained desk uses recorded SIM replies. |
| `make browser-review` | Open `build/verification/BrowserReview.html` and keep the tab active. It runs the same offline assertions at five widths. Generating the file proves only that it was packaged. |
| `make pilot-evidence` | Collect and verify [all six local checks](pilot-evidence.md), including the real loopback paths and both Linux recovery trials. |
| `make test-browser` | Runs the loopback target and then checks the offline HTML and a recovered partial fill through a halt at 1440, 1024, 768, 390 and 320 pixels in Chrome or Chromium. The layout test replays two simulator responses inside temporary browser frames. CI requires both stages. |
| `make bench-dashboard` | Runs the [paired controller benchmark](../certification/continuous.md#connected-practice-benchmark). |

If the review reports that the tab was hidden, bring it into view and
reload. Markets checks all five layouts before starting the simulated
disconnect. The viewer suspends reconnects in the background. Verify
that the title reads **3 of 3 sections passed** after the last check.

For human acceptance, inspect desktop and narrow layouts, focus navigation, chart crosshair, touch scrolling and the loopback flow above. Docker release and production reviews remain separate. See [M6 results](../certification/M6-evidence.md) and [image remediation](../architecture/image-remediation.md).
