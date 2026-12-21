# Grafana rebuild for review

The [publisher recipe](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/grafana/melange.yaml) removes plugin signature manifests and enables an unsigned list. The [build configuration](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/grafana/build.conf) includes Prometheus 13.3.2 and reports fixes in rebuilt backends. Do not restore the old files or copy an old signature onto a different executable. Grafana [verifies signed plugins at startup](https://grafana.com/docs/grafana/latest/administration/plugin-management/plugin-sign/). The original publisher image is a quarantined input.

## Prepare and inspect each platform

Both archive preparation and final image inspection require the exact backend name from [Grafana's metadata](https://raw.githubusercontent.com/grafana/grafana-prometheus-datasource/v13.4.0/src/plugin.json) with the [platform suffix](https://github.com/grafana/plugin-ci-workflows/blob/ci-cd-workflows/v12.1.1/actions/internal/plugins/package/package.sh#L140-L153). Preserve the hyphens in the executable stem. Linux amd64 requires `gpx_grafana-prometheus-datasource_linux_amd64` and Linux arm64 requires `gpx_grafana-prometheus-datasource_linux_arm64`. Reject a renamed file, a mismatched manifest or an ELF binary for another architecture.

The [13.4.0 plugin source](https://github.com/grafana/grafana-prometheus-datasource/tree/v13.4.0) specifies the [Prometheus ID and executable](https://github.com/grafana/grafana-prometheus-datasource/blob/v13.4.0/src/plugin.json). A source tag does not prove catalog availability, compatibility of the built package or vulnerability status. No preapproved plugin is included. Preparation cannot authorize an image or start a service.

Use a trusted isolated host with independently verified GnuPG `gpgv` and Trivy 0.77.0 on PATH. Verify the [pinned Grafana public key](https://github.com/grafana/grafana/blob/v13.4.0/pkg/plugins/manager/signature/statickey/static_retriever.go) and its continued validity before use. The expected fingerprint is `F33B25B691074E84636570F37E4D0C6A708866E7`. [GnuPG documents](https://gnupg.org/documentation/manuals/gnupg/gpgv.html) that gpgv trusts supplied keys without testing expiration or revocation. A key change requires review. Use Python 3.9+ and the repository's pinned PyYAML.

Run from the checkout or verified review kit. Keep the output directories separate.

```sh
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py amd64
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py arm64
```

The script uses the [Grafana catalog protocol](https://github.com/grafana/grafana/blob/v13.4.0/scripts/download-catalog-plugins.sh). It requires one active release with a platform-specific SHA-256. To use saved catalog responses, append `--source /path/to/platform-inputs` with that platform's `versions.json` and `prometheus-13.4.0-linux-ARCH.zip` in the directory. Replace ARCH with amd64 or arm64. Trivy still requires database access.

- The script validates the archive checksum, uses a private keyring containing only the pinned public key, and reads the manifest plaintext authenticated by gpgv. It checks release, organization, exact file inventory, content hashes and Linux executable architecture. It rejects links, aliases, unexpected binaries, changed files and missing signatures.
- [Trivy rootfs](https://trivy.dev/docs/latest/coverage/language/golang/) examines the installed Go binary. The script requires standard library and plugin SDK coverage, a current database, no suppressed findings and no High or Critical matches. Raw scan reports remain under `build/remediation/grafana-ARCH.*/` for review, including reports with blocking results. Scan failure prevents creation of the build context.
- Review `signature.json`, `trivy.json`, `trivy-db.json`, `evidence.json`, the saved catalog and the complete context. Compare the database file's SHA-256 to `db_sha256` and its `UpdatedAt` to `db_updated`. A database update more than five minutes after the scan invalidates the result. Confirm source and dependency provenance, the release checksum and all remaining findings. Do not proceed with partial outputs.

## Check returned plugin inputs

Successful staging writes `receipt.json` last and prints its SHA-256. Record the digest with the architecture on the collector. Send each digest to the reviewer through a separate trusted channel. Preserve the entire output directory, including the original platform ZIP, `versions.json`, reports, receipt and `context/`. Keep notes outside the bundle. Preserve hidden files and modes, including `0755` for context directories and the backend and `0644` for assets. Do not add files or use hard links or symbolic links.

On the receiving host, independently verify the local `gpgv` and the pinned signing key as above. Use a trusted checkout or verified kit matching the collector. Set `AMD64_DIR` and `ARM64_DIR` to the returned directories containing the receipts. Set `AMD64_SHA256` and `ARM64_SHA256` from the separately received digests.

```sh
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py amd64 --check "$AMD64_DIR" --sha256 "$AMD64_SHA256"
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py arm64 --check "$ARM64_DIR" --sha256 "$ARM64_SHA256"
```

Each check reauthenticates the archived plugin with local `gpgv`, verifies the Linux architecture and compares the full staged inventory, bytes and modes against the signed contents and the local `Dockerfile` and `.dockerignore`. It checks the base pin, saved scan target, backend coverage, findings and database timing offline. It uses no network, Trivy or Docker and never runs plugin code. Confirm the collector's tool hashes against trusted releases. The reviewer's verified `gpgv` build may differ.

Retain failed evidence for investigation and obtain a fresh, complete review for any rejected platform. A pass covers only that platform's plugin input. Both STOP-LINEs remain open. These checks grant no build, launch or promotion authority.

## Build and verify under the existing holds

1. Complete the independent base review first. On each native Linux builder, use only the corresponding validated `context/` folder with its generated copy of the [Dockerfile](Dockerfile). The builder must support [COPY --exclude](https://docs.docker.com/reference/dockerfile/#copy---exclude) from Dockerfile frontend 1.19. The scratch stage omits the publisher's entire bundled plugin directory before adding the signed data source. It runs no publisher binary during the build.
2. Inspect the final filesystem without running the image. Require exactly the signed plugin inventory, readable as UID 1001. Confirm the Grafana server, entrypoint, user, writable directories and configuration. Preserve the empty command-line override. [Grafana configuration loading](https://github.com/grafana/grafana/blob/v13.4.0/pkg/setting/setting.go) ignores empty config file and environment values but applies command-line properties last.
3. Record final native manifests, multi-platform index, signed provenance, SBOM and fresh unsuppressed scans. The original publisher signature cannot authorize a rebuild. Promote only after independent review and keep the old digest denied.
4. Only after full clearance, run the isolated integration suite. It checks the [plugin settings response](https://github.com/grafana/grafana/blob/v13.4.0/pkg/api/plugins.go) for the expected ID, type and [valid signature](https://github.com/grafana/grafana/blob/v13.4.0/pkg/plugins/models.go) before querying Prometheus through Grafana.
