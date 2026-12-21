# Read-only Markets view

P04 and P02-E05 · SIM design · SYNTHETIC_REFERENCE

## Scope

Keep this page separate from the trading workspace and practice accounts. Show the five fictional instruments from the [synthetic market](../../dashboard/market.py), the fixture date and the clock of the last accepted event. Label the page SIM and read-only throughout. A complete session means the end of this recording. It conveys no exchange hours, live validity or trading authority.

The build supplies one local stylesheet, one data block, the renderer and a separate controller. The offline page disallows connections. The socket page permits only the exact local WebSocket origin supplied by the build. The renderer has no transport, order entry, storage or playback timer. Its buttons expose actions to the controller through `data-market`. No third-party scripts, fonts or images are needed.

## What the page can show

The controller passes a single accepted view to `renderMarkets(view)`. Before the first snapshot, use explicit waiting or unavailable states. Display each symbol's last trade and change from the previous price. Compute breadth by counting advances, unchanged prices and declines across the received symbols. Sum the supplied integer volumes and turnover in BDT minor units. Keep integer price and quantity values for labels and use ratios only for display geometry and percentages.

The selected symbol drives the session quote, the price and volume chart and recent executions. Use only the supplied one-, five- or fifteen-minute aggregates. Label the latest candle separately from the session values. Put the newest received execution first and label the incoming side. No depth history accompanies the prints. Show the supplied best-first bid and ask levels only at update 720. Never infer intervening levels from the tape.

## Replay and interruption

In offline mode, allow pause, play, speed selection, restart, a jump to the final snapshot and a simulated gap while two updates remain. In socket mode, the local source sets the pace. Offer a reconnect after a gap or disconnection and a restart at completion. A stale view must label the frozen picture and expose the recovery action. Selection and aggregation can inspect the accepted data during a pause without advancing the sequence.

Keep controls mounted so keyboard focus survives successive updates. Announce status changes independently of the clock. On narrow screens keep all five symbols selectable, reduce chart label density and stack secondary panels. Acceptance should exercise the initial snapshot, stable focus during replay, a gap and explicit recovery, final depth and restart, unavailable transport, and horizontal fit down to 320 CSS pixels.

## Inspect a candle and step through the tape

Before changing the renderer, define two independent positions. Replay owns the
verified prefix of the recording. The chart can temporarily point at or pin one
bar within that prefix. Moving the chart cursor never seeks the tape, changes a
session quote, or sends a request. While following, preview a bar on mouse move
and clear the preview on leave. Click or tap to pin. Use the focused chart as a
one-based slider with arrows, Home and page steps. End, Escape or the Latest
button restores following. Show the selected time, OHLC in BDT and share count,
including on narrow screens. Use the four prints per minute in this fixture to
label a forming bar Partial until its final update. Keep the close crosshair
separate from the last price marker. Preserve pins during redraw, gap recovery
and forward playback. Clear them on symbol or interval changes, rewind, restart
or loss of data.

The offline Previous and Next buttons change the prefix by exactly one update
from 240 through 720. Step only when paused, with Previous also available at
completion. Rebuild the prefix for backward steps so depth disappears immediately
before the final update. Disable steps during playback and gaps. Hide them for
socket readers. Keep recovery actions keyboard accessible as controls change.
Use a single outstanding reconnect even on repeated clicks. Provide previous
and next candle buttons so touch readers can select one dense bar at a time.
Track an unpinned mouse preview by screen position as the plot rescales.
Show reconnect progress and distinguish a reverified snapshot from actual
forward progress on the socket. A repeated update earns no watchdog reset.
Exercise controller boundaries and the rendered interactions independently,
then check the integrated page from 320 to 1440 CSS pixels.
