# Multi-instrument simulator routing

2026-12-14 | SYNTHETIC_REFERENCE | P01 engineering review pending

One offline session supplies a fixed map of positive instrument IDs to validated market rules from the caller. Each instrument owns one M1 book and a bounded FIFO of 1 to 4,096 slots. Order and command IDs are local to that instrument and session. A fresh session requires a fresh router. The load driver drains the previous session and checks conservation before rotation. No live orders or receipts move between sessions.

One thread offers commands and dispatches one command per call. A newly nonempty instrument joins the tail of the ready queue. After one turn it rejoins the tail only if work remains. No instrument is listed twice. A continuously backlogged instrument gets one turn within each round of active instruments. FIFO within an instrument preserves price and time priority. A turn counts commands, so a command producing many fills can take longer. Scheduling depends only on the sequence of offers and dispatches. The caller's tag is opaque and has no effect on matching.

Only `Queued` reserves a FIFO slot. Unknown instruments, malformed commands, full queues and exhausted unique-ID budgets are rejected before mutation of the book. The limit counts distinct pending and already processed IDs together. A retry or conflicting use of an existing ID can still queue with space available. Both get the original book's idempotency check in dispatch order. Tick, lot and price decisions remain in the original book, so they consume a command ID and reproduce on replay.

Queue storage is allocated at construction. Until a queue could exhaust the book's 4,096 distinct command IDs, a simple upper bound suffices. At that boundary track the distinct IDs filling the remaining slots in a sorted vector. The original book still allocates orders, receipts and fills. There is no hard real-time guarantee.

This router is an in-memory simulator component. An admission or dispatch result carries no durable acknowledgement. The caller must verify the independent per-instrument journals before publishing durable results. M1 scripts have a separate 4,096 command length cap that includes retries. Use distinct stream identities for each journal. This component handles neither shared broker collateral nor participant access.
