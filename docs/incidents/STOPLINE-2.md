# STOP-LINE 2 · 2026-12-14 · OPEN

**Scope.** Hold execution of the affected Docker build tools and release. [STOP-LINE 1](STOPLINE-1.md) separately holds the local service stack and integration. Preserve both sets of evidence. The offline SIM journey remains available.

**Detection.** Registry-only screening of the remaining pinned indexes found the following package matches on each of linux/amd64 and linux/arm64. Grype 0.122.1 used the database built 2026-12-14T06:33:18Z. No target container was run. These matches do not establish exploitation.

| Pinned tool | Critical | High | Examples |
|---|---:|---:|---|
| actionlint 1.7.12 | 17 | 134 | libcrypto3 and libssl3, including CVE-2026-31789 |
| Gitleaks 8.30.1 | 17 | 130 | libcrypto3, libssl3 and brotli-libs |
| Syft 1.57.2 | 0 | 1 | github.com/blakesmith/ar |
| Grype 0.122.1 | 0 | 1 | github.com/blakesmith/ar |

The [advisory for the archive reader](https://github.com/advisories/GHSA-8r27-mm5g-38ww) also warrants review of native builds. Local Go build metadata showed the same module revision in the downloaded Syft and Grype executables. The scanner itself is in scope, so obtain independent verification. Native diagnostics cannot establish clearance. Preserve the [digest and report inventory](../certification/image-review.json) and local reports in `build/remediation/diagnostic.lmropjvk/`.

**Containment and exit.** The tool resolver rejects the four affected immutable indexes. Keep the pins visible to inventory. Replace or rebuild with reviewed dependencies and verify publisher identity, package contents, CLI compatibility and both architectures on a trusted scanner host. Re-run scanner controls and check all pins and the newly packaged project for High and Critical matches without suppression. Platform and security must review the evidence. Only the human owner can document clearance and close this record. The service launch gate requires both incidents resolved and the reviewed full scan manifest under STOP-LINE 1.
