# Threat model

`security` owns this draft. The December 20, 2026 update covers M6 SIM listeners. Approval belongs to the human under gate A1.

Scope is this repository and the local stack in `deploy/`, at the `SIM` ceiling with synthetic data. It makes no claim about systems at DSE, Nasdaq, CDBL, banks or BSEC. Their controls are unknown to us.

## How to read this

- **Exists** means a file in the repository does it today, and its path is given.
- **Planned** means nothing does it yet. An ADR reference is a Proposed decision that no human has accepted and no service implements. A bare task ID means an epic whose name or scope note covers the control. `Requested for` means this document asks that task to add it, and the backlog does not say so yet. `No task` means nobody owns it.
- **Residual** is what remains after the planned controls, at the `SIM` ceiling unless stated.

The M1 executable accepts local synthetic files and writes a private run directory. No listener, broker connection or real credentials are involved. [STOP-LINE 1](../incidents/STOPLINE-1.md) blocks Compose and release. [STOP-LINE 2](../incidents/STOPLINE-2.md) covers the toolchain. The [image review](../architecture/image-remediation.md) records one third-party publisher for six proposed services and several tool inputs. Independent verification is required before trusting the scanner builds. The tool resolver denies flagged scanner images, and the service gate checks both incident records and the archive bound to the SBOM. Finding IDs below retain their initial descriptions for traceability. The M1 disposition table records subsequent changes.

## Assets

| ID | Asset | Today | Needs |
|---|---|---|---|
| A1 | Decision record: ADRs, spec, `contracts/authorized/`, `manifests/unknowns.yaml`, gate status | files, uncommitted | integrity, human authorship |
| A2 | Rule packs, approvals and activations | synthetic examples and offline market pack | integrity, four eyes |
| A3 | Order journal, snapshots, durable mark | implemented offline, ADR-0005 and ADR-0007 | integrity, durability, one writer |
| A4 | Risk limits, reservations, kill state | synthetic broker batch | integrity, fail closed |
| A5 | Broker and partner credentials | none | secrecy, revocation |
| A6 | Market-data validity state | historical archive and C++ reader | integrity, freshness |
| A7 | Settlement obligations, surveillance evidence | pinned local reports | integrity, completeness |
| A8 | Applicant identity data and consents | private synthetic case directory in M5 | secrecy, retention rules (U-010) |
| A9 | Build chain: source, CI, scanners, images, SBOM, attestations | exists | integrity, traceability |
| A10 | Logical time and sequence numbers | scripted | correctness |

## Trust boundaries

Taken from `docs/architecture/context-map.md`. Offline boundaries assume trusted local callers. No remote peer authentication exists.

