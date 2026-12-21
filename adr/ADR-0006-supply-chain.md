# ADR-0006: Build inputs, SBOM and provenance

Status: Proposed
Approver: PENDING_HUMAN
Approved-on: PENDING_HUMAN
Date: 2026-12-13
Tasks: P00-E03-T01
Supersedes: none

## Context

The spec asks for signed artifacts, reproducible builds, an SBOM, provenance and pinned dependencies, with digests in controlled CI. REQ-SC-001 requires signed provenance and an SBOM for every release. This ADR records the controls that exist in the repository on 2026-12-15 and names what they do not cover.

**CI has never run.** The repository has local commits and no remote. Every statement below about CI describes `.github/workflows/ci.yml` as written, not observed behavior.

## Decision

### 1. Every build input is pinned by content

| Input | Pin | Where | Enforced by |
|---|---|---|---|
| Container images | `name:tag@sha256:<index digest>` | `deploy/docker-compose.yml`, `deploy/tool-images.yaml` | `lint_pins.py` |
| GitHub actions | 40-character commit SHA, version in a comment | `.github/workflows/ci.yml` | `lint_pins.py` |
| Python packages, CMake and Ninja in CI | version and SHA-256 | `tools/scripts/requirements*.txt` | `pip --require-hashes` |
| chdb-core, optional | version and one SHA-256 per platform wheel | `tools/replayctl/requirements.txt` | `pip --require-hashes --no-deps --only-binary=:all:` |
| Review builds | base image digests and dependency pins | `deploy/actionlint/`, `deploy/grafana/`, `deploy/gitleaks/` | independent review and fresh output scans required |
| Vendored C++ code | SHA-256 | `cmake/third_party/components.json` | `cmake/ThirdParty.cmake` fails the configure step |
| Go modules | version and hash | `go.mod`, `go.sum` | the Go command when it downloads a module, and `go mod verify` for a cached one |

`latest` is rejected even when a digest follows it. A pin changes only in a reviewed change that says where the new value came from. Pins stop silent replacement. They do not show that the pinned version is safe.

### 2. Dependencies

- **doctest 2.5.3** is vendored as one header with its license. It is used in tests and never linked into a service.
- **`github.com/santhosh-tekuri/jsonschema/v6` v6.0.3** (Apache-2.0) is used only by `tools/schemactl`, together with `golang.org/x/text` v0.41.0, which it imports. `go.sum` also lists `github.com/dlclark/regexp2`, which only the validator's own tests use; it is not built.
- **chdb-core 26.11.1** (Apache-2.0) is an embedded ClickHouse used only by `tools/replayctl` to store and query synthetic tick history. Wheels for macOS arm64 and Linux x86-64 are pinned in `tools/replayctl/requirements.txt`. It is installed into the ignored folder `build/md-python`, so the wheel is not in the archive. syft lists packages named in requirements files, so the next `make sbom` should list it. That has not been observed. `make test-history`, `run-mvp` and `certify` need it. It is a large native binary, and `security` has not recorded a review of it.
- Packages under `go/` import only the standard library today. A service that needs a module states the reason in its own ADR.

The validator is a dependency because "valid JSON Schema 2020-12" is a claim about an external standard. A checker written here would share our misunderstandings of it. This one ships the metaschema, compares integers exactly, and is given a loader that refuses every fetch. `schemactl` adds its own stricter profile on top: unknown keywords are errors.

`security` reviewed the two Go modules on 2026-12-14 and found them acceptable for a build tool. `go mod verify` passed offline, the built dependency list contains neither `net/http` nor `os/exec`, and `schemactl` refuses fetches. The modules were not audited line by line. Using either one in a service needs a new review.

The cost is that a clean clone no longer builds entirely offline. C++ and `go/` still do. `tools/schemactl` needs the two modules from a module proxy or a warm cache, and so do `make build`, `gen-contracts`, `test-unit`, `test-property` and `lint`, which build or vet all Go packages.

### 3. Toolchain

