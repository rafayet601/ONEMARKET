# OneMarket broker pilot

**Synthetic desktop rehearsal** · No sponsor or external pilot has been confirmed.

Can a support team tell whether an unchanged quote reflects a quiet market
or a stalled feed? This private rehearsal uses five fictional symbols.
The [introduction template](broker-inquiry.txt) describes the scenario.
Any external invitation requires separate approval.

## A 20-minute desktop demonstration

Prepare the [standalone SIM kit](../runbooks/developer-api.md#run-the-standalone-kit) locally and check the six file hashes before presenting. The recorded pages need no network connection. If the technical lead wants to reproduce the recovery, run the included Python example on the presenter’s machine and compare the result with **Developer → Quotes → #257**.

1. **5 minutes.** Ask how staff investigate a stationary price. Open the [offline SIM replay](../runbooks/markets.md) at update 240.
2. **10 minutes.** Simulate a gap. Show the stale warning and frozen chart. Recover to 242. NEXA stays at ৳125.75 while its two trades add 1,710 shares. At the final snapshot, compare the chart and volume with an uninterrupted replay.
3. **5 minutes.** Ask the broker to name a technical lead, choose one support question and agree on a review date.

**Proposed pilot.** In one follow-up screen share, check whether the reviewer spots the interruption and verifies matching prices, volume and candles after recovery. Ask whether the team would pay for software and support.

The exercise requires no installation at the broker, system access, credentials, orders or customer data. Any deployment needs separate review. The [distribution proposal](../architecture/dhaka-data-api.md#two-commercial-paths) requires its own written data rights.

## Private rehearsal checklist

**SIM · SYNTHETIC_REFERENCE.** Open the verified kit’s `Markets.html` in a
visible tab. Choose **NEXA** and **1m**. Keep playback paused and use
**Latest** if a candle is pinned. Compare
**Volume · shares** across all five symbols with the totals below.

| Check | Action | Expected result |
|---|---|---|
| [ ] Start | Select **Restart replay** | **Offline SIM**, **Paused** at 240, 1,689,010 shares, NEXA at ৳125.75 |
| [ ] Gap | Select **Simulate gap** | **Stale** at 240, unchanged totals, warning about 241, **Play** disabled |
| [ ] Recover | Select **Recover** once | **Paused** at 242, 1,701,230 shares, **Recoveries 1**. NEXA still reads ৳125.75. Its latest partial 11:00 candle shows 1,710 shares |
| [ ] Compare | Select **Jump to final snapshot**. Repeat from **Restart replay** without a gap | Both finish at 720 with 4,961,260 shares, NEXA at ৳128.40 and a 9,320-share closing candle |
| [ ] Disconnect | **Restart replay** → **Simulate disconnect**. Check **Stale** at 240. Select **Recover** | The duplicate 240 is ignored. Playback pauses at 241 with 1,694,750 shares and **Recoveries 1** |

Stop on a failed file check, advancing stale data or any mismatch. Record
the first difference before resetting. **Restart replay** returns to 240
and clears the recovery count. Use a fresh verified kit if a file changed.

The offline disconnect runs in memory. Record the [separate browser
WebSocket test](../runbooks/markets.md#optional-websocket-exercise) only
from its own run. It freezes at 241 and resumes to 242 over loopback.

**Private observation** · Date and browser _____ · ZIP SHA-256 _____ ·
Reviewer’s first sign of interruption _____ · Observed update and volume _____
· First difference _____ · Offline result _____ · WebSocket evidence path _____
