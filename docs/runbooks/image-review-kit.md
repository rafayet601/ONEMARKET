# Independent Docker review kit

Both STOP-LINE incidents remain open. This kit is for screening only. It contains a subset of the SIM checkout, including synthetic environment defaults and historical findings. It has no launch clearance records. Do not start Compose or execute the proposed images.

From the full checkout, `make review-kit` writes a local archive and prints its SHA-256. Inspect the allowlisted contents before any transfer. Compare the archive digest on the isolated review host with the value from the originating checkout using a trusted channel. Extract into a new directory. In `review-kit/`, check the file hashes and inspect the scripts before running them. The enclosed hashes detect changes but do not authenticate the sender.

Use a clean Python environment with Python 3.9 or newer, PyYAML 6.0.3 from the pinned requirements, Git, Bash, tar and shasum. The following tests use simulated tools and require no registry or daemon.

Use a fresh archive containing `dashboard/requirements-markets.txt`. This
file lets the reviewer check that the SBOM includes the pinned WebSocket
library. The offline review does not install that library or start a server.

```sh
set -eu
shasum -a 256 -c SHA256SUMS
export ONEMARKET_ENV=SIM
python3 -m unittest discover -s tools/scripts/tests -v
```

For the independent registry review, provision Cosign 3.1.6 and Trivy 0.77.0 from independently verified release artifacts. Verify their signatures and checksums before adding them to PATH. Provide public registry, trust service and database access and enough temporary disk for the largest image and database. Retain both platforms' raw OCI config blobs and scanner database metadata files alongside their reports. Earlier bundles missing these files need fresh collection. Run the following from the same directory.

```sh
python3 tools/scripts/review_images.py
```

Keep the entire new `build/remediation/independent.*` folder, including failures. Compare the ten pins with the full checkout. Require both Linux architectures for each pin, review all findings, and inspect the attested source and linked dependencies. The ten inputs include three actionlint base images. The final actionlint and Grafana images and any rebuilt Gitleaks image need separate build evidence, signatures and scans. See `deploy/grafana/README.md` for the signed plugin requirement, `deploy/gitleaks/README.md` for the fallback and `docs/architecture/image-remediation.md` for the remaining checks in the full checkout. A passing review cannot promote a tool, clear either incident or substitute for the full 23 reports.


For Syft and Grype, allow access to `raw.githubusercontent.com` and the
public GHCR blobs. Keep each app's `melange.yaml`, `reader.go` and both
platforms' `*-layer-*.blob` files inside the private receipt directory.
Treat the blobs as quarantined software. The collector and offline reader
inspect them in memory without extracting or running them. A missing file,
an unreviewed recipe, or an unexpected binary requires a new review.
The scanner rebuild checks in `docs/architecture/scanner-rebuild.md` explain
why a local module replacement can still produce a blocking Grype finding.
These checks cannot waive any scan or authorize use of either tool.

Compare the compiler from each platform's inline Go build data to that
executable's Trivy `stdlib` record. Expect a single matching inventory
and a complete version. The [Go release history](https://go.dev/doc/devel/release)
lists the December 8 security updates used for the current screening
baseline, 1.26.12 and 1.27.5. Read `docs/architecture/scanner-rebuild.md`
for the comparison procedure.

## Collect and return the Grafana plugin reviews

Grafana needs two separate Prometheus plugin receipts in addition to the registry review. Verify the local GnuPG `gpgv` and the pinned signing key on both hosts as described in `deploy/grafana/README.md`. Collection requires Grafana catalog and Trivy database access. The offline test fixtures simulate the verifier and scanner.

```sh
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py amd64
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py arm64
```

Each successful run writes `receipt.json` after staging and prints its SHA-256. Send the two labeled digests through a separate trusted channel. Return each complete `build/remediation/grafana-ARCH.*/` directory unchanged, including the original ZIP, catalog, raw reports and `context/.dockerignore`. Preserve all modes, including `0755` for context directories and the backend and `0644` for assets. Keep notes outside the bundle. Do not introduce links.

Keep the raw `trivy-db.json` from each plugin review with its `trivy.json` and `evidence.json`. Compare the raw metadata hash to `db_sha256`. Both Trivy and Grype evidence must use a database built or updated no later than five minutes after the scan, even when each timestamp separately passes its age check.

On the receiving host, use the trusted checkout or verified kit. Set each `*_DIR` variable to the returned directory containing that platform's receipt and each `*_SHA256` to its independently received digest.

```sh
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py amd64 --check "$AMD64_DIR" --sha256 "$AMD64_SHA256"
ONEMARKET_ENV=SIM python3 -B deploy/grafana/prepare.py arm64 --check "$ARM64_DIR" --sha256 "$ARM64_SHA256"
```

These offline checks use local `gpgv` to reauthenticate each ZIP, verify the complete context against the signed plugin and the local `Dockerfile` and `.dockerignore`, and recheck saved scan evidence. They need no network, Trivy or Docker. An incomplete or changed bundle requires fresh review. A pass covers one platform's plugin input only and grants no build, launch, promotion or STOP-LINE clearance.

## Check a returned screening bundle

Keep the entire screening directory and record the printed SHA-256 of `receipt.json` on the trusted host. Send the receipt digest through an independent trusted channel. On receipt, use the matching full checkout or a verified copy of this kit. Set `REVIEW_DIR` to the returned directory and `REVIEW_SHA256` to the trusted digest.

```sh
ONEMARKET_ENV=SIM python3 -B tools/scripts/review_images.py --check "$REVIEW_DIR" --sha256 "$REVIEW_SHA256"
```

This checks the current proposals, raw manifests, saved publisher claims, package scans, database dates and reported findings without running downloaded code. Checksums only establish agreement with the trusted record. Review the original Cosign verification, confirm the tool hashes against independently authenticated releases and compare the build recipes with their sources. Missing receipts, incomplete folders, expired reports or inconsistent results require fresh screening. A consistent bundle with blocking findings still fails. No outcome here permits a launch or closes either incident.
