# OneMarket M0 review packet

2026-12-16 · SIM only · SYNTHETIC_REFERENCE · PENDING_HUMAN

## December 20 review kit

The current [review kit](../runbooks/image-review-kit.md) includes the
Linux CI checkpoint and the unique summary digest check. The private
archive `build/remediation/kit.5qwgb6cl/review-kit.tar.gz` has SHA-256
`6c1999ad6ff8c9cef47d609af2fd4bee404a91984a3097a81de1513ebd31f0c7`.
All 55 hashes matched before and after 118 offline tests. Both holds are
open. This check did not contact a registry or run a service.

### Earlier collector build

After CI switched to the six-stage pilot collector, two fresh builds in
`build/remediation/kit.vwpq0lyo/` and `build/remediation/kit.opdm_prf/`
produced identical `review-kit.tar.gz` archives with SHA-256
`7c5c2466352af149349b0fe25ca10244c4bb2d7da82d78f4fca38aadcbad4b56`.
All 55 hashes and 118 offline tests passed after extraction.
The tests simulate the tools. Both holds remain open.

The December 20 Docker recovery check repeated all 118 tests from a fresh
extraction in `build/verification/docker-repair.qaFOezM8/review/`. All 55
hashes matched before and after. From the extracted `review-kit/` directory,
`python3 -B deploy/gitleaks/prepare.py --source ../gitleaks-input`
validated both cached publisher inputs and reproduced the expected patched
recipe with SHA-256
`47d332925e04cd87c1acc270baefd113c53e5d84b961c9963f89e87734f735fe`.
This prepared the fallback recipe only. Registry DNS failed in this
session and the review host still needs trusted Cosign, Trivy and gpgv.
No candidate was built, signed or launched during this check.

The updated kit includes `dashboard/requirements-markets.txt`. The
publication check rejects a missing or malformed manifest and refuses
to replace the prior evidence if the SBOM omits the pinned WebSocket
library or reports the wrong version. The earlier builds in
`build/remediation/kit.uuv20xp3/` and `build/remediation/kit.py9m2y8k/`
produced SHA-256
`4c78033eb2b6908d67e9416380fe3adaddc51f00bcc6489d03fb13dc289d7048`.
All 55 file hashes matched and 118 tests passed in the extracted kit.
The tests used simulated tool outputs. Both holds remain open.

Earlier local builds produced identical archives at `build/remediation/kit.cexizful/`
and `build/remediation/kit.idzuqbjy/`. SHA-256 of `review-kit.tar.gz` was
`36f5203b07c8db90cad654e35438bf20c280bfd2b4c0f73f7d20fe5ded75d879`.
All 54 file digests matched after extraction and 116 offline tests passed.
The [supply-chain row](../../manifests/traceability.csv) now references
both incidents. No new registry scans or release clearance resulted.

## Docker remediation recheck

### Returned plugin and compiler evidence

December 16 · Both [service](../incidents/STOPLINE-1.md) and [tool](../incidents/STOPLINE-2.md) holds remain open.

The [portable kit](../runbooks/image-review-kit.md) in `build/remediation/kit.epigfha3/review-kit.tar.gz`
and `build/remediation/kit.q45ftgvw/review-kit.tar.gz` matched byte for byte.
SHA-256 was `386dd2a3b50d551e0c7516a39fcbceda03d86c98bef50da1df47354fce0b11e3`.
All 54 file digests matched after extraction and 116 offline tests passed under `umask 077`.

The [receipt tests](../../tools/scripts/tests/test_grafana_receipt.py) exercise
independent revalidation of the original Grafana plugin ZIP against a separately
retained receipt digest. They use synthetic archives and stand-ins for GPG and
Trivy on both architectures. The [image checks](../../tools/scripts/tests/test_review_images.py)
require an unambiguous target, compiler and dependencies. For scanner rebuilds
they compare the compiler in each ELF with its corresponding scan.

The [Gitleaks recipe](../../deploy/gitleaks/README.md) was reproduced from saved
publisher inputs. The local Melange copy had an extra trailing line feed. A private
copy of its first 3,895 bytes matched the existing source pin exactly. The saved
original and both source pins are unchanged. The prior recipe was reproduced first.
The new render in `build/remediation/gitleaks.u5t3yx9d/melange.yaml` and the
render from the extracted kit both hashed to
`47d332925e04cd87c1acc270baefd113c53e5d84b961c9963f89e87734f735fe`.

