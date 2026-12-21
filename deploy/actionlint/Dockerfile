# Review build only. Use deploy/actionlint as the context, never the source tree.
# Build on each native platform after verifying and screening the three inputs.
FROM ghcr.io/quenchworks/images/go:1.27.5@sha256:ee36b73de5024f3f64168201881e6194614e3f55d49a7f5d58540310a3d6d658 AS builder
ENV GOTOOLCHAIN=local CGO_ENABLED=0 GOBIN=/tmp/bin GOSUMDB=sum.golang.org
RUN ["/usr/bin/go", "install", "-trimpath", "github.com/rhysd/actionlint/cmd/actionlint@v1.7.12"]

FROM ghcr.io/quenchworks/images/shellcheck:0.12.0@sha256:1f4314c65340ecacbfccce719f7471ac5be9d06a8cb2fb06fb375ec7b77530ca AS shellcheck

FROM ghcr.io/quenchworks/images/python:3.13.18@sha256:7ddb2b1681b7df89e8afd3b09d9ea6c884edef80d6797de490e0472db6d8c8b3
USER 1001:1001
COPY requirements.txt /tmp/requirements.txt
RUN ["/usr/bin/python3", "-m", "pip", "install", "--require-hashes", "--only-binary=:all:", "--no-deps", "--no-cache-dir", "--disable-pip-version-check", "--target=/home/nonroot/lib", "-r", "/tmp/requirements.txt"]
COPY --from=builder /tmp/bin/actionlint /usr/local/bin/actionlint
COPY --from=shellcheck /usr/bin/shellcheck /usr/local/bin/shellcheck
ENV PYTHONPATH=/home/nonroot/lib PYTHONDONTWRITEBYTECODE=1
# check.py independently tests both helpers before linting the actual workflows.
ENTRYPOINT ["/usr/local/bin/actionlint", "-shellcheck", "/usr/local/bin/shellcheck", "-pyflakes", "/home/nonroot/lib/bin/pyflakes"]
