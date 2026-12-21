# Supply chain

Design for P00-E03. Status: Proposed. The decision record is [ADR-0006](../../adr/ADR-0006-supply-chain.md), which is also Proposed and awaits human approval. This page describes what the repository does now.

CI is defined in `.github/workflows/ci.yml` and **has never run**, because the repository has no remote. OneMarket has no verified release attestation. The [publisher signatures](image-remediation.md#verify-the-publisher) cover only the two proposed external image indexes. The owner decided on 2026-12-14 that M0 may close without an observed CI run, recorded as unproven. REQ-SC-001 stays unmet until a CI run has produced an attestation that was verified from outside.

## What is pinned

| Input | Pinned by | Recorded in |
|---|---|---|
| Container images | tag and multi-arch index digest | `deploy/docker-compose.yml`, `deploy/tool-images.yaml` |
| GitHub actions | full commit SHA | `.github/workflows/ci.yml` |
| Python packages, CMake and Ninja in CI | version and SHA-256 | `tools/scripts/requirements*.txt` |
| chdb-core 26.11.1, optional | version and SHA-256 per wheel | `tools/replayctl/requirements.txt` |
| Markets WebSocket transport, optional | version and SHA-256 per wheel | `dashboard/requirements-markets.txt` |
| Proposed actionlint and Grafana builds | base index digests, Pyflakes wheel hash, actionlint module version | `deploy/actionlint/`, `deploy/grafana/` |
| doctest | vendored file, SHA-256 checked at configure time | `cmake/third_party/components.json` |
| Go modules | version and hash. CI also runs `go mod verify`. | `go.mod`, `go.sum` |

`tools/scripts/lint_pins.py` rejects:

- undigested images, actions without a commit SHA, and `latest` anywhere, including with a digest
- in workflow steps, shell scripts, Makefiles and Dockerfiles: `docker run` of an unpinned image, `pip install` without `--require-hashes`, a download piped into an interpreter, and `go install` without an exact version

It reads commands as text. It cannot see a command assembled at run time, or a file that is downloaded and run in a later step.

Go and Python in CI are pinned by exact version, not by digest. The runner image and its gcc 14 are pinned only by the label `ubuntu-24.04`, which GitHub updates in place. The spec asks for digests in controlled CI, so this gap must close before anything is released. The likely fix is a digest-pinned build container.

## Choices

**doctest, vendored.** One MIT-licensed header, used only in tests and never linked into a service. Vendoring keeps the C++ build offline.

**Two Go modules, not vendored.** `github.com/santhosh-tekuri/jsonschema/v6` and the `golang.org/x/text` it imports are used only by `tools/schemactl`. ADR-0006 gives the reasons. A clean clone therefore needs a module proxy or a warm cache for `make build`, `test-unit`, `test-property`, `gen-contracts` and `lint`. The C++ build needs no network.

**SeaweedFS as the object store.** Apache-2.0, published regularly with versioned multi-arch images. Only its S3 API is exposed, so it can be replaced without code changes. Object immutability has not been tested here.

**One pinned scanner image for local and CI runs.** Syft, Gitleaks and Grype use the digests in `deploy/tool-images.yaml`. [STOP-LINE 2](../incidents/STOPLINE-2.md) currently blocks all four pinned Docker tools, including actionlint. The resolver refuses these digests and the flagged child manifests even under a new tag. [Review proposals](image-remediation.md#third-review-round) are separate from executable tool pins. syft and gitleaks have no network access. grype needs it.

**Native overrides are quarantined.** The macOS Gitleaks binary is denied. No replacement executable is approved. The native Grype archive path has been removed, including for candidate scans. Both override variables fail closed. Use the [independent review kit](../runbooks/image-review-kit.md) for the separate Cosign and Trivy review. It cannot authorize execution.

## Build outputs

`make sbom` writes two files:

- `build/dist/onemarket.tar.gz`: all sources and the C++ binaries `exchange-sim`, `risk-gateway` and `md-reconstructor`. Binaries from `go/` would be added, but every Go command is under `tools/` today. Names are sorted, and times and owners are fixed, so the same inputs give the same bytes on one machine. Reproducibility between machines has not been tested.
- `build/sbom/onemarket.cdx.json`: CycloneDX. syft cannot see vendored headers or Compose images, so `sbom_merge.py` adds them from the files above, and records the archive's SHA-256. Operating system packages inside those images are not listed.

`schemactl` is in the archive as source but not as a binary. It checks contracts at build time, no service runs it, and leaving it out keeps two third-party modules out of what is shipped.

## Signing

Build each pair under a fresh `build/package.*` directory. The scanner must exit successfully without an out-of-memory kill. Merge the image and vendored declarations from that staged source. Require the current pins, the exact archive hash, the expected project and Syft version, both Go dependencies, all pinned Python requirements and the vendored C++ dependency. A missing dependency fails the build. The [publisher](../../tools/scripts/publish_package.py) serializes writers, retains earlier files in the work directory under `previous/` and rolls back detected installation errors. Publication uses separate directory renames. Readers still need to verify the binding, including after an interrupted process.

The archive and SBOM that are attested must be the ones that were scanned.

1. `package` is the only job that builds them. It has `contents: read` and records both SHA-256 values.
2. `vuln-scan` downloads them and builds nothing. After the scan it checks that the SBOM names this archive and that both files still match `package`, then records both hashes.
3. `attest` compares its own download with the hashes from both jobs before it attests provenance and the SBOM. A missing hash fails the comparison.

`attest` is the only job with `id-token: write` and `attestations: write`. It runs only for pushes to the default branch, checks out nothing, builds nothing and runs no repository code.

This keeps build code away from the signing identity. It does not make the build trustworthy: a compromised build still gets a valid attestation for what it produced. GitHub offers attestations on private repositories only with Enterprise Cloud.

## Vulnerabilities

`tools/scripts/vuln_scan.sh` scans the SBOM, including both Go modules, and every pinned image on both `linux/amd64` and `linux/arm64`. It runs in `make verify` and in the `vuln-scan` job, prints every High and Critical finding, and fails if there is one. Nothing is filtered, with or without a fix, and a report that contains suppressed matches is refused.

If SBOM generation fails, `make verify` blocks the dependent scan. The scanner and launch gate verify the exact archive digest declared by the SBOM. The evidence folder records the image pins that were scanned. Evidence is refused if those pins differ from the current ones, or if a report's own `repoDigests` name another digest. Evidence made before this check has no pin list and is refused. These are local hashes, not signatures: anyone who can write the whole folder can forge it.

- The grype database changes daily and cannot be pinned, so results change without a commit. The report prints the database's build date.
- Go's own standard library is checked only inside compiled binaries. The archive holds none, so it is not covered.
- `attest` requires a passing vulnerability job, property suite and contract check. No remote run has established provenance.

Accepting a finding is a decision for `security` and a human.

## Decision records

`tools/scripts/check_adr_immutability.py` enforces `adr/README.md`. It checks the header format, numbering and index on every `make lint`, and compares with the base commit when there is one. When a clone has no origin branch, it also compares every commit with its parents, so an edit committed after acceptance is found. Undoing that edit in a later commit does not clear it. A shallow clone reports SKIPPED. The success message says what was compared and how many ADRs were Accepted there.

- An ADR that is Accepted on the base keeps its path, mode and exact bytes. A file that cannot be parsed there is treated the same way.
- The change that accepts an ADR may alter only `Status`, `Approver` and `Approved-on`.
- A new ADR starts as Proposed.

**A pull request can change this checker, the workflow that runs it, or both.** It protects nothing by itself. It becomes a control only when branch protection makes it a required check, the version that runs comes from the base branch, and someone else must review changes to it. Setting that up needs a remote and a human. The check also cannot tell who approved an ADR, only that a name is there.

## Secrets

`make verify` and CI run gitleaks over the files git would commit and over the history of every ref. The history scan includes files that a `-diff` attribute hides and content that a merge commit introduced.

The Docker history scan compares HEAD and every ref with a private bare mirror before running Gitleaks. It mounts the mirror read-only for UID 1001, leaving private checkout permissions unchanged. Actionlint mounts only staged workflow YAML after passing the four diagnostic fixtures. Future local actions or configuration files need separate coverage.

Both CI and local verification require all 14 live scanner controls. A skipped test fails the control run. The default gitleaks rules skip some names entirely, including `go.sum`, `.svg` and `node_modules/`. Each source is therefore scanned a second time as a stream without paths. A finding there shows no file name. The one file with an exception is left out of that pass only, because an exception is tied to a path. If `security` adds an exception for another file, add the file to `excepted` in `secret_scan.sh`; until then the scan fails.

Inline `gitleaks:allow` comments are ignored, and a `.gitleaksignore` file fails the scan. The only place for an exception is `.gitleaks.toml`, owned by `security`. A change to that file can still hide a secret, so it needs review.

Every credential in `deploy/` is synthetic. Every Make target and script refuses to run when `ONEMARKET_ENV` is anything but `DEV` or `SIM`, in the process environment or in the env file. Running `docker compose` directly skips that check.
