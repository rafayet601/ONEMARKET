# Investor access and issuer disclosures

SYNTHETIC_REFERENCE · DEV or SIM · offline only

Run `make run-access` at the repository root. This builds both tools, exercises a fresh application through identity verification and all partner decisions, runs a separate rejection, then validates and publishes two versions in English and Bengali. It compares the recovered status with the original, verifies eight output hashes and independently compares the publications with the submitted source. Look for the new private directory under `build/access/`.

Use only the supplied synthetic records. Do not enter actual identity documents, account numbers or issuer data. No service, signing key, Docker image or network listener is needed.

## Replay the steps individually

After `make build`, use a private temporary directory for each independent run.

```bash
export ONEMARKET_ENV=SIM
umask 077
run="$(mktemp -d build/journey.XXXXXX)"
cases=tests/fixtures/access
build/tools/accessctl "$cases/application.json" "$run/case"
build/tools/accessctl "$cases/verified.json" "$run/case"
build/tools/accessctl "$cases/journey.json" "$run/case"
build/tools/accessctl status "$run/case" 2026-12-14T10:15:00.000000000Z
build/tools/accessctl "$cases/rejected.json" "$run/denied"
```

| Input | Expected observation |
|---|---|
| application | PENDING with IDENTITY next. A matching subject and valid consent alone cannot approve the case. |
| verified | Identity stub approved. NITA is next and the application stays PENDING. |
| journey | All five stubs approved. The AD stub reported FX APPROVED and REPATRIATION IN_REVIEW. Each request has its own owner and times. |
| rejected | A signed identity refusal terminates this separate history. |

The first file holds a synthetic applicant, document identifier, matching subject, expiry and a versioned consent grant for three named purposes. Requests use a digest of this record. The ordered partner stages, account token requirements and delivery window come from [syn-access](../../config/rules/syn-access.r1.json). A callback signs the canonical message prefixed with `onemarket.access.callback.v1` and a zero byte. Its nonce, application digest, original request and time, stage, owner, status, time of decision and any account token are bound together. Only synthetic token values are accepted in the account field. Exact redeliveries have no effect. A conflicting nonce or request, missing signature, wrong signer, invalid sequence or late response fails the entire proposed extension.

The trusted local driver supplies event receipt times and the as-of clock. A status query must include all archived events. At either expiry the active case reads EXPIRED. A local applicant withdrawal records REVOKED and stops subsequent processing. Prior signed responses remain in the audit trail. The simulator tracks decisions without opening accounts or moving funds.

## Publish and read a correction

```bash
files=tests/fixtures/disclosure
build/tools/disclosurectl validate "$files/original.json"
build/tools/disclosurectl publish "$files/original.json" "$run/filings"
build/tools/disclosurectl publish "$files/amendment.json" "$run/filings"
build/tools/disclosurectl read "$run/filings" 1 en
build/tools/disclosurectl read "$run/filings" latest bn
```

Validation checks the issuer grant on the filing date, issuer signature, taxonomy ID, entity, reporting date, currency and exponent, nonnegative integer minor amounts, exact concept set, balance equation and bilingual copy. The issuer signs the canonical filing prefixed with `onemarket.disclosure.filing.v1` and a zero byte. Publication additionally requires a complete verified lineage. An amendment advances exactly one version, names the prior signed source SHA-256, keeps issuer, series and context unchanged, has a later timestamp and explains the correction in both languages. A retry of the original cannot move the latest revision backwards.

The [synthetic taxonomy](../../config/rules/syn-disclosure.r1.json) defines a single-context, JSON balance sheet exercise. It uses XBRL-style concepts and units. No regulatory taxonomy, XML parser or accounting assurance is implied. Language checks require script presence. Translation quality requires human review.

The Go `disclosure.Handler(root, dir)` binds a single archive to `GET /v1/filings/{version}/{language}`. Use a positive revision or `latest` and `en` or `bn`. The JSON response includes the selected text, facts, context, source and predecessor hashes, with a representation-specific ETag. Tests call the handler in memory. There is no listener or HTTP write route.

## Storage and recovery

- The independent [local pins](../../config/synthetic/) cover the dated draft packs, including the synthetic public keys. Submitted records cannot supply a trust anchor. A new profile needs a new reviewed revision, pin, fixtures and expected outputs. These files confer no service activation.
- Use one private directory per case or filing series. The writer locks the directory, syncs each temporary file and links the next numbered record without replacement. Files use mode 0600 and new directories use 0700. Preserve the private directory and keep it out of telemetry and public exports.
- After interruption, replay the same input. A surviving prefix is verified before extension. Unlinked pending files do not count as history. For a conflict or damaged record, preserve the directory, compare against the trusted input and investigate. Never edit an earlier revision to force replay.
- The local filesystem and operator are trusted. Test signing material is reproducible and has no real authority. The simulator cannot detect every coordinated replacement or removal of a history tail without an independent external checkpoint. Production custody, access policies, retention and residency remain outside this profile.

See [ADR-0010](../../adr/ADR-0010-synthetic-access-disclosure.md) and [M5 evidence](../certification/M5-evidence.md).