`make review-images` stopped before registry review because trusted Cosign was
unavailable. No replacement was promoted or executed. Actual publisher verification,
independent platform scans with trusted tools and human review are outstanding.

### Database time checks

December 16 · [STOP-LINE 1](../incidents/STOPLINE-1.md) and [STOP-LINE 2](../incidents/STOPLINE-2.md) remain open.

Two independent exports of the [review kit](../runbooks/image-review-kit.md) produced identical archives. The copy at `build/remediation/kit.fy7whgfc/review-kit.tar.gz` has SHA-256 `7487de41c6df1fc2ec3736a7d341f52d290642f9948b928a4146dcd1e558ad71`. After extraction, 53 input hashes matched and 102 offline tests passed. The tests use controlled fixtures.

The [Grype evidence checks](../../tools/scripts/tests/test_image_scan.py) now reject a database built more than five minutes after the scan even if both timestamps are fresh. The tests compare different offsets at the boundary and one nanosecond on either side. The [Grafana plugin tests](../../tools/scripts/tests/test_grafana_plugin.py) require the raw Trivy metadata and its digest for a successful review. They refuse late, symlinked or oversized database evidence before staging the context. Earlier kits lack these checks.

No image was cleared or run by these tests. Independent review of the four service and four tool proposals, signed plugin and actionlint builds, the 23 current scan reports and owner review are still outstanding.

### Scanner rebuild evidence

December 15 · Both [service](../incidents/STOPLINE-1.md) and [tool](../incidents/STOPLINE-2.md) incidents remain open.

Two `make review-kit` runs produced identical bytes. The first [review kit](../runbooks/image-review-kit.md) is `build/remediation/kit._fgolw4x/review-kit.tar.gz` with SHA-256 `897be9412b49d704191a0481af3a90ed876d592c1e3fa0f69c10c1d23203aecb`. The extracted copy passed all 53 file checks and 100 tests. `build/verification/recovery.mmXZyJ3j/` contains `kit1`, `kit2`, `kit-verify.log`, `kit-tests.log`, `gates.log` and `dns.log`. These tests use controlled fixtures. The earlier kits below lack the [new scanner evidence checks](../architecture/scanner-rebuild.md).

The collector and independent reader now compare the exact Syft and Grype recipes with the attested commits, reconstruct the expected archive reader patch, rehash each platform's layers and inspect the configured executable's architecture, Go replacement and diagnostic string. The [tests](../../tools/scripts/tests/test_scanner_rebuild.py) include substituted module data, wrong architectures, ambiguous files and expansion limits. Matching metadata alone cannot establish the executable's behavior. A real candidate still requires corroborating build evidence and unsuppressed scans.