| Tool | Local | CI |
|---|---|---|
| Go | at least 1.25; `GOTOOLCHAIN=local` stops silent toolchain downloads | 1.27.5 by version |
| Python | at least 3.9 | 3.12.16 by version |
| C++ compiler | Homebrew LLVM or any compiler with `<expected>` | gcc 14 from the runner image |
| Runner | none | `ubuntu-24.04`, a label |

**The runner image is the weakest pin.** GitHub replaces the contents of that label in place, and gcc 14 and the system libraries come with it. Two CI runs of one commit can therefore use different compilers. Go and Python are fixed by version, not by a digest recorded here.

This does not meet the spec's digest requirement. Nothing may be called a release until builds run in a container pinned by digest that holds the compiler, Go, Python, CMake and Ninja. This ADR does not waive that requirement. Any waiver belongs to `security` and a human.

### 4. Build output, SBOM and provenance

- `make sbom` writes `build/dist/onemarket.tar.gz` and `build/sbom/onemarket.cdx.json` (CycloneDX). Archive order, times, owners and modes are fixed, and Go is built with `-trimpath -buildvcs=false`.
- The archive holds sources and the installed C++ binaries `exchange-sim`, `risk-gateway` and `md-reconstructor`. Build tools and the fault injection executable are excluded from bin/.
- `sbom_merge.py` records the archive's SHA-256 in the SBOM, so pairing an SBOM with another build is detected.
- syft runs from a pinned image without network access. `sbom_merge.py` adds what syft cannot see: vendored headers, Compose images and tool images. Operating system packages inside those images are not listed.
- Missing Docker is a failure of `make sbom`, never a skip.
- **The attested archive and SBOM must be the scanned ones.** In CI only the `package` job builds them. `vuln-scan` downloads them, scans that SBOM, and records both hashes after the scan. `attest` signs only if both files match the hashes from `package` and from `vuln-scan`.
- The vulnerability scan reads the SBOM and the pinned images. It does not unpack the archive.
- In CI, the isolated `attest` job attests provenance and the SBOM for the archive with `actions/attest`. Only that job holds `id-token: write` and `attestations: write`. Every other job has `contents: read`.
- `attest` checks out nothing, builds nothing and runs no repository code. The package job has no signing identity. Attestation waits for package, tests, lint, contract checks and scans. Enforcement on a remote remains unverified (F-13).

### 5. Secrets

- The repository holds synthetic values only. `.env.local`, `.env.prod*` and `secrets/` are ignored by git.
- gitleaks runs without network access, locally through `make verify` and in the `secret-scan` job, over the files git would commit and over history. It requires a reviewed pinned replacement image. The earlier native exception is revoked.
- The history scan covers every ref, files marked `-diff`, and what merge commits introduce. Every source is also scanned without its path, because the default rules skip names such as `go.sum`, images and `node_modules/`.
- Suppressions live in `.gitleaks.toml`, owned by `security`. Each names one file and one exact value.
- The ADR checker alone retains read-only checkout credentials to fetch its base. Build and signing jobs disable credential persistence.

### 6. Native scanner exceptions revoked on 2026-12-15

The [tool incident](../docs/incidents/STOPLINE-2.md) also affects the earlier workstation paths. Both variables below now refuse execution. The Grype archive extractor has been removed. No native Gitleaks digest is approved. The table preserves the historical builds for identification.

| Revoked variable | Former build | SHA-256 | Historical limits |
|---|---|---|---|
| `ONEMARKET_GITLEAKS_BIN` | gitleaks 8.30.1 executable, macOS arm64 | `ba52fb1bfabbcde42f032afad3d6e0b19dff8ed105229a16e7caa338bbc0e84f` | refused when `CI` is set; absolute path; a private copy is hashed and run; same configuration and options as the image |
| `ONEMARKET_GRYPE_ARCHIVE` | Grype 0.122.1 release archive, macOS arm64 | `8bbb3c01695d1e954875cf9f7403c5d3cdb652caf763867955fad520e3cd6c00` | refused when `CI` is set; only with `--candidates`, so its reports never clear STOP-LINE 1; run from a private folder |
| `ONEMARKET_GRYPE_ARCHIVE` | Grype 0.122.1 release archive, Linux x86-64 | `f1ba7e2917ee1395618de20a98da0aa7c0fb1788927797651047c50502a37538` | as above |

