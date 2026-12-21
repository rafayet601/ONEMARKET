# M5 investor access and issuer disclosure review

2026-12-14 · SYNTHETIC_REFERENCE · DEV and SIM only

[Runbook](../runbooks/access-disclosure.md) · [Proposed ADR](../../adr/ADR-0010-synthetic-access-disclosure.md) · [Verification driver](../../tools/scripts/run_access.sh) · [Task ledger](../../manifests/status.json)

## December 20 recheck

The [reference dashboard](../runbooks/dashboard.md#reference-records)
shows access counts, simulated duration and filing versions and languages.
The projection tests use copies without the vault or filing series. They
verify that raw records and private hashes stay out of the dashboard and
reject invalid counts, types and language lists. The two tracking requests
measure visibility. A pending repatriation request still counts as visible.

The access suite in `build/certification/sim.l4__sz8d/access.log`
reproduced the pending, approved and rejected synthetic cases, including
a separate repatriation request still in review. The original and amended
filings replayed in both languages. The callback and amendment lineage
tests passed again in the [M6 result](M6-results.json). No partner status
or real filing was created.

## Results

Run `make run-access` from the repository root. The driver checks four access status digests and four language and version combinations. It compares each canonical signed filing on disk with its source, verifies the previous digest and checks the published text in both languages. SHA-256 values below cover canonical bytes without a trailing newline.

| Artifact | Result | SHA-256 |
|---|---|---|
| [Completed application status](../../tests/fixtures/access/expected.json) | Five signed partner decisions, one FX approval and one pending repatriation review | `b60de9a93b5147bb412060a317cfbf35fe57a036d86c4e9290b8002a020f60d0` |
| [Signed original](../../tests/fixtures/disclosure/original.json) | Published revision 1 remains retrievable after correction | `3fc0b54e582354f8a6c3bba27d1c13fb2393c6abef1758df5b184c0be61aefa6` |
| [Signed amendment](../../tests/fixtures/disclosure/amendment.json) | Revision 2 links the first digest and explains corrected facts in both languages | `4ff90f5cfba196234dcd0a7cab34f8e1bb1047b1e51b6f4b9bead4ce543171a3` |

### REQ-ONB-001

The [workflow tests](../../go/onboarding_mock/workflow_test.go) check every prefix of the journey and redelivery of each prior event. Identity alone leaves the application pending. Missing, altered, wrong-authority, unrelated, conflicting or stale responses cannot advance it. Separate tests cover rejection, withdrawal, expiry, wrong subject, missing consent purpose, raw account data, a corrupted vault and the delivery deadline to one nanosecond. A signed FX rejection leaves completed access intact. The independent repatriation request can move from IN_REVIEW to APPROVED. Ownership, decision times and request times remain visible.

### REQ-DISC-001

The [filing tests](../../go/disclosure_mock/filing_test.go) use correctly re-signed negative cases so that signature rejection cannot mask validation failures. They exercise issuer grants, concept uniqueness, complete facts, period and unit checks, balance through the signed integer limit, translation presence, wrong parents, version gaps, cross-series and cross-issuer amendments, concurrent writers and damage on disk. A third revision extends the chain. Replaying an old revision leaves the head unchanged. In-memory HTTP tests check English and Bengali reads, missing versions, traversal attempts and write refusal. [Storage and pack tests](../../go/internal/reference/document_test.go) cover permissions, links, duplicate keys, nulls, unsafe fields, independent pins and blocked draft packs.

### M4 follow-up

[The new regression](../../go/oms/batch_test.go) reproduced acceptance of unrelated dispatch evidence on both resume and completed-session verification for a batch with no routed orders. [The fix](../../go/oms/batch.go) rejects that evidence. The three M4 scenarios retain their [previous golden hashes](M4-evidence.md). No live trade or settlement discrepancy occurred.

## Verification and review boundary

- The local release checks passed 85 Go unit and 18 Go property tests plus 11 C++ unit and six property suites. The offline exchange, OMS, feed, embedded ClickHouse history, post-trade scenarios, investor and issuer replay, scale correctness checks, synthetic seed and contract checks passed. See `build/m5-final.log` and the final fixture rerun in `build/m5-retest.log`.
- A clean build from a 376-file snapshot repeated the 85 unit and 18 property Go tests, race run, all 17 C++ suites in both release and ASan/UBSan, seven local replica tests and both M5 workflows. The CLI rejected an unsigned callback, an orphan amendment and use above SIM. Local logs are `build/m5-clean-release.log`, `build/m5-clean-asan.log`, `build/m5-clean-lint.log` and `build/m5-cli.log`.
- The source snapshot SHA-256 is `7b9a255326a6244dbff4911958da89416eaf3b17a02755fb9ebf55f36b046c5f`. It predates this verification note and further concurrent simulator changes. After the broker command invocation changed, the live OMS, post-trade, access and filing regressions and both offline drivers passed again in `build/m5-live.log`. The full clean run applies to the snapshot.
- Go module verification and the full race run passed. The onboarding and disclosure packages covered 90.5% and 95.8% of statements respectively. Lint passed with 62 self-tests, 11 guard tests, Go vet, no-float checks, pin checks and ten ADRs. The repository has no history for an ADR comparison.
- The pinned local Gitleaks scanner passed seven tests and found no secrets in the final working tree. An earlier pass flagged four high-entropy mock account aliases. These were replaced with stub-assigned `SYN-REF-` identifiers and the relevant fixture callbacks were re-signed. No detection rule or scanner exception changed.
- [STOP-LINE 1](../incidents/STOPLINE-1.md) prevented `make test-integration` from starting Compose. Bootstrap also reported Docker unreachable. No stack startup, fresh image clearance, release SBOM or provenance is claimed.

Engineering and human acceptance remain pending. The ledger holds the five P08-E04 tasks at BLOCKED-STAKEHOLDER under U-005 even though the synthetic stubs run. Other M5 tasks are in REVIEW. U-010, external identity and partner integration, official taxonomy, service activation and production handling are outside this simulator. The repository has no initial commit or remote CI result. Hold M6 for the next checkpoint.
