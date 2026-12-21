#!/usr/bin/env bash
# Scans the files git would commit, and the history if there is one. Findings
# can be excepted only in .gitleaks.toml: inline gitleaks:allow comments are
# ignored, and a .gitleaksignore file is an error.
#
# Each source is scanned twice. The first pass knows every path. The second gets
# the same content as a stream without paths, because the default gitleaks rules
# skip go.sum, images, node_modules/ and other names wherever they appear.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
private="$(mktemp -d)"
stage="$private/sources"
trap 'rm -rf "$private"' EXIT
# STOP-LINE 2. The old macOS 8.30.1 executable links the affected Go
# dependencies. A future native build needs independent review and a
# source change here. Environment values can only select the file.
blocked_native_sha256=ba52fb1bfabbcde42f032afad3d6e0b19dff8ed105229a16e7caa338bbc0e84f
approved_native_sha256=''
native="${ONEMARKET_GITLEAKS_BIN:-}"
if [ -n "$native" ]; then
  [ -z "${CI:-}" ] || die "native scanner is disabled in CI"
  [[ "$approved_native_sha256" =~ ^[a-f0-9]{64}$ ]] && [ "$approved_native_sha256" != "$blocked_native_sha256" ] \
    || die "STOP-LINE 2: no approved native Gitleaks build"
  case "$native" in /*) ;; *) die "native scanner needs an absolute path" ;; esac
  [ -f "$native" ] && [ -x "$native" ] || die "native scanner unavailable"
  # Hash and run one private copy, so replacing the original between the two
  # steps changes nothing.
  cp "$native" "$private/gitleaks"
  chmod 500 "$private/gitleaks"
  native="$private/gitleaks"
  actual="$(shasum -a 256 "$native" | cut -d ' ' -f 1)"
  [ "$actual" = "$approved_native_sha256" ] || die "unverified native scanner"
  echo "== native Gitleaks sha256:$actual"
else
  scanner_image="$(tool_image gitleaks)" || exit 1
  docker_up || die "secret scan needs Docker to run the pinned gitleaks image; nothing was scanned"
fi
stage_sources "$stage"

ignore_files="$(find "$stage" -iname .gitleaksignore)"
[ ! -e .gitleaksignore ] || ignore_files="$ignore_files .gitleaksignore"
[ -z "$ignore_files" ] || die "a .gitleaksignore file is not allowed; exceptions go in .gitleaks.toml after review by security"

options=(--no-banner --no-color --redact --verbose --exit-code 1 --ignore-gitleaks-allow --gitleaks-ignore-path /nonexistent)
# --text shows files that a -diff attribute marks as binary. -m shows what a
# merge commit itself introduced.
history=(--full-history --all --text -m --no-ext-diff --no-textconv)
# The files with an exception in .gitleaks.toml. An exception names a path, so
# it cannot apply to a stream. The first pass always scans these.
excepted=contracts/events/test-vectors/uuidv7.v1.json

scan_stream() { # reads stdin
  if [ -n "$native" ]; then
    "$native" stdin --config .gitleaks.toml "${options[@]}"
  else
    docker run --rm -i --network none --cap-drop=ALL --security-opt=no-new-privileges \
      --read-only --user=1001:1001 \
      -e GITLEAKS_CONFIG_TOML="$(cat .gitleaks.toml)" \
      "$scanner_image" stdin "${options[@]}"
  fi
}

history_refs() {
  git -C "$1" rev-parse --verify HEAD
  git -C "$1" for-each-ref --sort=refname --format='%(refname) %(objectname)'
}

# Writes every staged file after a line of text. gitleaks drops input that starts
# like a binary file.
tree_stream() {
  python3 - "$stage" "$excepted" <<'PY'
import os, sys
top, excepted = sys.argv[1:]
out = sys.stdout.buffer
out.write(b"stream\n")
for folder, folders, names in os.walk(top):
    folders.sort()
    for name in sorted(names + [f for f in folders if os.path.islink(os.path.join(folder, f))]):
        full = os.path.join(folder, name)
        path = os.path.relpath(full, top)
        if path == excepted:
            continue
        if os.path.islink(full):
            out.write(os.readlink(full).encode("utf-8", "surrogateescape"))
        else:
            with open(full, "rb") as handle:
                out.write(handle.read())
        out.write(b"\n")
PY
}

failed=0
echo "== gitleaks: working tree"
# .gitleaks.toml expects the files under /src.
if [ -n "$native" ]; then
  (cd "$stage" && "$native" dir . --config .gitleaks.toml "${options[@]}") || failed=1
else
  scan_copy gitleaks "$stage" /src dir /src --config /src/.gitleaks.toml "${options[@]}" || failed=1
fi
echo "== gitleaks: working tree, without paths"
tree_stream | scan_stream || failed=1
if is_git_root && git rev-parse --verify -q HEAD >/dev/null; then
  echo "== gitleaks: history"
  if [ -n "$native" ]; then
    "$native" git . --config .gitleaks.toml "--log-opts=${history[*]}" "${options[@]}" || failed=1
  else
    # safe.directory does not grant UID 1001 access to a 0700 checkout.
    # Use the local Git transport to avoid hard links and the original Git
    # config. Only this copy inside the 0700 temporary directory changes mode.
    mirror="$private/history"
    git -c protocol.allow=never -c protocol.file.allow=always clone \
      --quiet --mirror --no-local --template= -- "$ROOT" "$mirror"
    # Include detached HEAD and all refs, including unmerged branches.
    history_refs "$ROOT" > "$private/expected"
    history_refs "$mirror" > "$private/current"
    cmp -s "$private/current" "$private/expected" || die "incomplete history mirror"
    cp .gitleaks.toml "$mirror/.gitleaks.toml"
    chmod -R a+rX "$mirror"
    docker run --rm --network none --cap-drop=ALL --security-opt=no-new-privileges \
      --read-only --user=1001:1001 --mount "type=bind,source=$mirror,target=/repo,readonly" \
      -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/repo \
      "$scanner_image" git /repo --config /repo/.gitleaks.toml "--log-opts=${history[*]}" "${options[@]}" || failed=1
  fi
  echo "== gitleaks: history, without paths"
  git --no-pager log -p -U0 --no-color "${history[@]}" -- . ":(exclude,top)$excepted" | scan_stream || failed=1
else
  echo "SKIPPED: history scan, no commits"
fi
[ "$failed" -eq 0 ] || die "secret scan found something, or did not complete. A finding without a file that appears only in a pass without paths is in a path gitleaks skips by default, such as go.sum, an image or node_modules/"