A native run has less isolation than the container: it runs as the user, with the user's file and network access. The pin shows which file ran. It does not show that upstream built it safely. Historical native results predate quarantine and cannot clear either incident.

### 7. What has and has not been shown

| Claim | Evidence on 2026-12-14 |
|---|---|
| Working tree has no detected secret | scan run locally with native gitleaks, no finding |
| History has no detected secret | scan run locally with native gitleaks over the one commit that existed, no finding |
| SBOM is produced and lists both Go modules | run locally |
| Same inputs give the same archive on one machine | reported in `docs/architecture/supply-chain.md`; not repeated for this ADR |
| Same archive on two machines | **not tested** |
| Workflow runs; runner has the expected tools | **never run**. The `vuln-scan`, `package` and `attest` jobs exist as definitions only |
| The attested files are the scanned files | the hash comparison is tested locally; **never run** in CI |
| Provenance and SBOM attestations can be created and verified | **never run**; on a private repository GitHub requires Enterprise Cloud |
| Known vulnerabilities in pinned versions | Grype found blocking image vulnerabilities. See [STOP-LINE 1](../docs/incidents/STOPLINE-1.md). |

REQ-SC-001 is not met until an attestation has been created in CI and verified from outside it.

The owner decided on 2026-12-14 that M0 may close without an observed CI run, with CI recorded as unproven. That decision does not meet REQ-SC-001 or waive it.

## Consequences

- Swapping an image, action, package, module or vendored file fails a check instead of passing unnoticed.
- Pins age. Grype identifies known issues. Pin changes require review.
- Before the first release: a build container pinned by digest, an observed CI run that includes the `vuln-scan` and `attest` jobs, closure of STOP-LINE 1 and STOP-LINE 2, and a successful external verification of an attestation.

## Alternatives

- **A validator written here for the keywords in use.** Keeps the offline build and drops two modules, but the tool would then certify its own reading of the standard. Rejected while the module stays confined to one tool.
- **`go mod vendor`.** Restores the offline build at the cost of committing third-party source to review. Worth choosing if the module proxy becomes a problem.
- **Catch2 through FetchContent.** Adds a download to every clean build. Rejected.
- **Pinning by tag or version alone.** Tags move. Rejected.
- **Using scanners installed on the host.** An arbitrary binary from `PATH` is not pinned, and local and CI results could differ. Rejected. Section 6 records the withdrawn exceptions.

## Evidence status

| Fact | Source | Status |
|---|---|---|
| Pins and workflow content | files in this repository | Internal, read on 2026-12-14 |
| Images, actions, Python packages and doctest match their public sources | threat model, T05, by `security` | Internal review; not repeated here |
| The two Go modules are acceptable for a build tool | review by `security` on 2026-12-14 | Internal review with the limits in section 2 |
| Native scanner hashes match the upstream releases | recorded in the scripts when the pins were added | Internal; not repeated here |
| Go module hashes match the public checksum database | checked by the Go command on download, with `GOSUMDB=sum.golang.org` | Observed locally on 2026-12-13 |
| GitHub updates runner images under a fixed label | recalled from GitHub documentation | PROGRAM_ASSUMPTION |
| Attestations on private repositories need Enterprise Cloud | recalled from GitHub documentation | PROGRAM_ASSUMPTION; confirm when a remote exists |
| Go verifies module content against `go.sum` | recalled; `go mod verify` passed locally | PROGRAM_ASSUMPTION |
| The validator compares integers exactly | 2^64 - 1 accepted and 2^64 rejected by the sample set | Tested here |
