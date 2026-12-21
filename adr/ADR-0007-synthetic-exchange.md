# ADR-0007: Scripted synthetic exchange

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P01-E01-T01, P01-E02-T01, P01-E03-T01
Supersedes: none

## Decision

This offline DEV/SIM fixture runner implements SYNTHETIC_REFERENCE only. It opens no service business date, activates no pack and accepts no licensed protocol. A run covers one instrument and a fixed script. GENESIS pins the script, synthetic market pack, logical clock and seed. The script also pins the pack hash. Commands use unique positive integer IDs. Equal command retries yield a duplicate receipt without a second effect. Reuse with a different body is rejected. Order identifiers cannot be reused.

A limit crosses at the oldest resting order at the best eligible price. A replace cancels all remaining units and submits the new remaining quantity with fresh priority on the original side. Invalid replacements preserve the old order. In each group the outcome precedes zero or more executions. Count submitted units on each side, so submitted = resting + canceled + twice executed. A bounded script and bounded quantity cap keep this identity in signed 64-bit range.

Apply ADR-0005 with a single locked directory and deterministic regeneration. A replay must prove the entire stored stream against the pinned script, including headers, checksums, record bytes and zero padding. A resume may complete a valid unacknowledged prefix and continue that exact script. Refuse ambiguous writes. Compare snapshots against independently reconstructed state before trusting them. The extra prefix work sacrifices fast restart to detect forged snapshots. Hash comparison with an independently held golden value detects coordinated changes to script and journal. This provides no signing authority.

## Consequences

Network ingestion, multi-instrument routing, participant authentication, throughput measurements and active rule resolution are outside this fixture profile. The default synthetic script and expected results are versioned together. All custom scripts remain synthetic.
