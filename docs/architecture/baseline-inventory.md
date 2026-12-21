# Baseline inventory

Design for P00-E01. Status: Proposed. Covers this repository only, as of 2026-12-14. It says nothing about systems at DSE, Nasdaq, CDBL, banks or BSEC. Inventory of the DSE estate is human work, tracked by U-001 to U-010.

## Components

| Path | Owner | State |
|---|---|---|
| `cpp/common` | cpp-hotpath | envelope, identifiers, fixed point, hashing and PRNG library |
| `go/common` | chief-architect | the same library in Go |
| `go/internal` | platform-sre | environment ceiling, canonical input, verification and private archives |
| `cpp/exchange_sim` | cpp-hotpath | offline C++ books, bounded router, fixture gateway, grouped journal writes, snapshots and replay |
| `cpp/risk_gateway` | cpp-hotpath | offline C++ second risk check |
| `cpp/md_reconstructor` | cpp-hotpath | sequencing, aggregate depth, gap detection and checkpoint replay |
| `cpp/bench` | cpp-hotpath | single-book diagnostics and four-instrument open-loop runner, timed tick processing and checkpoint recovery |
| `tools/recovery` | platform-sre | offline sealed-journal replicas, promotion and fencing tests |
| `go/oms` | broker-oms | synthetic reservations, batch routing and recovery |
| `go/reference_data` | broker-oms | empty |
| `go/settlement_mock`, `go/surveillance`, `go/posttrade` | posttrade, cpp-hotpath | gross obligations, portfolio reconciliation and review cases |
| `go/onboarding_mock`, `go/disclosure_mock` | investor-access, issuer-data | signed investor workflow, consent vault and bilingual filing history |
| `contracts/` | chief-architect | envelope, command, outcome, market tick and trade schemas, samples, test vectors. `authorized/` holds no specification. `openapi/` and `proto/` hold only a README. |
| `adr/` | chief-architect | ADR-0001 to ADR-0011, all Proposed |
| `config/` | not recorded | synthetic rule packs, journey configuration and pins. The T+1 and scrip-netting packs are inactive. `calendars` and `instruments` are empty. |
| `db/` | platform-sre | local ClickHouse tick migration. `postgres` is empty. |
| `deploy/` | platform-sre | local Compose stack. Ansible and Terraform wait on U-004. |
| `cmake/` | platform-sre | compile policy, toolchain choice, vendored doctest |
| `tests/` | qa-certification | golden fixtures, reference comparison, process-kill, property and ClickHouse history tests. The live Compose checks await closure of both incidents. `tests/conformance` is empty. |
| `tools/scripts` | platform-sre | build, lint, scans, packaging, run and benchmark drivers, and `gen_backlog.py` |
| `.github/workflows/ci.yml` | platform-sre | CI definition, never run |
| `tools/schemactl` | chief-architect | checks contracts, samples and compatibility |
| `tools/accessctl`, `tools/disclosurectl` | investor-access, issuer-data | local status, validation and publication commands |
| `tools/posttrade` | posttrade | read-only verification and write-once end-of-day report |
| `tools/omsrun` | broker-oms | replayable offline session CLI |
| `tools/sessionctl` | not recorded; it wraps `go/oms` (broker-oms) | submits synthetic order waves to a portfolio session in `go/oms`, or verifies an existing head |
| `tools/settleportfolio` | not recorded; it wraps `go/settlement_mock` (posttrade) | verifies one closed synthetic portfolio and prints its gross settlement projection from `go/settlement_mock` |
| `tools/fixturegen` | qa-certification | offline duplicate execution generator, M0 |
| `tools/cert-harness` | qa-certification | SIM admission, deterministic journey, crash campaign and evidence matrix |
| `tools/replayctl` | cpp-hotpath | synthetic archive and ClickHouse replay CLI |
| `manifests/` | orchestrator; `program.yaml` and `unknowns.yaml` are human-edited | backlog, status, traceability, unknowns |
| `docs/threat-model/`, `.gitleaks.toml` | security | threat model with open findings; secret-scan exceptions |
| `docs/architecture/` | chief-architect | context map and design notes |
| `docs/certification/`, `docs/incidents/`, `docs/runbooks/` | qa-certification for certification; the others are not recorded | milestone evidence, both STOP-LINE records, operating instructions |
| `docs/spec/`, `CLAUDE.md`, `.claude/` | human-edited | specification, orchestrator brief, agent definitions and the guard hook |