| ID | Boundary | What crosses it | First real at |
|---|---|---|---|
| B1 | Broker client to OMS | orders, cancels, idempotency keys | M2 |
| B2 | OMS to Risk to `exchange-sim` | commands and decisions | M1, M2 |
| B3 | `exchange-sim` to Market Data, Clearing, Surveillance | sequenced events | M3, M4 |
| B4 | Journal to Kafka, PostgreSQL, ClickHouse, object store | copies after the durability point | M1 to M3 |
| B5 | Partner stubs to Investor Access and Clearing | callbacks that can approve something | M4, M5 |
| B6 | Issuer to Disclosure | filings and amendments | M5 |
| B7 | Human approver to rules and gates | approvals, `CLEARED`, `Accepted` | now |
| B8 | Agent to repository | every file | now |
| B9 | Internet to build | images, actions, packages, toolchains, web content an agent reads | now |
| B10 | Other processes on the laptop to the local stack | Any traffic on 127.0.0.1, including [practice requests and synthetic replay](#optional-sim-listeners) | now |

B8 deserves emphasis. An agent that follows instructions planted in a web page or a dependency has the same reach as a malicious insider.

## Threats

### T01 Broker credential compromise

- **SIM exposure:** none. No broker endpoint or credential exists.
- **Exists:** nothing specific to brokers. `ONEMARKET_ENV` accepts only `DEV` and `SIM` (`tools/scripts/check_env.py`, `go/internal/runenv/runenv.go`, `cpp/common/include/onemarket/common/environment.hpp`), though no service calls it yet. Secret scan in `tools/scripts/secret_scan.sh`.
- **Planned:** authorization by member, account, session and instrument (RI-04 in P07-E01, M2). Synthetic, revocable, per-broker sandbox tokens: requested for P02-E01, M2. Member-scoped kill switch (P07-E03, M2). Local service identities (P05-E03, M6). mTLS, certificate rotation and an HSM or vault: no task, required before any environment above `SIM`.
- **Residual:** a valid stolen credential acts as the broker until revoked. Limits and rate caps bound the loss; they do not prevent it.

### T02 Replayed or forged messages

- **SIM exposure:** design only. The envelope carries no proof of who wrote it, and Kafka in the local stack accepts any local client.
- **Exists:** strict envelope schemas with rejected samples (`contracts/events/`). Kafka bound to 127.0.0.1 with topic auto-creation off (`deploy/docker-compose.yml`).
- **Planned:** identity `(source, source_seq)`, gap detection, and a STOP-LINE when one identity has two byte values (ADR-0002, M1). Idempotency keys stored with a request hash, conflict on reuse with a different body (P02-E01, M2). M5 checks signed synthetic callbacks, nonce reuse and the configured delivery window. Binding `source` to an authenticated identity: no task.
- **Residual:** sequence checks catch replay, not impersonation. Until `source` is authenticated, anyone who can write to a stream can forge it, or halt its consumer by sending one conflicting event. Seeded IDs add to this: the seed is public, so every `event_id`, `correlation_id` and `decision_id` can be computed in advance. An ID proves nothing about who issued it.

### T03 Message floods

- **SIM exposure:** none from outside. A runaway local producer can fill the disk.
- **Exists:** container memory limits and log rotation (`deploy/docker-compose.yml`). Collector memory limit (`deploy/observability/otel-collector.yaml`).
- **Planned:** per-participant rate control (P07-E03, M2). Bounded reorder buffer (P04-E02, M3). Open-loop burst and reconnect tests (M6). Byte-size limit before parsing, and rate limiting before the journal: no task.
- **Residual:** ADR-0005 journals every valid input, including duplicates and orders that will be rejected, up to 1 MiB each. A flood that passes the edge costs disk and sync time, and a full disk stops the service.

### T04 Insiders, human and agent

- **SIM exposure:** high relative to the rest. One account and every agent can write any file. There is no commit, remote, review rule or audit trail.
- **Exists:** pattern guard and deny rules (`.claude/hooks/guard.py`, `.claude/settings.json`). Role limits as prose (`.claude/agents/`). CI tokens default to `contents: read` (`.github/workflows/ci.yml`).
- **Planned:** Remote enforcement of the existing ADR checker. Four-eyes activation (P07-E02, M2). Branch protection, required reviews and `CODEOWNERS`: no task, human action once a remote exists. Just-in-time administration and SIEM export: out of phase.
- **Residual:** the guard is a reminder, not a boundary. It misses status variants, shell writes, case-variant and symlinked paths, and it lets a call through when it fails. The deny rules add a second layer for `docs/spec/` and `contracts/authorized/`. ADRs, `CLAUDE.md` and `manifests/` have none. A single administrator can always defeat local controls, so evidence must also be kept somewhere that person cannot rewrite.

### T05 Supply-chain compromise

- **SIM exposure:** real. Builds run third-party code, and agents use locally installed tools.
- **Exists:** images pinned by digest, actions by commit, Python packages by hash, and `lint_pins.py` to enforce the first two. doctest is vendored and its hash is checked by `cmake/ThirdParty.cmake`. SBOM by `tools/scripts/sbom.sh`. No credentials are persisted by checkout, and scanners run without network. On 2026-12-13 every image, action, package and vendored hash matched its public source.
- **Planned:** attestation of the tarball and SBOM in CI (written, never run). Digest-pinned build container, completion of registry scans, update policy, separate attestation job: no task, requested for P00-E03, M0 or M1.
- **Residual:** pins stop silent replacement. They do not make the pinned version safe. The runner image, Go and Python in CI, and the whole local Homebrew toolchain are not pinned by digest.

### T06 Spoofed or stale market data

- **SIM exposure:** none until M3.
- **Exists:** nothing beyond the envelope schema.
- **Planned:** normalizer and sequencer with gap detection, and a book marked invalid until recovery completes (P04-E02, P04-E03, M3). RI-08 forbids automated execution on invalid data (P07-E01, M2). A staleness limit on a contiguous but silent feed: no task, requested for P04-E03.
- **Residual:** a forged feed with correct sequence numbers looks valid. Real source authentication depends on U-001 and U-009.

### T07 Journal tampering

- **Exists** in `cpp/exchange_sim/src/journal.cpp` and `tests/chaos/simulator.py`. Full replay checks a fixed script or reconstructs the input from disk, regenerates bytes, verifies group boundaries and snapshots, and rejects malformed tails. Missing or corrupt marks halt recovery. Recomputed snapshot checksums never substitute for trusted prefix state.
- **Residual** includes rollback of both inputs and journal by the same writer. Golden verification covers the committed fixture within the checkout's trust boundary.

| Someone changes | Detected by ADR-0005 as written |
|---|---|
| random bits | yes, by CRC |
| an event, with CRC recomputed | yes, when replay regenerates it from its input |
| an input and its events, consistently | no, unless an older `journal_hash` is held elsewhere |
| the tail, with `durable.mark` present and current | yes |
| the tail, with `durable.mark` missing, invalid or stale | missing or invalid marks stop recovery. A valid stale mark cannot authorize truncation |
| a snapshot body, with its hash and CRC recomputed | yes, by prefix reconstruction before loading |

### T08 Ransomware and destructive loss

- **SIM exposure:** the working tree is the only copy of the project. It has no commit and no remote.
- **Exists:** `make down` keeps data volumes by default. Everything in them is meant to be reproducible from seeds.
- **Planned:** first commit and a protected remote: human action. Local backup and restore test: requested for P05-E05, whose scope note covers local telemetry only. Object immutability test for the local store: no task. Offline or immutable backups and EDR: out of phase, depends on U-004 and U-010.
- **Residual:** for synthetic data, lost time. Loss of the decision record (A1) would be permanent today.

### T09 KYC exfiltration

- **SIM exposure:** none. No personal data exists, and P08 is restricted to synthetic PII.
- **Exists:** synthetic-data rule (`CLAUDE.md`, backlog scope note on P08-E02). `bo_account_ref` is defined as a token in the spec.
- **Planned:** independent review of access controls and redaction beyond the M5 private synthetic vault. Retention, residency and production handling are blocked by U-010.
- **Residual:** once personal data enters an append-only journal it cannot be erased without breaking the chain. Keeping it out is the only workable control.

### T10 Unauthorized rule changes

- **SIM exposure:** no rule pack or loader exists. Files that will decide activation can be edited by any agent now.
- **Exists:** content-addressed identifiers and vectors (ADR-0004, `contracts/events/test-vectors/rule-pack.v1.json`). `manifests/unknowns.yaml` shows U-006 and U-007 `OPEN`.
- **Exists** in M1 as a closed, dated synthetic market profile. Unknown features and dependencies are refused. Only draft fixtures run.
- **Planned** in ADR-0004 are authenticated approval, a trusted blocker registry and withdrawal serialization. No active service resolver exists.

### T11 Time-source manipulation

- **SIM exposure:** low. Golden runs use scripted time, so host time cannot change their result.
- **Exists** in the M1 gateway. Time advances by a validated step of 1 to 1,000,000,000 ns inside one scripted date. No wall clock enters matching. Real clock governance remains dependent on U-004.

### T12 DR split-brain

- **SIM exposure:** none. One host and one copy.
- **Exists** in M1 as an exclusive directory lock and a checked single-writer epoch. It provides no fencing across hosts. Replication and failover remain blocked on U-002 and U-004.

## Local stack

Every published port in `deploy/docker-compose.yml` binds to 127.0.0.1. Kafka, Prometheus and OTLP have no authentication, and the other services default to `onemarket` / `onemarket`. This is acceptable for synthetic data on a single-user machine. It must not be copied to any shared host.

Review the current user and capability settings in `deploy/docker-compose.yml` before service integration. `no-new-privileges` is set on all seven.

## Secret-scan policy

`.gitleaks.toml` keeps every default rule. It has one exception: `id_key_hex` in `contracts/events/test-vectors/uuidv7.v1.json`, matched by rule, full path and exact value. It is SHA-256 of a public string and a public seed, and must never be used as a key outside `DEV` and `SIM`.

Inline suppressions are ignored and .gitleaksignore is refused. Changes to the scanner, configuration or workflow still need external protection and review.

## M1 disposition pending independent review

| Findings | Engineering evidence and remaining risk |
|---|---|
| F-01, F-06, F-07, F-12 | See T07 and T12. The local golden report provides a comparison point. An external signed anchor is outstanding. |
| F-02, F-19 | ADR-0004 now defines external gating, delegated synthetic approval and withdrawal. Tests reject unsupported rules even with a matching digest. Service activation is out of scope. |
| F-03, F-04, F-05 | CI runs an ADR history checker. Human identity, protected branches, ownership and guard governance remain open. |
| F-08, F-13, F-14, F-20 | Scanner self-tests, isolated attestation, vulnerability gate and expanded ignore patterns exist. See STOP-LINE 1. Remote CI and enforcement are unverified. |
| F-09, F-10, F-16, F-18 | Bounded script, clock and envelopes, runtime SIM ceiling, no decision token or listener. Per-participant limits and risk authorization remain M2 work. |
| F-11, F-15, F-17 | Later partner, data and infrastructure reviews remain required. |

## Original findings

None is waived. `security` may not waive its own findings, and only the human can accept a risk. Severity considers `SIM` today and the milestone where the weakness becomes real.

| ID | Severity | Finding | Owner | Needed by |
|---|---|---|---|---|
| F-01 | High | Recovery continues when `durable.mark` is missing, invalid or stale, and can drop accepted records if the tail is also damaged | chief-architect | before ADR-0005 is accepted |
| F-02 | Medium | A rule pack declares its own `blocked_by`, so omitting U-006 or U-007 avoids the gate | chief-architect | before ADR-0004 is accepted |
| F-03 | High | Approvals, `CLEARED` and `Accepted` have no authenticated human origin | human, chief-architect | before M2 |
| F-04 | High | The guard fails open and has many bypasses; ADRs have no other protection | human | before the first ADR is accepted |
| F-05 | High | No independent ADR immutability check, protected branch or code owners | platform-sre, human | before the first ADR is accepted |
| F-06 | Medium | A forged snapshot passes every load check | chief-architect | M1 |
| F-07 | Medium | `journal_hash` has no anchor outside the writer's control | chief-architect | M1 design |
| F-08 | Medium | Secret scan can be suppressed from inside the change it scans | platform-sre | M0 |
| F-09 | Medium | No limit on forward clock jumps | chief-architect | M1 |
| F-10 | Medium | No size limit before parsing and no rate limit before the journal | chief-architect, cpp-hotpath | M1, M2 |
| F-11 | Medium | General source identity remains open beyond M5 signed fixtures | chief-architect | M2, M5 |
| F-12 | Medium | No writer epoch in the journal format | chief-architect | before ADR-0005 is accepted |
| F-13 | Medium | The CI job that can attest also runs the build | platform-sre | before the first release artifact |
| F-14 | Medium | No vulnerability scan; pin lint misses shell commands; toolchain not pinned by digest | platform-sre | M1 |
| F-15 | Medium | Review controls beyond opaque references in M5 status output | chief-architect | before M5 |
| F-16 | Low | `build`, tests and `sbom` run with a forbidden `ONEMARKET_ENV` | platform-sre | before `run-sim` in M1 |
| F-17 | Low | Local stack hardening: capabilities, default credentials, direct Compose start skips the environment check | platform-sre | M3 |
| F-18 | Medium | Seeded IDs are predictable, and nothing at runtime refuses them outside `DEV` and `SIM` or stops a `decision_id` being taken as proof of a risk check | chief-architect, cpp-hotpath, broker-oms | M1, M2 |
| F-19 | Medium | ADR-0004 leaves open who may withdraw a pack, where the last opened business date is held, how the inactive-pack test path stays out of services, and who checks `DSE_PRODUCTION_BEHAVIOR` provenance | chief-architect | before ADR-0004 is accepted |
| F-20 | Low | `.gitignore` misses names such as `.env.staging` and `*.pem` | platform-sre | M0 |

## Review triggers

Update this document at every milestone, when a listener or callback is added, when a U-number changes status, and after any STOP-LINE.

## Offline M2 through M4 update

The original findings remain subject to independent review. The local OMS holds synthetic account positions and uses a second risk executable. Historical replay always reports live_valid=false. The batch runner rejects automated use of historical data. The M3 archive checks ordered executions against trade prints and validates history and snapshot pins. Coordinated replacement of local files and their pins remains possible.

The M4 runner verifies a completed session without dispatching, checks the exact intent and journal against a scenario, validates closed rule schemas and rebuilds portfolio balances. Conflicting execution identities or leg evidence prevent publication. Review cases contain private synthetic source references. The caller, local binaries, scenario author and filesystem are trusted. The response files and participant mappings have no external authentication. No service credentials, callback handlers, listener, legal sanctions or actual transfers exist. Restrict local access to the private evidence and keep it out of feed exports. U-005 through U-008 and U-010 remain open.

An optional macOS arm64 Gitleaks backend verifies the local executable digest before scanning. The CI path still requires its pinned image. This covers secret detection only. It does not close the outstanding container incident, establish a trusted build or provide immutable storage.

## Offline M5 update

B5 and B6 now accept signed synthetic documents from disk. The access tool verifies authority, request binding, nonce, event ordering and delivery window against the local fixture clock. The filing tool verifies an issuer grant and signature on each revision and checks the predecessor digest. The publication handler exposes only a selected language and validated facts. Neither tool listens on the network. Private status uses opaque references. Synthetic document fields and tokens stay in private inputs and archives. The OMS also rejects unexpected dispatch evidence for batches that routed nothing.

The fixture keys are reproducible by design. They offer no authority outside the simulator. Trust depends on the local rule pins, clock, private directory, caller and binaries. Filesystem permissions do not replace encryption, real user authentication, external audit storage or deletion controls. An operator able to change pins or remove a suffix of the numbered records can subvert local history. Review F-11 and F-15 independently before widening access. U-005 and U-010 remain open.

## M6 offline certification

The SIM harness rejects network connectivity, product activation, unknown fields and higher environments. It assigns local service identities to a fixed command set. Subprocesses receive a small environment without inherited proxy, loader, credentials or fault settings. Only the campaign adds a fault selector to its own test executable. This is defense against accidental configuration and capability mix-ups within one trusted operating system account. It does not authenticate users or provide kernel isolation.

The acceptance runner checks independent M5 status and revision hashes before consuming the histories. Tests remove the last valid vault and publication records to exercise rollback detection. A separate historical principal has an exact synthetic date, instrument and rule scope. The user-facing summaries omit private application data. Keep the evidence directories private. A local operator able to rewrite trusted pins, binaries and inputs could change these results. Local checks give no assurance about real authorizations, remote failover, vendor conformance or release signing.

### Continuous portfolio pipe

The [streaming client](../architecture/portfolio-stream.md) holds one exclusive local archive lock. It accepts only canonical, size-bounded waves with the exact previous receipt. The command limits a complete frame read or reply write to 30 seconds. Each new eligible wave uses a separate local risk process. An early process launch supplies no account data and grants no decision. Credentials, external clients and network listeners are outside this interface.

A process death can leave a numbered link visible before the directory barrier or a reply missing after commit. The [archive checks](../architecture/archive-recovery.md) re-establish the directory barrier before returning a recovered digest. Retry against the independently retained head. A local actor controlling both that head and the archive can hide truncation. Filesystem permissions, timestamps and diagnostic samples provide no independent proof. Keep synthetic client data in the private run folder.

### Optional SIM listeners

All three listeners bind to `127.0.0.1` and serve only `SYNTHETIC_REFERENCE` data. Use a trusted host, browser and OS account. Keep the ports private. A local process can forge Host and Origin headers, read unkeyed data or exhaust capacity. Loopback provides neither peer authentication nor encryption.

| Listener | Exposure and controls |
|---|---|
| [Practice](../../dashboard/practice.py) | One shared synthetic trading session. POST requires the local origin and at most 2,048 bytes of JSON. Orders and resets require the session ID and matching idempotency key. A local caller can fetch the session, so these checks protect against stale tabs and retries only. Keep retained receipts private. |
| [Developer API](../../dashboard/developer_api.py) | Read-only and keyless by default. The [server](../../dashboard/read_server.py) admits four concurrent requests with a three-second I/O deadline. The [optional bearer key](../architecture/sandbox-access.md) admits 60 requests per rolling minute for one hour on one server instance. Keep it out of logs and URLs. It grants no practice, WebSocket or external data rights. |
| [Markets](../../dashboard/markets_server.py) | Read-only. Admit eight connections including pending handshakes and at most four active streams. Require the exact local origin for upgrades. Reject credentials and close slow streams. |

The [viewer](../../dashboard/markets_controller.js) freezes the last verified sequence on a gap, disconnect or five seconds without verified progress. That timer measures replay delivery. The underlying trades remain historical. Recovery verifies the snapshot against local pins before resuming. Replacing both the pins and the recording defeats this integrity check.

The opt-in [browser probe](../../dashboard/markets_browser_reconnect.py) adds a test-only observer under the page's script hash policy. It interrupts one socket after update 241 and returns synthetic observations to a random same-origin path. The listener stays up. TCP, WebSocket and browser acceptance remain pending. In-memory checks cannot establish them. [STOP-LINE 1](../incidents/STOPLINE-1.md) and [STOP-LINE 2](../incidents/STOPLINE-2.md) remain open.
