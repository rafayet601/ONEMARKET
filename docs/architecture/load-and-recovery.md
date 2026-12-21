# Multi-instrument load and recovery

P01 simulation extension | SYNTHETIC_REFERENCE | Proposed | 2026-12-14

## Decision

Route bounded waves on one thread. All offers in a wave enter their instrument queues before the first dispatch. Drain in deterministic round-robin order before offering the next wave. Reject excess traffic before it can mutate a book. Keep per-instrument FIFO, independent order and command namespaces, and a tag for every offered input including refusals. The wave is a scripted arrival contract. Late waves keep their original due times in the load test.

Use the same C++ router in two experiments.

* In a durable scenario, simulate the route privately, partition the admitted commands into scripts and run the actual exchange journal writer per instrument. Match every predicted outcome and fill to the independently replayed journal. Use a distinct deterministic seed for each stream. Only publish a bundle after all journals verify. A refusal is a private admission result, never a match or acceptance. No cross-instrument order, atomic trade, broker entitlement or shared-collateral promise is made.
* In a sustained test, offer the same reproducible stream at fixed deadlines and include session turnover in elapsed time. Each block is an independent bounded script with empty books at both ends. No ID or deduplication state is evicted from a live book. Measure scheduled arrival through dispatch completion, explicit refusals, backlog drain and per-instrument results. Check every response. Separate hot-symbol overload from a balanced case and from bursts with enough capacity.

The journal sync policy is an operational choice. Compare single-command and bounded commits using identical inputs, actual flushes and independently verified final bytes. Apply grouping to precomputed offline broker scripts only, leaving the exchange CLI default conservative. The offline broker uses up to 64 groups per sync because all inputs are available before dispatch. Segment and snapshot boundaries force earlier syncs. Broker fills require a verified replay after the final durable mark.

Run the failover drill with a pinned bundle, explicit takeover, an attempt by the old writer and byte comparison of recovered output. A local single-host authority fences publication in this drill. No distributed consensus, network partition guarantee, production promotion or change to ADR-0005 journal epochs is implied. U-002 and U-004 remain open.
