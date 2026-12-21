# Image remediation

2026-12-15 | Proposed | P00 offline validation

Keep [STOP-LINE 1](../incidents/STOPLINE-1.md) open. A different tag or digest cannot clear an incident. Screen replacement **candidates** separately from runtime pins. Require a fresh, complete Grype report set on the real pins and project CycloneDX before integration, in addition to recorded closure and removal of the original flagged pins. Preserve prior reports on every failure. Never start the scanned services as part of a registry scan.

## Scanner database evidence

Immediately after each platform scan, preserve the bytes of Trivy's `db/metadata.json` as `amd64-db.json` or `arm64-db.json` in that application folder. Hash each copy in the existing receipt chain. Both collection and offline review must parse the same bytes, enforce the five-day age limit and use the exact `UpdatedAt` value in the platform summary. Refuse a database that postdates the scan beyond the five-minute clock tolerance. Reject missing, oversized or ambiguous metadata. Old evidence without per-scan configuration and database records requires fresh collection. This check depends on a trusted collector and does not authenticate the vulnerability database independently.

Apply the same five-minute tolerance to the embedded Grype database build time and the standalone Grafana plugin review. Compare instants at the reported precision, including offsets and fractional seconds. For each successful plugin review retain the exact Trivy database metadata and its SHA-256 alongside the scanner report. Reject a missing, oversized or unsafe metadata file before staging the build context. These checks validate the internal consistency of the evidence. Both incidents still require independent review.

## Verify returned Grafana plugin inputs

The [Grafana build](../../deploy/grafana/README.md) needs a signed Prometheus
plugin for each architecture. The collector already authenticates and scans
it before staging a context. Close the handoff gap by preserving the exact
catalog, platform ZIP, scan reports and context together. Publish a final
`receipt.json` only after successful staging. Give the reviewer its SHA-256
through a separate trusted channel. A returned digest supplied in the same
directory cannot establish trust.

For each platform, bind the receipt to the quarantined publisher base, the
original scan target and the hashes of the returned evidence. Require the
local Dockerfile and ignore rules. Reauthenticate the matching ZIP with a
separately trusted local `gpgv` using the pinned public key. Only the
authenticated archive defines the expected plugin paths, file contents,
executable architecture and modes. Compare the staged tree with this
independent reconstruction and refuse extra files, unsafe paths, links or
changed permissions. Reapply the same scanner schema, backend coverage,
vulnerability and database timing checks to the returned records. Keep
the original collector tool hashes as evidence. Independent hosts can
have different trusted builds of `gpgv`.

Run the reader offline without running Trivy, fetching the catalog or
executing plugin files. Require an explicit Linux architecture and an
external receipt digest per run. Reject incomplete or cross-platform
evidence, even if its internal file hashes have been recomputed. Test the
collector and the reader with synthetic evidence for both platforms, then
repeat from the portable kit. A successful check covers one plugin input.
It supplies no authority to build, run or promote an image and cannot close
either incident.

## Third review round

**Both incidents are open. No new image has independent clearance.** Three new [Compose pins](../../deploy/docker-compose.yml) are service proposals. The Grafana pin is a quarantined build input only. The previous [22 reports](../certification/image-review.json) describe the earlier checkout. They cannot clear the changed stack. The four original tool pins stay quarantined under `tools` in [tool-images.yaml](../../deploy/tool-images.yaml). Its `candidates` section is invisible to the execution resolver.

