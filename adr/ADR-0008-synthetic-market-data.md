# ADR-0008: Synthetic market data and historical replay

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-14
Tasks: P04-E01-T01, P04-E02-T01, P04-E03-T01, P04-E04-T01, P04-E05-T01
Supersedes: none

## Decision

SYNTHETIC_REFERENCE only. Project an independently sequenced stream from a verified M1 journal. One stream covers one script, business date, rule hash and instrument. Emit a removal for a cancellation or replaced resting quantity, a trade decrement per resting fill and an addition for any incoming remainder. Finish with CLOSE, even if no order rested. Quantities are unsigned magnitudes in signed integer fields. Preserve root correlation. Never publish account, command or order identifiers.

A C++ consumer aggregates price levels. It accepts contiguous ticks, ignores identical duplicates and stops on conflicting identities. Any hole, including missing CLOSE, invalidates playback. Bound pending packets and reject malformed, crossed or regressing state. Late arrivals alone cannot clear invalidity. Explicit recovery uses a pinned snapshot plus the complete ordered suffix or a full replay. The last logical time, sequence, stream identity, trade totals and both sides in best-first order define canonical state. No historical result is live-valid, even after successful recovery.

Keep the source journal authoritative. Retain immutable canonical tick lines and a checkpoint in an offline archive with a separately held manifest digest. A local ClickHouse projection can serve ordered historical reads, subject to the same digest checks. Pin replay scope by synthetic principal, instrument, business date and market rule. The local fixture trusts its invoking user and filesystem. It grants no redistribution rights. U-001 and U-009 stay blocked for any external use.

## Consequences

Finite sessions allow detection of trailing packet loss without wall clocks. Replay does extra verification work to avoid trusting a modified checkpoint. This profile covers REQ-MD-001 and REQ-ORD-001. It supplies no continuous feed, latency certification or automation input. No external service is required.
