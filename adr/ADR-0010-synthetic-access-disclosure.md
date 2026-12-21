# ADR-0010: Synthetic investor access and issuer disclosures

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-14
Tasks: P08-E01-T01, P08-E02-T01, P08-E03-T01, P08-E04-T01, P08-E05-T01, P09-E01-T01, P09-E02-T01, P09-E03-T01, P09-E04-T01, P09-E05-T01
Supersedes: none

## Context

REQ-ONB-001 reserves decisions to external authorities. REQ-DISC-001 requires immutable originals and linked corrections. Both workflows run offline in DEV or SIM with SYNTHETIC_REFERENCE data. U-005 precludes a real depository adapter. U-010 precludes production handling of sensitive records.

## Decision

Keep the two workflows independent. Use canonical JSON, dated draft packs and separate local pins for trusted synthetic keys and rules. Verify Ed25519 signatures over domain-separated canonical messages. Only test code constructs synthetic signing keys. The CLI has no approval or signing operation.

For each application, preserve a private consent and document record with synthetic identifiers. Bind callbacks to its digest, the stage, request, owner, decision and time. Enforce one authority per stage. Stop on refusal, withdrawal or expiry. Only completed checks permit tracking a new FX or repatriation request. Keep ownership and request times visible without exposing identity documents or account references. A replay may extend a valid history or repeat existing evidence. It cannot replace prior events.

For each issuer series, validate signed sources against a pinned synthetic taxonomy and a dated issuer grant. Require a consistent entity, period and unit, integer facts, balanced totals and both publication languages. Store the canonical signed source as the publication record. Each correction signs the previous record digest and increments the revision. Validate the whole lineage on reads and writes. A read-only local API serves the requested version or the latest in English or Bengali.

## Consequences

Directory locks serialize writers. Sync and publish each immutable record without replacement. A crash may leave a valid prefix which can be replayed. Private filesystem permissions, input validation and synthetic tokens bound the simulator. A local operator with write access to trusted configuration or storage remains outside the trust model. There is no real identity verification, money movement, regulatory taxonomy, approval, network listener or service activation.