One possible future source is [Syft draft PR 5719](https://github.com/anchore/syft/pull/5719), which proposes a maintained archive reader. [Grype 0.122.1](https://github.com/anchore/grype/blob/v0.122.1/go.mod) depends on Syft 1.57.2. Treat the draft as a possible dependency change only. Adopting it requires reviewed source, updated compatibility tests, new signed builds for both tools and both architectures, new verification policy for those builds and fresh scans. No executable pins changed.

Both Compose configurations passed static validation. All 22 historical report hashes, two previous candidate claim sets and the retained release and SBOM hashes checked out. The current 23 targets still require fresh review. The Docker socket denied access, DNS failed for GHCR, raw GitHub and Grafana, and Cosign, Trivy and gpgv were unavailable. `make review-images` stopped at missing Cosign. The Grype resolver refused the quarantined pin and `make test-integration` stopped at STOP-LINE 1. The four proposed services and all four build tools remain unapproved. The signed Grafana plugin and actionlint build remain outstanding.

### December 15 image configuration and scanner database

**Both incidents remain open.** The [portable kit](../runbooks/image-review-kit.md) is `build/remediation/kit.supc4zv4/review-kit.tar.gz` with SHA-256 `578a0141128d32e2bae602b7c45e0566f72d38c093d4f09fb29282d7e6126fc9`. Two builds matched byte for byte. All 50 file hashes and 97 tests passed in a fresh extraction. The focused run passed 32 review tests. Logs are in `build/verification/flow.EW1FQ2Ul/` including `kit-final/`, `config.log` and `gates.log`. Earlier kit hashes below refer to earlier versions.

The [review procedure](../architecture/image-remediation.md#independent-screening-before-executing-replacements) binds each platform's raw configuration, user, layer identifiers and architecture to its signed index and checks them against the corresponding scan. The [database check](../architecture/image-remediation.md#scanner-database-evidence) uses metadata collected immediately after each scan. Offline tests rejected a report with internally consistent but substituted layers, missing or altered configuration, missing database evidence, summary drift and a database newer than the report beyond tolerance. The registry redirect test used a simulated server. The collector allows a single HTTPS redirect for blobs to `pkg-containers.githubusercontent.com` without forwarding authorization. Live registry behavior remains unverified.

Static Compose validation passed for the base and observability profiles. Historical checks verified the 22 saved report hashes and both sets of retained Kafka and PostgreSQL claims. No new signature was verified. The previous release archive and SBOMs retained their hashes. Registry DNS failed on this host, the Docker socket denied access, and Cosign, Trivy and gpgv were unavailable. Independent collection stopped before scanning. Integration stopped at STOP-LINE 1 and the Grype resolver refused the quarantined image under STOP-LINE 2. The current 23-target review, signed rebuilds, service behavior and owner clearance remain outstanding.

The upstream [actionlint](https://github.com/rhysd/actionlint/releases), [Gitleaks](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1), [Syft](https://github.com/anchore/syft/releases/tag/v1.57.2) and [Grype](https://github.com/anchore/grype/releases/tag/v0.122.1) releases reviewed still have the versions under consideration. The [archive-reader advisory](https://github.com/advisories/GHSA-8r27-mm5g-38ww) lists no patched version. Require reviewed source and linked binary evidence for the proposed downstream patch. The [Grafana plugin catalog](https://grafana.com/grafana/plugins/prometheus/) still showed 13.3.2 while the [source release](https://github.com/grafana/grafana-prometheus-datasource/releases/tag/v13.4.0) showed 13.4.0. No signed 13.4.0 plugin was obtained.

### December 15 platform layer and package verification

The [independent screening procedure](../architecture/image-remediation.md#independent-screening-before-executing-replacements) now verifies each ordered layer and both lists of uncompressed digests. The version check rejects suffixes such as `-rc1` and `-r1-rc`. Regression tests include missing, reordered and substituted layers and a contradictory report with updated local hashes. Both the collection and saved receipt paths use the checks.

The earlier [portable kit](../runbooks/image-review-kit.md) was `build/remediation/kit.nrnyu3jc/review-kit.tar.gz` with SHA-256 `34c6b11cba75f8fd13f9a4e2474cd9613cbdf56514b551e0636e5e051be756d5`. Two builds matched byte for byte. All 50 checksums and 90 extracted tests passed. The focused repository run passed 69 tests. Logs are in `build/verification/amend.U7n6q8va/`. Both Compose configurations passed static validation. Rechecking historical reports, claims, the release tar and both SBOMs found no changes. No live reviews were possible. The Docker socket denied access. Trusted Cosign, Trivy and gpgv are missing. The signed rebuilds, current 23-report set, service checks and independent approvals remain outstanding. Both STOP-LINE incidents remain open. Older kit hashes below refer to previous versions.

### December 15 signed plugin filename and review kit

The two inspection stages now check the backend name against [upstream metadata](https://raw.githubusercontent.com/grafana/grafana-prometheus-datasource/v13.4.0/src/plugin.json) and the [packaging convention](https://github.com/grafana/plugin-ci-workflows/blob/ci-cd-workflows/v12.1.1/actions/internal/plugins/package/package.sh#L140-L153). The previous underscore substitution would reject the intended hyphenated executable. Both architectures have negative tests. See the [preparation procedure](../../deploy/grafana/README.md).

Two builds of the [portable kit](../runbooks/image-review-kit.md) matched byte for byte. That earlier copy is `build/remediation/kit.wu_xk3zc/review-kit.tar.gz` with SHA-256 `4cca60dca541575e264cec7184d3ac33ac05044a42797c7c0017c939a5993fb9`. All 50 extracted checksums and 88 isolated tests passed. Logs are in `build/verification/feed.6eSGjj2G/`. Earlier kit hashes below refer to older contents.

Compose configuration passed for the default and observability profiles. Docker socket access failed. The review command refused to proceed without trusted Cosign. Trivy and gpgv were also unavailable. Integration stopped at STOP-LINE 1. STOP-LINE 2 refused Grype as well as the three tools invoked by verification. Rechecking 22 archived scan reports, six saved claim hashes, the release archive and two SBOMs found no changes. These checks established no fresh signature, scan, deployment or clearance.

### December 15 platform manifest verification

The [Prometheus plugin catalog page](https://grafana.com/grafana/plugins/prometheus/) listed 13.3.2, last updated December 9, while the [upstream release](https://github.com/grafana/grafana-prometheus-datasource/releases/tag/v13.4.0) showed 13.4.0. The catalog API was inaccessible here. A release tag alone cannot establish the signed archive contents on either platform. Keep the exact version check and [signature requirement](https://grafana.com/docs/grafana/latest/administration/plugin-management/plugin-sign/) in effect until both platform archives have passed review. No downgrade or unsigned fallback was applied.

The [full scan reader](../../tools/scripts/image_scan.py) now verifies a byte-for-byte pinned multi-platform index and the Linux manifest for each architecture. The [procedure](../architecture/image-remediation.md#full-validation) requires fresh full reports. Only fixture tests exercised Buildx collection in this environment. The existing two-service candidate bundle passed its separate checks with digest `e6010354e865a54710d2adef6263d266b3fbb2f76ffa29f28bb7754eb97a5fc1`. The 22 historical scan files and six saved claim hashes matched their recorded values. The existing release archive and both SBOM hashes were unchanged.

The latest [review kit](../runbooks/image-review-kit.md) is `build/remediation/kit.w_pps7zh/review-kit.tar.gz` with SHA-256 `72f29af4a32dcb3dbc96d5ea1320146626168bb4141b09aa08f96c717b59e01f`. Two exports were byte-identical. The extracted kit passed all 50 file hashes and 87 tests, including ten offline checks for the new [transfer receipt](../runbooks/image-review-kit.md#check-a-returned-screening-bundle). Those tests use synthetic registry and scanner responses. The receipt authenticates no signature on its own.

Both Compose profiles passed configuration validation. The independent review refused to start without trusted Cosign. Integration refused before Docker startup and tool lookup denied the quarantined Grype image. Evidence is under `build/verification/restart.MrstHZgd/`. Both STOP-LINE incidents remain open.

### December 15 inventory binding and kit recheck

The [independent review reader](../../tools/scripts/review_images.py) now rejects duplicate signed fields, ambiguous SPDX package identities and inventories with no path linking the pinned image to the expected application. Saved Kafka and PostgreSQL signature, SLSA and SPDX claims matched their current Compose targets and source commits in an offline parse. The check did not contact the publisher or revalidate the cryptographic signatures.

The [review kit](../runbooks/image-review-kit.md) at `build/remediation/kit.hzvlzw5_/review-kit.tar.gz` has SHA-256 `dc19af908a6b6401e260871a0d5e84454967c8b57b8edbb37f60ed6409267af3`. Two exports were byte-identical. In a new extraction, all 50 checksums and 73 offline tests passed. The core and observability Compose profiles passed configuration checks. See `build/verification/desk.E3wajZcF/` for the logs.

The hashes, platform identities and severity counts of all 22 historical scan reports and all six saved claim hashes matched [the previous review](image-review.json). The existing release archive and two SBOM files kept their original hashes. The [final simulator verification](M6-evidence.md#desk-drill-and-session-recheck) passed all offline stages. Actionlint, Gitleaks, Syft and a direct Grype lookup still refused their quarantined pins. A fresh SBOM, live secret controls and the dependent vulnerability scan remain outstanding.

The Docker socket was inaccessible. Registry resolution and the independently verified Cosign and Trivy tools were unavailable. `make review-images` refused to continue without Cosign. `make test-integration` refused to start under STOP-LINE 1. The proposed replacements still require the [full review](../architecture/image-remediation.md#full-validation), including signed Grafana plugin verification, reviewed rebuilds and tool pins, 23 fresh unsuppressed reports and owner clearance. Both STOP-LINE records remain open.

### Signed plugin and scanner follow-up

The latest run is in `build/remediation/recheck.rOxb11xn/`. Independent source review confirmed the Grafana Prometheus 13.4.0 plugin tag and the signing key built into Grafana 13.4.0. The [preparation script](../../deploy/grafana/prepare.py) checks the platform ZIP, signature, file hashes and executable architecture and screens the installed backend with Trivy. No live plugin validation completed. Both catalog requests failed DNS resolution. This host lacks gpgv, Cosign and Trivy and cannot access the Docker socket.

The review reader checks all Cosign attestation envelopes. Actionlint stages workflow files only. Gitleaks compares a temporary mirror against HEAD and all refs before mounting it for UID 1001. Both Compose profiles and the disposable stack rendered with SeaweedFS internal listeners bound to container loopback. The simulated S3 probes now require the expected error code. All three live drivers refused startup before Docker.

The [updated kit](../runbooks/image-review-kit.md) at `build/remediation/kit.53n02yd7/review-kit.tar.gz` has SHA-256 `771711c67948b30625a8adf3694d0c12731cb9a905157b6e78cf268ac13a45e3`. The two exports were identical. All 50 payload checksums and 72 offline tests passed after extraction. The [offline certification](M6-evidence.md#docker-remediation-recheck) completed 29 suites and preserved all 22 traceability results.

The final lint run passed 182 script tests and 14 guard tests. Module verification and all 126 Go race checks passed. The previous archive and both SBOM files retained their original hashes. The combined run passed all 20 C++ suites in release and under ASan/UBSan, 108 Go unit and seed checks and 18 Go property tests. The 14 live secret controls remain blocked. Both STOP-LINE records remain open. Quarantined actionlint, Gitleaks and Syft pins refused execution in `make verify`. The dependent vulnerability scan did not run. A direct Grype invocation refused its flagged digest as well. See `verify.log`, `blocks.log`, `kit-tests.log` and `evidence.log` in the latest run directory.

### Earlier December 15 recheck

Both STOP-LINE records remain open. The [Grafana recipe review](../architecture/image-remediation.md#grafana-finding-on-december-15) found an unsigned-plugin list that includes Prometheus. The original base is now refused by the launch guard. A new signed plugin and rebuilt index need review. The two historical native scanner overrides are also denied. The Gitleaks fallback was rendered with the expected recipe hashes. It has not been built.

The final local logs are under `build/remediation/team.Mrg0nFoS/`. The combined run is in `combined.log`.

| Check | Result |
|---|---|
| Offline tests | 168 script tests and 14 guard tests passed. All 20 C++ suites passed in release and under ASan/UBSan. Go passed 108 regular and seed checks, 18 property tests, 126 checks under the race detector and module verification. |
| SIM certification | [28 suites](M6-evidence.md#docker-remediation-recheck) completed. All evidence hashes matched. REQ-SC-001 remains held. |
| Service and scan controls | Both Compose profiles and the disposable four-service configuration rendered successfully. All 22 simulated service checks passed. All three live entry points refused startup before Docker. |
| Independent evidence | All 22 historical image report hashes, platform identities and saved Kafka and PostgreSQL claims matched. All ten review inputs matched the earlier publisher snapshot. These checks did not refresh signatures or scan results. |
| Current release gates | `make verify` failed at actionlint, Gitleaks and Syft. The 14 live Gitleaks controls were blocked. A separate attempt skipped all 14 and the strict runner returned failure. The SBOM-dependent scan was blocked. A direct Grype invocation also refused the flagged image. |
| Preservation | The checksums of the existing archive and both SBOM files remained unchanged. The old project SBOM fails the new inventory check for chdb-core and Pyflakes. No earlier artifact can stand in for a fresh build. |

The [review kit](../runbooks/image-review-kit.md) in `build/remediation/kit.z6ndt5rr/review-kit.tar.gz` has SHA-256 `4339043bb888e1580a0505924e41ac6964a0a5d6d91f6418e0c279ef32f86d5d`. Repeated exports matched byte for byte. All 47 checksums and 58 offline tests passed in an isolated extraction. No files were uploaded.

The host refused Docker socket access and could not resolve GHCR. Cosign, Trivy, Melange and apko were absent. No replacement image was executed. The remaining work requires independent review of both architectures, final rebuilt images and executable tool pins, live scanner checks, a new archive and SBOM, 23 unsuppressed reports, platform and security review, both owner decisions and then isolated integration. The [runbook](../architecture/image-remediation.md#full-validation) gives the order and commands.

## Docker replacement review on December 14

The [third review round](../architecture/image-remediation.md#third-review-round) proposes four replacement services, three alternate tool images and an actionlint rebuild. The seven proposed image references and three build inputs matched the publisher catalog at commit `4dcf5f1618e2db6445f00d92f591b2f652418394`. Both Compose profiles and the disposable four-service configuration passed offline validation. All 22 earlier report hashes matched the inventory. The saved Kafka and PostgreSQL attestation claims and index chains matched their earlier records.

Local evidence is under `build/remediation/round3.grtEEBSB/`. That lint run passed 139 script tests and 14 guard tests. C++ passed 14 unit and six property suites in release and under ASan/UBSan. Go passed 108 unit and seed checks, 18 property tests, race detection and module verification. The [offline certification run](M6-evidence.md#docker-remediation-recheck) verified 24 suite logs. Separately, 14 synthetic Gitleaks controls passed with the historical checksum-pinned native executable. Its linked dependencies include an affected Brotli version. Those controls provide diagnostic evidence only.

`make verify` failed at the Gitleaks and Syft holds. No Docker scanner controls, fresh SBOM or full scan completed. All three live integration drivers refused before Docker. The host denied socket access, registry DNS resolution failed and the independent scanner executables were absent. Both owner records remain open. The local `review-kit.tar.gz` includes a minimal independent review checkout. Its eight offline review tests passed after extraction. SHA-256 is `b00f1d9eb4f56b0cd11235799a64d67d1dba150d1db5ad1f0dabf3dec0e7ed2b`.

## Foundation recheck

The verification started from local simulator checkpoint `3065380` and the owner decision and review fixes in `ba11e54`, with a working-tree follow-up. Engineering re-review and human acceptance are pending. The owner permits M0 review without an observed remote CI run. REQ-SC-001 remains unmet.

| Check | Observed |
|---|---|
| Contracts | Five schemas, six valid and 51 invalid samples classified correctly. Ten generated files and 126 ADR quotations matched. |
| C++ | 14 unit and six property suites passed in release and under ASan/UBSan. |
| Go | 105 regular tests, three fuzz seed suites and 18 property tests. Module verification and race detection passed. |
| Inventory | All 295 task IDs, ten stakeholder gates and 19 external interface mappings were checked. The [read-only check](../runbooks/local-dev.md#check-the-baseline-inventory) also validates evidence paths. |
| Change control | 126 script tests and 14 guard tests passed. All 11 ADRs remain Proposed. Local history comparison ran against HEAD and its parent. |
| Secrets | Both commits and the working tree passed the pinned native scanner with and without paths. All 14 scanner integration tests passed. |
| Service images | The second [screening round](../architecture/image-remediation.md#december-14-candidate-results) found zero High or Critical matches for the proposed Kafka and PostgreSQL images on both platforms. Four other services and four tools remain blocked. Both service tests refused integration before Docker. |

A fresh export of the working tree passed the inventory check, bootstrap, contract generation, release build, unit and property tests and duplicate-execution fixture. It used a new CMake build directory, the example SIM environment and the local Go compiler cache. See `build/m0-followup/fresh.log`.

The initial local lint run detected `xcrun_db` in the native scanner's cleanup fixture. Launching the test interpreter directly prevents the macOS launcher writing its cache there. The directory must still be empty after success and failure. No scan rule or acceptance check changed.

The [live ledger](../../manifests/status.json) remains separate from the generated initial states. Fresh defaults now reflect stakeholder holds, including U-010 for P05-E05. The checks never grant approvals. [STOP-LINE 1](../incidents/STOPLINE-1.md) continues to block Compose and release. Docker's server version check timed out after ten seconds. No full image or release SBOM scan, signed provenance, remote CI or protected branch is claimed.

[STOP-LINE 2](../incidents/STOPLINE-2.md) holds the Docker tools. The [registry review](image-review.json) records the candidate signatures and scan hashes, including the additional tool findings. Local follow-up logs are `build/remediation/offline.log`, `build/remediation/diagnostic.log` and `build/remediation/verify-all.log`. The project requires a new release SBOM and full scan with reviewed replacement tools.

The final `make verify` returned nonzero. All 15 steps through the native secret scanner tests passed. The tool resolver blocked the flagged Syft image before Docker startup, so SBOM generation failed and the dependent vulnerability scan did not run. No previous SBOM was reused. Compose configuration parsed successfully. Both integration entry points and all four tool lookups refused before any Docker invocation. No service was started or migrated.

Earlier local logs are under `build/m0-followup/`. See `baseline.log` for the initial failure, `verification.log` for the successful lint rerun, `scanner-tests.log` for real scanner tests and `race-san.log` for Go race and sanitizer checks. See [M6](M6-evidence.md) for the integrated simulator results.

## Original December 13 checkpoint

The following records the initial local foundation before either Git commit. The later recheck above supersedes its test counts and open implementation notes.

### Scope and exit criteria

| Milestone | Deliverable | Evidence required |
|---|---|---|
| M0 | C++23 and Go foundation, schema validation, deterministic inputs, CI definitions | Fresh build and tests, engineering reviews and human checkpoint |
| M1 | Reference order book, durable journal, snapshots and replay | Three identical runs and matching state after process death |
| M2 | Synthetic broker orders, risk checks and reservations | Retry and bypass tests, RI-01 through RI-10 |
| M3 | Sequenced market data, reconstruction, history and replay | Detect every injected gap and match the reference book hash |
| M4 | Mock settlement and surveillance | Reconcile every execution exactly once and retain evidence |
| M5 | Investor onboarding and issuer filings | Verify callbacks and preserve original filings |
| M6 | End-to-end seeded journey, load and crash campaigns | Reproducible state and journal hashes, measured load and traceability |

No licensed interfaces, production credentials, broker pilots or live routing are in scope. T+1 and scrip netting stay inactive. See [unknowns](../../manifests/unknowns.yaml) for decisions reserved for stakeholders.

### Reproduce the local checks

From a fresh source tree, copy `.env.example` to `.env.local` if absent and run the following.

```sh
make bootstrap build test-unit test-property gen-contracts seed-synthetic
make lint
```

The first command passed in the workspace and in a fresh copy of the non-ignored sources with a new CMake build directory and example settings. Go reused the local compiler cache. No Git commit exists to clone. Lint passed in the workspace. The ADR history check skipped because there is no previous commit.

| Check | Result |
|---|---|
| C++ release | 7 unit and 4 property suites passed |
| Go | 47 unit and 11 property tests passed |
| Schema checker | 2 schemas, 3 valid and 23 invalid samples classified correctly |
| Synthetic fixture | Three generations matched the golden bytes. Both deliveries validate against the trade schema. |
| Lint | Float ban, pins, environment, ADR format, guard tests, gofmt and go vet passed |

### Duplicate execution

[Scenario](../../tools/fixturegen/scenario.json) uses seed 20261212, a single synthetic business date, instrument 123456 and the content hash of the synthetic base pack. No pack is activated. The generator emits two identical copies of SIM-1 at 10115 ticks for 74 units. The expected event list has one execution and the expected quantity is 74. The fixture state counts the two input deliveries locally. Its event list is a logical expectation, separate from the M1 binary journal.

[Golden file](../../tests/fixtures/duplicate-execution.json) SHA-256 is `66c09ef6edec21ed07c3ce8ca575f9c48e7fb4582b8515182536406cd7e37d17`. The Make target compares before replacing the generated copy under `build/fixtures/`. A mismatch fails the target. Review the inputs and contract before updating the golden file.

### Open reviews at the initial checkpoint

- The newer shared vectors govern year zero, invalid probabilities, writer epoch and 64-byte durable marks. ADR-0002 and ADR-0005 remain Proposed. Review the single-writer epoch and recovery proposal against F-01 and F-12 before M1. Only byte-level checks exist today.
- Review ADR-0004 activation and withdrawal controls, remaining threat-model findings, and the common libraries. No engineering or human approval has been recorded here.
- CI, Docker integration, sanitizer runs, secret scanning, vulnerability scans and signed release provenance are outside this evidence. The first commit is needed for history checks. REQ-AUTH-001 and REQ-SC-001 remain open.
- Add the remaining spec scenarios with their owning milestones. The generator currently covers duplicate execution only. Keep M1 gated on human review.
