# Trading desk restart and halt

P02-E05 and P07-E03 · Draft SIM design · SYNTHETIC_REFERENCE

The dashboard has one local trusted operator. The [portfolio controller](portfolio-stream.md) owns order sequencing, the risk decision and settlement inputs. The operator can opt in to keeping sessions across server exits. The ordinary offline file and disposable practice server retain their existing lifetime. The browser cannot choose a directory, executable, account, generation, rule set or next receipt.

## Commit and recovery boundaries

- Lock one owner-private local directory for the lifetime of the server. A new session gets a fresh generation. Keep previous generations on reset. Publish a new current pointer only after the opening file, initial controller record and directory entries have been synced and checked.
- Keep a canonical record outside the numbered archive containing the session identity, market and opening fingerprints, confirmed sequence, confirmed receipt, last request and any pending intent. Sync an atomic replacement containing the exact validated intent before sending it to the controller. After the controller's durable acknowledgement and reconciliation, sync a second replacement containing its new receipt before replying to the operator. A failed metadata publication fences the server until restart.
- On restart verify the retained opening, archive chain, last request and independent pointer. Use a new controller to replay and compare every record. A confirmed prefix can have at most one additional record. Accept it only for an exact pending request. When that request was never committed, show it as unresolved and permit only explicit retry. Startup never creates an order. Conflicting tails, rollback, invalid storage or different fixtures prevent service. Repeat delivery of the last request must preserve the same fills, reservations and receipt.
- A session halt is a single controller wave that latches the synthetic kill and cancels every working trader remainder. Maker quotes stay in the book. Protect halt capacity at admission. The terminal state survives refresh and replay. Only an explicit new session can start trading again. No simulated halt applies to a real account.

The trust boundary includes the private local filesystem and its operator. A checksum detects accidental damage. It cannot authenticate an operator or detect coordinated replacement of both journal and retained pointer. Process-kill tests measure local restart only. Hardware power loss, distributed ownership, remote replication, authenticated operator identity and live trading are outside this exercise.

## Exposure and execution preview

The portfolio partitions equity into trade-date cash and each position marked at the last simulated trade. Working buys reserve cash already included in equity. Working sells reserve shares already in the marked positions. Show the two remaining limit notionals separately from equity and from each other. They are contingent and may never execute. Only the immediate portion of an order contributes to the displayed cost of walking the book. Compare each fill with the best opposite price at review time in integer minor units. Rejections and unfilled quantities have no estimated execution cost.