I selected seven indexes and three actionlint build inputs from the [publisher catalog at 4dcf5f1](https://github.com/quenchworks/website/blob/4dcf5f1618e2db6445f00d92f591b2f652418394/src/data/images.json). The [publisher's results](https://github.com/quenchworks/website/blob/4dcf5f1618e2db6445f00d92f591b2f652418394/src/data/security.json) list zero High and Critical matches for these versions. Their [policy](https://github.com/quenchworks/website/blob/4dcf5f1618e2db6445f00d92f591b2f652418394/src/components/pages/Security.astro) excludes unfixed issues. These figures apply to tags and do not establish coverage of either architecture at the proposed digest.

| Target | Proposal | Compatibility and security checks |
|---|---|---|
| ClickHouse | 26.11.20.21 | Changes the 26.8 line. A fresh volume isolates the new storage format. Remove the upstream passwordless default account and use a separate named user. Do not set `CLICKHOUSE_USER=default`. Check memory and replay behavior before adopting the new line. |
| SeaweedFS | 4.58 | Use the publisher's S3 key variables. Its wrapper adds the server and S3 arguments and writes credentials under the data directory. Keep synthetic keys only. Check denial of anonymous listing, then perform a signed write and read before accepting storage compatibility. |
| Prometheus | 3.16.0 | Keep the same version. Invoke the binary directly to avoid duplicate flags and the wrapper's lifecycle API. Verify the configured scrape targets with the collector running. |
| Grafana | 13.4.0 | The [publisher rebuild](../../deploy/grafana/README.md) removes the plugin signatures. Require a fresh digest with a signed Prometheus backend. Verify the actual linked OpenFGA module. [The upstream module file](https://github.com/grafana/grafana/blob/v13.4.0/go.mod) selects v1.23.0. |
| Syft and Grype | 1.57.2 and 0.122.1 | The [Syft recipe](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/syft/melange.yaml) and [Grype recipe](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/grype/melange.yaml) patch the [archive reader](https://github.com/advisories/GHSA-8r27-mm5g-38ww) locally. Confirm that the attested source contains that change and that the linked binaries use it. Require an independent scan before running either candidate. |
| Gitleaks | 8.30.1 | The [recipe](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/gitleaks/melange.yaml) raises several module versions but does not enforce [Brotli 1.2.7](https://github.com/andybalholm/brotli/security/advisories/GHSA-c9gr-gmg4-2vqv). Require binary evidence on both platforms. If needed, apply [the rebuild patch](../../deploy/gitleaks/brotli.patch) to that exact source commit before the publisher's package build. The [preparation script](../../deploy/gitleaks/README.md) verified both recipe hashes, applied the patch and reproduced the expected build recipe digest. A rebuilt image needs its own signature, digest and reports. |
| actionlint | 1.7.12 rebuild | The [Dockerfile](../../deploy/actionlint/Dockerfile) pins Go 1.27.5, ShellCheck 0.12.0 and Python 3.13.18 by digest. It builds the exact Go module with the checksum database enabled and installs the [Pyflakes 3.4.0 wheel](https://pypi.org/project/pyflakes/3.4.0/) by SHA-256. The final index has not been built. |

The [entrypoint sources](https://github.com/quenchworks/images/tree/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps) inform the Compose changes. They must be compared with the actual signed build commits. All four service proposals use UID and GID 1001, drop every capability and bind only to loopback. Fresh named volumes isolate ClickHouse, SeaweedFS and Prometheus. Retain the previous volumes and the previous scanner database. Do not change their ownership or reuse them in trials.

### Grafana finding on December 15

The publisher [lists 15 rebuilt plugins](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/grafana/build.conf), including Prometheus. Its [recipe](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/grafana/melange.yaml) deletes their signature manifests and enables an unsigned-plugin list. This is a source review finding. Verification of the actual platform images is still pending. Under STOP-LINE 1 the base remains available for registry screening but cannot pass launch review. The [rebuild instructions](../../deploy/grafana/README.md) require a verified signed plugin and fresh image evidence. No signed replacement payload has been verified. The [preparation script](../../deploy/grafana/prepare.py) requests the [Prometheus plugin 13.4.0](https://github.com/grafana/grafana-prometheus-datasource/tree/v13.4.0) separately for each architecture. It verifies a Grafana signature and the full file inventory and requires a Trivy scan covering the actual backend. The Dockerfile excludes the entire unsigned bundle before copying a verified replacement. The local configuration clears the list by command-line override, disables plugin administration and makes the filesystem read-only outside temporary mounts. Catalog access failed locally, so no signed plugin or rebuilt image has been accepted.

### Independent screening before executing replacements

The screening host must fetch the OCI configuration blob referenced by each pinned Linux child manifest through the registry's `/blobs/` endpoint. Keep the original bytes as `amd64-config.json` and `arm64-config.json` beside the manifests. Limit registry metadata to less than 2 MiB per response. Use anonymous repository pull authorization at GHCR only. Allow HTTPS redirects to GitHub's package content host without forwarding the bearer token. No registry credentials or redirect URLs belong in the evidence bundle.

On collection and offline review, verify the SHA-256 and byte size of each child manifest and configuration against its parent descriptor. Require the configuration itself to name the expected Linux architecture, user `1001` or `1001:1001`, and one ordered root filesystem DiffID per compressed layer. Compare the reported user and ordered DiffIDs directly with that configuration. Changing all three reported DiffID lists together must still fail. Earlier screening bundles without configuration blobs require new collection. These checks provide screening evidence only. Both STOP-LINE reviews and the independent launch gate remain in force.

Validate the ordered layer list in the [Trivy 0.77.0 report](https://github.com/aquasecurity/trivy/blob/v0.77.0/integration/testdata/busybox-with-lockfile.json.golden) against the corresponding architecture manifest. Every compressed digest must match. Each uncompressed DiffID must agree with both the report list and the image configuration in the same position. Match the exact application version with only an optional numeric Wolfi packaging revision. A prerelease suffix cannot establish the final application version. The collector and the offline receipt reader enforce the same checks.

The receiving reviewer needs a way to detect a truncated, altered or stale transfer from an isolated screening host. The collector seals the review summary, tool versions and tool hashes with a SHA-256 receipt. The summary in turn names every input and hashes its raw evidence. Compare the receipt digest over a separate trusted channel. The [offline readback](../runbooks/image-review-kit.md#check-a-returned-screening-bundle) verifies both platforms against each current proposal and recomputes the findings. It reads saved Cosign outputs. Only the original verified Cosign invocation verifies the signatures. A local checksum supplies no publisher identity or launch clearance.

For these publisher inventories, require one unambiguous SPDX 2.3 path from the signed document to the application. The document must describe the pinned repository and index digest. That image must contain the expected package at the exact proposed version, allowing a numeric packaging revision. The reader rejects duplicate JSON keys, ambiguous identities and detached package entries. An index inventory cannot establish which binaries shipped in each child image. Inspect both Linux architectures separately.

1. Use the checkout or run `make review-kit` and follow the [portable kit instructions](../runbooks/image-review-kit.md). On an isolated host, provision independently verified Cosign 3.1.6 and Trivy 0.77.0 executables. Verify them against trusted release evidence before adding them to PATH. `make review-images` records their hashes. It never installs software or starts a container.
2. Run `make review-images`. The [review script](../../tools/scripts/review_images.py) rehashes the ten GHCR indexes and both Linux children of each. It checks workflow-specific signatures, SLSA subjects and commits, and SPDX subjects and package versions. It scans each child directly with Trivy, using a fresh cache and no ignore list. Each [Cosign attestation](https://github.com/sigstore/cosign/blob/v3.1.6/cmd/cosign/cli/verify/common.go) must match, including every envelope in a multi-record response. Original streams with multiple records use the extension `.jsonstream`. The results must match each child's config digest, platform and repository. Missing application or binary coverage, unexpected runtime users, modified findings and known vulnerable module revisions block review. Check the Grafana plugin separately and inspect the archive patch at the exact attested source. A Go replacement path alone cannot establish a fix.
3. Keep the entire `build/remediation/independent.*` directory. Check the database dates, package coverage, lower severity findings, unknowns, licensing and publisher identity. A partial folder or a zero exit code cannot authorize execution. This host lacked registry DNS, the two independent executables and Docker socket access. The signed outputs saved for Kafka and PostgreSQL passed offline claim and hash rechecks. No new signature verification or scan is claimed.
4. After review of the three build inputs, use `deploy/actionlint` as the only build context. Produce both Linux platforms in a controlled builder, capture the final index digest, provenance and SBOM, and independently scan both outputs. After promotion of reviewed tool digests, `python3 deploy/actionlint/check.py` requires a clean fixture and separate syntax, ShellCheck and Pyflakes diagnostics before scanning workflows. Run `bash tools/scripts/secret_scan.sh` for the working tree and history and `python3 tools/scripts/secret_controls.py` for all 14 Gitleaks controls. The runner refuses skipped tests. The cached macOS Gitleaks binary links an affected Brotli revision. Its synthetic control results cannot establish clearance.
5. Complete the Grafana rebuild review too. Only after independent review, update the Compose and executable tool pins to the approved indexes. Preserve the deny lists. Run [full validation](#full-validation). The historical `--candidates` command below still covers only Kafka and PostgreSQL. It does not exercise this review set.

After both owner closures, `make test-integration` also runs [four service checks](../../tests/integration/services_roundtrip.py) in a private project. It verifies a ClickHouse insert and read, rejects the default account and wrong password, creates a bucket, signs S3 writes and reads, compares the returned bytes, and checks denials for anonymous and incorrectly signed requests. It verifies the Grafana plugin signature and queries Prometheus through the provisioned data source. It uses temporary credentials, copied configs and anonymous volumes without published ports. A denial requires the expected [S3 error code](https://github.com/seaweedfs/seaweedfs/blob/4.58/weed/s3api/s3err/s3api_errors.go), so an HTTP 403 caused by clock skew fails the test. The master, filer and volume listeners use container loopback. The S3 gateway and its gRPC listener share an interface inside the network. Only S3 HTTP is published to host loopback. Migration and collector ingestion need separate tests.

## December 14 candidate results

The [second review](../certification/image-review.json) identifies the exact third-party builds now proposed in the [Compose file](../../deploy/docker-compose.yml). No service was started. Both versions match the original upstream releases. The platform and security reviews, isolated compatibility tests and owner clearance remain outstanding.

| QuenchWorks build | Platforms checked | Critical | High | Medium | Low | Negligible |
|---|---|---:|---:|---:|---:|---:|
| Kafka 4.3.2 | linux/amd64 and linux/arm64 | 0 | 0 | 3 | 0 | 0 |
| PostgreSQL 17.12 | linux/amd64 and linux/arm64 | 0 | 0 | 5 | 2 | 1 |

Counts are per platform. Native Grype 0.122.1 used the database built at 2026-12-14T06:33:18Z. The four reports had no ignored matches. The residual Kafka matches are in alsa-lib. PostgreSQL matches are in Python 3.13. Their references, pulled digests, architecture, child manifests, dates and hashes passed a separate verification. The candidate manifest at `build/vuln/candidates.wsyni9da/manifest.json` has SHA-256 `e6010354e865a54710d2adef6263d266b3fbb2f76ffa29f28bb7754eb97a5fc1`. These are point-in-time observations. The lower-severity matches and package coverage need review too.

The [Kafka build](https://github.com/quenchworks/images/tree/d07da6de0fe028827309a96d8d6f9ea41c39c608/apps/kafka) uses Java 21 and replaces bundled libraries. The [PostgreSQL build](https://github.com/quenchworks/images/tree/108e5abbd1572102eed61a4e1df326d5129b3d3d/apps/postgresql) includes Patroni dependencies and uses SCRAM for initial authentication. Review these changes and the publisher's maintenance process. Test KRaft configuration, compression, CLI support, PostgreSQL initialization and restart under the configured memory limits before accepting compatibility.

Both services run as `1001:1001` with all capabilities dropped. The proposed volumes `kafka43-qw-data` and `postgres17-qw-data` isolate the new ownership and layouts. Keep the old volumes intact. Never point a new entrypoint at an old cluster or change its ownership. After approval, initialize fresh synthetic data or use a separately reviewed logical export and restore. If compatibility fails, stop the trial and retain evidence. Do not revert to a flagged digest.

### Verify the publisher

[Publisher attestations](https://quench-works.com/docs/sbom/) establish the signing workflow for these two indexes. They carry no Apache, PostgreSQL project or OneMarket approval. Both image signatures, SLSA v1 provenance statements and SPDX 2.3 documents verified with [Cosign v3.1.6](https://github.com/sigstore/cosign/releases/tag/v3.1.6). The macOS arm64 executable had SHA-256 `0ce6045c42e9f21427b3a8b70d54b130ca35cdd88a38358cc303fc6fec7366ba`. The image signatures use the traditional format, selected explicitly in this version. The attestations use the standard verifier. Keep certificate and transparency checks enabled.

From the repository root, run the following with that Cosign version and Python with PyYAML. Store the output in a fresh review directory.

```bash
set -eu
out=$(mktemp -d)
echo "$out"
for service in kafka postgresql
do
  image=$(python3 -c 'import sys, yaml
key = {"kafka": "kafka", "postgresql": "postgres"}[sys.argv[1]]
pin = yaml.safe_load(open("deploy/scan-candidates.yaml"))["candidates"][key]["image"]
repo, digest = pin.split("@")
print(repo.rsplit(":", 1)[0] + "@" + digest)' "$service")
  identity="https://github.com/quenchworks/images/.github/workflows/build-$service.yml@refs/heads/main"
  set -- --certificate-identity "$identity" --certificate-oidc-issuer https://token.actions.githubusercontent.com "$image"
  cosign verify --new-bundle-format=false "$@" > "$out/$service-legacy-signature.json"
  cosign verify-attestation --type https://slsa.dev/provenance/v1 "$@" > "$out/$service-provenance.json"
  cosign verify-attestation --type https://spdx.dev/Document/v2.3 "$@" > "$out/$service-spdx.json"
done
```

Compare both attestation subjects to the repository and index digest, the source commit to the signature's workflow SHA and the SPDX package version to the proposed binary. The local verification outputs are under `build/remediation/signatures/`. Use the files with the names above. The initial default-format signature lookup failed and its empty output is excluded.

### Additional release blockers

The [review inventory](../certification/image-review.json) covers the 11 then-pinned indexes on both architectures, including four candidate reports and 18 supplemental registry reports from `build/remediation/diagnostic.lmropjvk/`. Every report was checked against the requested pin, pulled digest and architecture. The supplemental runs used the same native Grype build and database as the candidate screen. No project SBOM is included. None of these reports can authorize startup.

| Additional image | Critical | High | Principal review area |
|---|---:|---:|---|
| ClickHouse | 0 | 2 | libc6 and libc-bin |
| SeaweedFS | 0 | 13 | OpenSSL and BusyBox |
| OpenTelemetry Collector | 0 | 0 | Seven matches with unknown severity |
| Prometheus | 0 | 3 | BusyBox |
| Grafana | 1 | 22 | zlib, OpenSSL, BusyBox and OpenFGA |
| Syft | 0 | 1 | Go archive reader |
| Gitleaks | 17 | 130 | System libraries and Go dependencies |
| actionlint | 17 | 134 | System libraries and Go dependencies |
| Grype | 0 | 1 | Go archive reader |

The counts above apply separately to each architecture. The same advisory can affect multiple packages. Grafana has a Critical zlib match for CVE-2026-4738, also seen in the earlier Kafka image. The four newly flagged service digests are denied by the launch guard. [STOP-LINE 2](../incidents/STOPLINE-2.md) covers the tool images. The tool resolver retains the pins for inventory and refuses to run the flagged images. Obtain independent verification with reviewed tools before relying on the new inventory. The build metadata of the native Syft and Grype binaries also includes the [flagged archive library](https://github.com/advisories/GHSA-8r27-mm5g-38ww).

During review, the latest release pages for [Syft](https://github.com/anchore/syft/releases/tag/v1.57.2), [Grype](https://github.com/anchore/grype/releases/tag/v0.122.1), [Gitleaks](https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1) and [actionlint](https://github.com/rhysd/actionlint/releases/tag/v1.7.12) pointed to the same versions as the pins. The archive reader advisory listed no patched version. Review a maintained alternative or a verified rebuild with a corrected dependency. Changing the base layer alone leaves statically linked Go dependencies in place. Recheck both the executable and its runtime image.

### First screening round, superseded

The original proposed replacements failed screening. The locally verified macOS arm64 Grype 0.122.1 archive ran against both platforms using the earlier candidate list. No scanned image was started. The database reported a build time of 2026-12-14T06:33:18Z. Counts below are matches per package, version and advisory on each platform.

| Candidate | Platform | Critical | High | Medium | Low |
|---|---|---:|---:|---:|---:|
| Kafka 4.4.0 | linux/amd64 | 2 | 48 | 67 | 12 |
| Kafka 4.4.0 | linux/arm64 | 2 | 48 | 67 | 12 |
| PostgreSQL 17.12 Alpine 3.25 | linux/amd64 | 0 | 9 | 0 | 0 |
| PostgreSQL 17.12 Alpine 3.25 | linux/arm64 | 0 | 9 | 0 | 0 |

Grype still reported CVE-2026-111497 on brotli-libs and CVE-2026-4738 on zlib in both Kafka images. Each PostgreSQL image had three High advisories matching three BusyBox packages. The launch guard denies these two indexes as well as the original pair.

The local reports are in `build/vuln/candidates.sar5uzhe/`. The manifest SHA-256 is `7c14788ce8ae21ab1a9cf13928b4cf42814215145538e871ed38ee5c49945a40`. A separate verification of the four files checked the pinned indexes, platform digests, timestamps and report hashes. The gate refused 118 High or Critical matches. This is historical candidate evidence only. The full project and service scan remains outstanding.

## Earlier registry metadata review

The Docker server version request timed out after 10 seconds with socket access. The filesystem had 1,988 MiB free. A 64 KiB range read of the [December 14 Grype database](https://grype.anchore.io/databases/v6/vulnerability-db_v6.1.10_2026-12-14T00:26:31Z_1797229998.tar.zst) identified an expanded `vulnerability.db` of 2,917,023,744 bytes. The compressed archive is 221,503,937 bytes. At that point even a fresh native database alone exceeded local capacity. The original Kafka scan recorded 442,288,269 uncompressed image bytes. No service image was executed. Historical results under `build/vuln/*.json` remain intact.

The earlier screening file recorded both index and child manifest digests. The check used the public [Docker Registry manifest API](https://docs.docker.com/reference/api/registry/latest/operations/GetImageManifest/) and compared SHA-256 of downloaded manifest bytes with the Docker Hub tag metadata and child descriptors. Neither candidate is cleared.

| Candidate | Evidence | Remaining check |
|---|---|---|
| [Apache Kafka 4.4.0 JVM](https://kafka.apache.org/44/getting-started/docker/) | Both architectures share the first base layer with 4.3.2. The amd64 config lists Java 25.0.4.1+1. The second amd64 layer `sha256:f99db5f04f896356bdd837ec95e1a30a91acd5c885e89eba4d792c7a819ac679` contains brotli-libs 1.2.0-r1 and BusyBox 1.37.0-r31. | Subsequent layers can change the package database. The assembled filesystem, Java advisories, broker migration and KRaft compatibility still need review. |
| [PostgreSQL 17.12 on Alpine 3.25](https://hub.docker.com/v2/repositories/library/postgres/tags/17.12-alpine3.25) | Docker Hub supplied SPDX attestations for both architectures. Both list busybox, busybox-binsh and ssl_client 1.38.0-r9. The flagged runtime used 1.37.0-r31. | Re-scan both platforms and inspect compatibility against a disposable test volume. |

The PostgreSQL attestation blob digests were `sha256:51d2abc4df1627ca5338ee7928c02e0363a5c88035494fff17f918798d2ec0a6` for amd64 and `sha256:eff93fb19b80fd2bb17fc6f3b20e3d615187c37c5a073c1d3c1ecf45376fad89` for arm64. The observed Kafka index advertised provenance only. Digest checks bind metadata to the retrieved manifest. They do not independently establish publisher identity or vulnerability status.

## Screening with a small budget

Use an existing scanner host with network access, a working checkout and sufficient free space. The 4 GiB preflight floor is a local safety margin. Recheck available capacity for the scanner VM or temporary volume as well. Larger images and concurrent jobs may require more. Scans run serially. No script prunes images or volumes.

```bash
bash tools/scripts/vuln_scan.sh --candidates
```

This checks only Kafka and PostgreSQL on both Linux platforms. It needs a reviewed replacement for the denied Grype container. The native archive procedure used in the earlier investigation has been retired. Setting `ONEMARKET_GRYPE_ARCHIVE` now refuses even a candidate scan. The historical Grype database remains untouched.

## Full validation

Full scans also require Docker Buildx and registry access. The collector reads the original index bytes with `docker buildx imagetools inspect --raw` once per pinned reference and stores them as base64 in the `indexes` field of `manifest.json`. Review recomputes the pinned SHA-256 and requires one unambiguous Linux descriptor per requested architecture. The scanner's embedded manifest must match that descriptor's digest and size. The checks also bind the repository, image configuration, image ID, architecture and ordered layer identities. Duplicate JSON keys fail review. Regenerate full evidence that predates this check. Earlier candidate reports remain useful for triage only.

1. First replace and independently review the blocked tools and services. Platform and security review the candidate reports, publisher and proposed Compose changes before accepting the pins. Screening never updates Compose automatically. Keep the incident open until every requirement is satisfied.
2. Rebuild the CycloneDX with `make sbom`. Run `bash tools/scripts/vuln_scan.sh` for both amd64 and arm64. The older `--also-arm64` option is now redundant. The full pass requires approved pinned container tools. Save the unique full report directory printed at startup. An open incident still returns failure after producing the evidence.
3. Compare the project SBOM and every real service and tool image. The gate requires valid Grype 0.122.1 reports no more than one day old, a database built in the last five days, matching platforms and exact pins, an archive digest matching the project SBOM, all expected report hashes, no suppressed matches, a recorded pin list equal to the current pins, a `repoDigests` entry for the pinned digest in each image report, and zero High or Critical matches regardless of fix availability. These are operational guardrails. The working tree and evidence directory must be controlled by trusted reviewers. Local hashes provide no independent signature.
4. From the full checkout, run `python3 tools/scripts/image_scan.py --review-full build/vuln/full.XXXXXXXX` with the actual folder. It revalidates the project and all 22 image reports without invoking Docker or requiring an incident edit. Only a complete, current set can produce a manifest digest for owner review. This command has no launch authority.
5. The owner records resolution of STOP-LINE 2 and closes both incidents. See [Closing STOP-LINE 1](#closing-stop-line-1-owner-only). All previously flagged indexes and their known vulnerable child digests remain denied. On the approved test host, set `ONEMARKET_SCAN_REPORTS` to the full report directory and run `make test-integration`. Candidate, missing, stale, edited and incomplete reports fail validation before the integration script reaches Docker. Verify the intended Docker daemon architecture agrees with the platform scanned. Direct Compose use skips these checks.

Run `python3 -m unittest discover -s tools/scripts/tests -p test_image_scan.py` for the offline evidence and launch checks. Mocked checks cover preflight, isolated candidate screening, report identity, recency, completeness, severity, archive checksum refusal, independent incident closure and digest denial.

## Closing STOP-LINE 1, owner only

[The incident file](../incidents/STOPLINE-1.md) is the clearance record. Only the human owner edits it. Agents prepare evidence and reviews and stop there.

1. Read the platform and security reviews, and the full scan folder printed by `vuln_scan.sh`. A candidate scan folder does not count.
2. Compute the hash of its manifest. The manifest holds the hash of every report, the SBOM and the pins that were scanned.

   ```bash
   shasum -a 256 build/vuln/full.XXXXXXXX/manifest.json
   ```

3. In the incident file, record who reviewed the evidence. Add this line once, alone, with the 64 lowercase hexadecimal characters from step 2:

   ```text
   Cleared-Scan-Manifest: sha256:<64 hex>
   ```

4. Change the end of the first line from ` · OPEN` to ` · CLOSED`.
5. Set `ONEMARKET_SCAN_REPORTS` to the same folder and run `make test-integration`.

With a CLOSED heading the gate still refuses if the line is missing, malformed, repeated or names another manifest. Do not mention the label anywhere else in the file, because that counts as a second line. Reports expire after one day, so a later launch needs a new scan and a new hash from the owner. Remove the old line when adding the new one.

The tool incident must independently have a first line ending in ` · CLOSED`. A new full scan, including the one in CI, cannot match a hash recorded before it ran. For a passing result, the gate requires both closed records and the valid manifest line in STOP-LINE 1. It checks the new results independently. Only the launch gate compares the hash. This record does not prove who wrote it. That depends on the guard, on review and, once a remote exists, on branch protection.

## Isolated broker round trip after clearance

`make test-integration` runs the [Kafka test](../../tests/integration/kafka_roundtrip.py). It first checks the environment, incident, full report set, image pins, host free space and local socket. With an unreachable engine it prints SKIPPED. After those checks it builds a temporary one-service Compose definition using the reviewed Kafka digest. It sets no host ports, uses a private internal network and never attaches a developer volume. A unique project name and a check for existing containers isolate every invocation.

The test [waits for Compose health](https://docs.docker.com/reference/cli/docker/compose/up/), queries broker capabilities and creates a unique topic with one partition and one replica. The [console producer](https://github.com/apache/kafka/blob/4.3.2/tools/src/main/java/org/apache/kafka/tools/ConsoleProducer.java) sends one synthetic JSON line synchronously with `acks=all`. The [console consumer](https://github.com/apache/kafka/blob/4.3.2/tools/src/main/java/org/apache/kafka/tools/consumer/ConsoleConsumerOptions.java) reads partition zero from the earliest available offset. The bytes must match exactly. One broker exercises an acknowledged write and read. Multi-replica durability and failover require separate tests.

Each Docker invocation has a timeout. Cleanup attempts to delete the topic only after successful creation. Even when a command fails, [Compose teardown](https://docs.docker.com/reference/cli/docker/compose/down/) targets the temporary project and its anonymous volumes. A teardown failure fails the test. Preserve the printed project identifier for investigation if Docker becomes unreachable mid-run.

Run `python3 -m unittest discover -s tools/scripts/tests -p test_kafka_roundtrip.py` without Docker to check the command sequence, timeout handling, record comparison and cleanup against a fake CLI. Live execution remains blocked by STOP-LINE 1. The full scan and launch gate require the CycloneDX and all 22 image reports, one per pin and platform. Existing local CycloneDX image declarations and historical Grype source metadata matched the expected schema. Historical SBOM findings came from an earlier project build and supply no clearance for the current checkout.

## Isolated database round trip after clearance

After the Kafka check, the [PostgreSQL test](../../tests/integration/postgres_roundtrip.py) repeats the [shared preflight](../../tests/integration/isolated.py). It creates a separate private project with a new anonymous data volume, generated credentials and no published ports. It verifies version 17.12 over TCP, commits one uniquely identified row, stops and restarts the same container, and checks for exactly that row. Cleanup removes only the test project and its temporary storage. This is an orderly restart test. Abrupt database failure and migration still require separate evidence.

Run `python3 -m unittest discover -s tools/scripts/tests -p 'test_*_roundtrip.py'` for the three simulated CLI suites. The controls check failure paths without making any Docker calls. All three live entry points refused to run while STOP-LINE 1 was open.
