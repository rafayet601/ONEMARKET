# Practice order history

P02 · Local SIM · SYNTHETIC_REFERENCE

An order's current status hides earlier partial fills and the link to its
replacement. Build `order_events` while projecting the verified portfolio
receipts into the practice snapshot. Keep the existing `orders` and `trades`
arrays unchanged, including their newest-first order. No extra journal,
controller fields or client timestamps are required.

Each event contains `kind`, `instrument_id`, `order_id` and the originating
receipt's `sequence`. Events run oldest first. The pair of instrument and
order numbers identifies one order throughout the session.

| Kind | Meaning | Additional field |
| --- | --- | --- |
| OPEN | A fresh routed trader order, even when it fills immediately | None |
| AMEND | The replacement order takes the new number | `replaces` identifies the previous order on that instrument |
| FILL | One execution against the trader's order on either side | `execution_id` links to the existing trade |
| CANCEL | A confirmed cancellation of a working remainder | None |

Walk requests in receipt order. Emit each new order or amendment before
its fills, preserving their execution order within the receipt. Continuous
book order numbers increase per instrument, so the larger of the two
execution order numbers identifies the incoming command. Resolve both
owners from the recorded buy and sell references. Execution IDs are opaque.
Exclude other accounts, refusals, retries and pending intents. Cancel all
and halt each contribute one cancellation per affected trader order in the
controller's request order. A halt with no remainder adds no order event.

Reject a broken sequence, duplicate order or execution, unresolved fill,
invalid side or owner, or mutation of a closed remainder. Keep the open
book digest check. Halt verification independently derives the cancellation
suffix and compares the whole snapshot. A refresh or retained restart
rebuilds the same history from the confirmed prefix. A reset starts empty.

## Inspection from the trading workspace

Open a read-only detail view from an order number in Open orders or History,
from a specific fill, or from the offline receipt. Follow both links of every
replacement on the same instrument. Show the current status and reserve
alongside a chronological list of accepted versions, individual executions
and canceled remainders. Identify the selected entry and receipt number.
The pinned session head identifies the displayed snapshot. No event time is
available in the practice receipts.

Before selecting a replacement chain, compare the instrument's chronological
fill IDs with its trades read from oldest to newest. Swapping two fills of
equal size must invalidate both traces even if the prices satisfy both
limits. Reconcile each version's fills with its recorded quantity and status
before showing a total. A replacement changes the working quantity. Do not count
the canceled remainder as an execution or add version sizes together.
Compute gross value, remaining cash or shares held and weighted mean price
using integer arithmetic. Round the mean half up to a minor unit for display.
When nothing has filled, show no mean price. Never mix a separate order,
account total or historical tape into these numbers. On a broken chain
withhold the affected details. Opening or dismissing the view changes no
order, account or practice receipt.

With the existing SIM controller and workers built, run
`ONEMARKET_ENV=SIM python3 -B -m unittest dashboard.test_order_history`.
