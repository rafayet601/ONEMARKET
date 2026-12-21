# STOP-LINE 1 · 2026-12-13 · OPEN

**Scope.** Stop local Compose startup, service integration and release of the pinned stack. The offline exchange has no dependency on these services. No evidence of exploitation or actual loss was observed.

**Detection.** The M1 verification run used the repository's pinned Grype scanner for linux/amd64. The registry scan of apache/kafka:4.3.2 at digest `sha256:852a0d49fc4e656b022e7f23785411802c9a088c78a7c5e39f33969de9c227a7` reported the following Critical matches.

| ID | Component | Found | Scanner's fixed version |
|---|---|---|---|
| CVE-2026-111497 | brotli-libs | 1.2.0-r1 | 1.2.1-r0 |
| CVE-2026-4738 | zlib | 1.3.2-r1 | 1.4-r0 |

The same scan reported 49 High matches in Kafka and three High package matches for CVE-2026-140044 in PostgreSQL. Evidence is in `build/vuln/` and `build/m1-verify.log`. The scan reads registry layers without running the services.

**Containment and exit.** No service startup or deployment. CI attestation depends on a successful vulnerability scan. Platform and security must review replacement digests, re-scan the SBOM and all image pins with no High or Critical matches, and document clearance before restarting this workstream. Keep existing data volumes intact. Do not suppress findings.

**Scan completeness.** The registry check exhausted available space during the ClickHouse scan. The Docker client stalled and was stopped. The incomplete ClickHouse result and remaining images are unverified. Run the replacement scan on a host with adequate spare space. The original SBOM report is historical evidence. After the approved Docker Desktop restart the engine responded, no OneMarket containers were running, and Grype found zero matches in the rebuilt project SBOM. This does not clear any registry image.

## 2026-12-14 follow-up · OPEN

The Docker engine version check timed out after 10 seconds. A fresh Grype database alone requires 2,917,023,744 bytes, exceeding the observed 1,988 MiB of free host space. No service was started. The old registry evidence remains in place.

[Candidate screening and review instructions](../architecture/image-remediation.md) cover two verified image references for assessment and a checksum-pinned, Docker-independent candidate screening path. Neither candidate has a completed Grype scan. Runtime pins remain unchanged. The integration script now checks documented closure, denies the two original flagged digests and requires full matching scan evidence before startup. An open incident also blocks a successful full release scan. Registry metadata and package inventories cannot close this incident.
