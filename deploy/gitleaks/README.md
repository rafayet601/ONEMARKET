# Gitleaks fallback

If the candidate fails the dependency review, run `python3 deploy/gitleaks/prepare.py`. For offline use, add `--source /path/to/images/apps/gitleaks` from the [pinned publisher revision](https://github.com/quenchworks/images/tree/772ab7e53ab1d30a591a963ef3526b327442b0d4/apps/gitleaks). It verifies the two inputs and the patch, then writes a fresh review directory. The patch raises the [Brotli floor](https://github.com/andybalholm/brotli/security/advisories/GHSA-c9gr-gmg4-2vqv) to 1.2.7 and checks the linked Go modules for Brotli, compress and x/text.

Review the rendered recipes before building. Follow the [publisher build steps](https://github.com/quenchworks/images/blob/772ab7e53ab1d30a591a963ef3526b327442b0d4/.github/workflows/build-gitleaks.yml) with independently trusted Melange and apko on isolated native Linux builders. Use a separate copy of the rendered directory per architecture. From each copy run the following with `ARCH` set to `x86_64` or `aarch64` as appropriate.

```sh
set -eu
umask 077
case "$ARCH" in x86_64|aarch64) ;; *) exit 1 ;; esac
melange keygen melange.rsa
melange build melange.yaml --arch "$ARCH" --signing-key melange.rsa --out-dir ./packages
apko build apko.yaml onemarket/gitleaks:8.30.1-review image.tar --arch "$ARCH"
```

Keep the ephemeral APK signing key private to each builder. Record tool and resolved package versions because Wolfi packages can change. Inspect the new image, the included Git CLI, actual linked Go modules, and both platform scans before executing the replacement. Capture the final signed index digest and SBOM. The local build does not inherit publisher attestations.

The fallback also checks the compiler in the final binary's `go version -m` output. It uses the December 8 patch releases in the [Go release history](https://go.dev/doc/devel/release) as its baseline, 1.26.12 for 1.26 and 1.27.5 for 1.27. Keep the actual version evidence for each build. Unversioned, prerelease, repeated and replaced dependencies require review. The rendered `melange.yaml` must have SHA-256 `47d332925e04cd87c1acc270baefd113c53e5d84b961c9963f89e87734f735fe`.

After the reviewed index is selected in the executable tool inventory, run `bash tools/scripts/secret_scan.sh` and `python3 tools/scripts/secret_controls.py` on both platforms. Require all 14 controls to run. Preserve both incident records and the remaining release checks.
