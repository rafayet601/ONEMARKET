# Independent Syft and Grype rebuild checks

P00-E03 · Proposed · 2026-12-15 · Both STOP-LINE incidents remain open

## Why the module path is insufficient

The [ar advisory](https://github.com/advisories/GHSA-8r27-mm5g-38ww)
lists no fixed release. The reviewed publisher recipes for
[Syft](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/syft/melange.yaml)
and [Grype](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/grype/melange.yaml)
copy the module locally, add a negative-size check and compile with a local
replacement. [Trivy 0.77.0](https://github.com/aquasecurity/trivy/blob/v0.77.0/pkg/dependency/parser/golang/binary/parse.go#L92-L121)
reports the replacement path. The path by itself says nothing about the code
shipped at that path.

[Syft 1.57.2](https://github.com/anchore/syft/blob/v1.57.2/syft/pkg/cataloger/golang/package.go#L12-L40)
keeps the original module name for absolute filesystem replacements and
turns the local development version into an empty string.
[Grype 0.122.1](https://github.com/anchore/grype/blob/v0.122.1/grype/matcher/internal/language.go#L16-L46)
skips the literal [unknown version](https://github.com/anchore/grype/blob/v0.122.1/grype/matcher/internal/distro.go#L115-L117)
but its [version criterion](https://github.com/anchore/grype/blob/v0.122.1/grype/matcher/internal/only_vulnerable_versions.go#L9-L17)
accepts all versions when empty. A match can persist even with the patch.
Only a fresh scan on the actual content can resolve that question. Preserve
every finding. If blocked, require a new publisher build with a reviewed,
versioned fixed dependency or a reviewed replacement implementation.
Never filter, rename or hide a package to clear a finding.

## Go compiler and package identity

The [saved incident inventory](../certification/image-review.json) includes
High and Critical findings against the Go standard library in Gitleaks.
A report with no findings can still describe that same build. As of
December 16, compare the reported standard library with the December 8
security updates on both branches in the [Go release history](https://go.dev/doc/devel/release).
The local screening baseline is 1.26.12 on 1.26 and 1.27.5 on 1.27.
Continue to require current, unsuppressed scans. A version check alone
cannot establish the absence of vulnerabilities.

For each expected Go target use exactly one Trivy binary inventory with one
record per required module. Do not combine incomplete records or accept
conflicting compiler versions. Apply the same checks to the standalone
Grafana plugin and to the bundled backend separately from the server.
Read the complete compiler version from the first inline Go build field
of each Syft and Grype ELF. Match it against the platform's package inventory
both during collection and after transfer. Preserve malformed or conflicting
reports for review. This step never executes the candidate.

For the [Gitleaks fallback](../../deploy/gitleaks/README.md), apply the same
baseline to the compiler recorded by `go version -m` on the final binary.
Keep the module checks and reject missing, ambiguous and unreleased versions.
Test the metadata check on synthetic text. Reproduce the recipe from the
two pinned publisher files without starting a builder.

## Collection and offline verification

1. Verify the existing signed index, build provenance and package claims.
   Fetch the recipe at the attested workflow commit and the upstream
   [reader.go](https://github.com/blakesmith/ar/blob/809d4375e1fb5bb262c159fc3ec2e7a86a8bfd28/reader.go)
   at the exact module revision. Compare their bytes against reviewed hashes
   and independently reproduce the two edits without executing the recipe.
2. For both Linux children, fetch the digest-addressed registry blobs.
   Check the compressed and uncompressed hashes against the verified
   manifest and configuration. Inspect bounded layers in memory. Reject
   conflicting paths, obscured files and links in the executable path.
   Never extract an archive to the host or run a candidate.
3. Check the matching ELF architecture, Go build information, main program,
   exact original module and adjacent replacement, and the patch-specific
   diagnostic in read-only data. Confirm that the entrypoint uses this file.
   Require the existing Trivy module and platform evidence as well.
4. Save these inputs under the existing hashed evidence inventory. Recheck
   them offline against the separately trusted receipt digest. Previous
   receipts missing scanner rebuild evidence require recollection.

The checks establish consistency between a reviewed recipe and observable
binary metadata. A string or build record cannot establish control flow or
reproducible byte identity. The reviewer still needs trusted build provenance,
independent scans and the existing release and owner gates. A failed check
does not authorize an alternative scanner.
