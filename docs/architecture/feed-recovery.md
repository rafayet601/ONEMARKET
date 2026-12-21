# Bounded replay and market data interruptions

P04-E02, P04-E03, P04-E04 and P02-E05 · Draft SIM design · SYNTHETIC_REFERENCE

Follow [ADR-0008](../../adr/ADR-0008-synthetic-market-data.md). Only a verified private local archive and its separately held manifest pin can supply the reference book. A replay is never live-valid. Keep the historical grant, rule pack, full history digest, count and exact terminal state check. Change the file reader to stream records through a bounded buffer. No successful prefix, even a partial view, may be returned before checking the complete archive. Retain the embedded ClickHouse path as an independent cross-check.

Expose a diagnostic `observe` mode on the existing C++ reader. One canonical input envelope yields a compact observation containing the next expected sequence, queued count and a sticky gap flag. There is no book in an observation. Complete contiguous input with CLOSE yields the same terminal state as normal replay. A dropped tail, out-of-window event or conflicting duplicate fails without a terminal state. Late packets cannot remove a gap. All recorded observations are historical diagnostics.

Run a fast subscriber and slow subscriber against the same verified archive. Bound the latter's queue and count the overflow, leaving the fast stream unaffected. Stop publishing depth at the first loss. Force independent recovery through a trusted checkpoint plus ordered suffix or the full file. Check the recovered digest against both the fast reader and pinned state. Exercise loss at every source sequence including CLOSE. Measure reader timing separately from the display and label the finite local exercise.

The trading UI may replay the resulting ordered snapshots, show a missing sequence and the last confirmed depth, then explicitly recover. A gap does not reveal future fills. The reference account cannot mutate practice holdings. Do not open a socket, accept an unlicensed feed, change a golden fixture, clear a hold, or enable automated submission.
