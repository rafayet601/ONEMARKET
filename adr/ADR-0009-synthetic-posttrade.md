# ADR-0009: Synthetic settlement and surveillance

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-14
Tasks: P02-E04-T01, P06-E01-T01, P06-E02-T01, P06-E03-T01, P06-E04-T01, P06-E05-T01, P07-E04-T01, P07-E05-T01
Supersedes: none

## Decision

Use a single completed SYNTHETIC_REFERENCE broker session as the offline input. Verify its intent, decisions, journal replay and output before calculating anything. Bind each case to the session and the content hashes of the two dated packs. No service activation, external messages or network. M3 historical depth cannot identify participants. Use private order outcomes and executions verified by replay for the synthetic scenario.

Key canonical trades by journal, source, business date and trade ID. Preserve exchange order and reject conflicting deliveries. Produce a gross obligation per unique execution, with paired cash and securities legs. No exemptions are defined. Rebuild trade-date positions from opening balances and compare every account and order with the broker. Independently track mock settled balances from the same opening balances. Apply both legs together only after both fixture confirmations match. Preserve a dated exception for failed or missing due confirmations. An intervening corporate action requires human review. Never mutate broker state. Use only explicitly listed synthetic business days. Test T+1 and scrip netting in isolation. U-005 through U-007 remain open.

Conduct surveillance as a separate read-only pass. Pattern thresholds belong to a dated pack. Correlate order entry, execution and cancellation by participant and resting side. Retain ordered source evidence and the journal digest in each case. These signals can generate false positives. No legal inference, sanction, routing or portfolio change is available. U-008 remains open.

## Consequences

An end-of-day run produces a deterministic canonical document and state digest. Separate as-of runs preserve earlier evidence. Synthetic callbacks describe only test outcomes. No inference is made about actual custody, banking, calendars or clearing. A reconciliation error refuses publication and requires the stop-line procedure for unexpected mismatches. An explicitly injected failure with a reconciled exception is a successful negative test.