## Dependencies

No list is copied here, because copies go stale. `make sbom` generates the full one.

| Kind | Source of truth |
|---|---|
| Services and images | `deploy/docker-compose.yml` |
| Scanner images | `deploy/tool-images.yaml` |
| Review candidates and tool recipes | `deploy/scan-candidates.yaml`, `deploy/tool-images.yaml`, `deploy/actionlint`, `deploy/gitleaks`, `tools/scripts/review_images.py` |
| Vendored code | `cmake/third_party/components.json` |
| Go modules | `go.mod` and `go.sum`. Two are built, both only for `tools/schemactl`. |
| Python packages and CI build tools | `tools/scripts/requirements*.txt` and `tools/replayctl/requirements.txt` |
| GitHub actions | `.github/workflows/ci.yml` |

## Data classification

These classes describe this repository. They are not the residency, retention and security matrix that U-010 asks for.

| Class | Here today | Rule |
|---|---|---|
| Synthetic reference data | samples, test vectors, data in local services | label it `SYNTHETIC_REFERENCE` |
| Synthetic investor and filing evidence | `build/access` | private synthetic sources, opaque account aliases, separate status and publication views |
| Synthetic credentials | `.env.example`, Compose defaults | local use only |
| Project records | ADRs, manifests, evidence, threat model | no personal data |
| Licensed specifications | none | only in `contracts/authorized/`, placed there by a human |
| Real market, customer or identity data | none | not allowed in this phase; blocked by U-009 and U-010 |
| Real credentials and keys | none | never in the repository |

Local services keep data in Docker volumes named `onemarket_*`. The scanner uses a private temporary database per run. Preserve the historical `onemarket-grype-db` volume.

## External interfaces

None is implemented. No authorized schema is held for any of them, and nothing beyond an interface stub may be written. `context-map.md` is the register; the IDs and gaps below are its own.

| ID | Interface | Blocked by |
|---|---|---|
| EXT-01, EXT-02 | Nasdaq order entry, execution and drop copy | U-001 |
| EXT-03 | Nasdaq native market data | U-001, U-009 |
| EXT-04 | Vendor certification environment | U-001, U-002 |
| EXT-05 | DSE-FlexTP coexistence and migration | U-003 |
| EXT-06 | BHOMS API | GAP-1 |
| EXT-07 | MDS real-time feed | U-009, GAP-1 |
| EXT-08 | Institutional FIX sessions | U-001 |
| EXT-09 | CDBL settlement and BO accounts | U-005 |
| EXT-10 | Bank and ESS settlement, cutoffs | U-006 |
| EXT-11 | Scrip-netting rules | U-007 |
| EXT-12 | Custodian instructions and status | GAP-2 |
| EXT-13 | Authorized Dealer NITA, FX and repatriation status | GAP-3 |
| EXT-14 | Surveillance system | U-008 |
| EXT-15 | Issuer filing taxonomy | GAP-4 |
| EXT-16 | Regulator notification of market-parameter changes | GAP-5 |
| EXT-17 | Instrument, calendar and member masters | GAP-6 |
| EXT-18 | Time source, network and DR topology | U-004 |
| EXT-19 | Long-term archive and residency | U-010 |

A GAP has no U-number yet. Only a human can add one.

## Open unknowns

`manifests/unknowns.yaml` is the register. It holds the owner, default behavior and blocked epics for U-001 to U-010. All ten were `OPEN` on 2026-12-14, and only a human changes a status.

U-010 names P05-E05 among the work it blocks. The local observability profile carries synthetic telemetry only. Its two-day Prometheus limit protects laptop disk space and is not a retention decision. Anything beyond that stays blocked.

## Inventory checks

P00-E01 uses the [context map](context-map.md) as the source of interface IDs and blockers. Check the two tables against each other, the declared gaps and the human register. Each unknown needs a named owner, a default action and the work it blocks. A newly listed interface or changed blocker needs a corresponding inventory update.

Generate task defaults from the scoped plan. An unsatisfied dependency on a stakeholder puts new tasks on hold. Regeneration preserves the live ledger, including prior reviews and stop-lines. A read-only check compares the generated backlog with the checked-in one, checks for missing or orphaned tasks and checks evidence paths inside the repository. It never changes a human decision. The local M3 simulator feed has no licensed protocol. U-001 remains a dependency of the external feed interface, EXT-03.
