# shellcheck shell=bash
# Shared helpers. Source this file; do not execute it. Must work on bash 3.2 and
# with a repository path that contains spaces.
# Other shells leave BASH_SOURCE empty, which would make ROOT resolve to /.
[ -n "${BASH_SOURCE[0]:-}" ] || { echo "common.sh needs bash" >&2; return 1; }
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P)"
SCRIPTS="$ROOT/tools/scripts"
cd "$ROOT"

# shellcheck disable=SC2034  # used by the scripts that source this file
MIN_GO=1.25 MIN_CMAKE=3.28 MIN_PYTHON=3.9

die() { echo "error: $*" >&2; exit 1; }

not_implemented() { # <milestone> <reason>
  echo "NOT_IMPLEMENTED ($1): $2" >&2
  exit 3
}

version_ge() { # <have> <want>
  [ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | sed -n 1p)" = "$2" ]
}

go_version() { GOTOOLCHAIN=local "$1" env GOVERSION 2>/dev/null | sed 's/^go//'; }

# Sets GO to the first Go that is new enough. GO=<path> overrides the search but
# not the version check. Homebrew is tried before PATH because macOS machines
# often carry an older /usr/local/go.
resolve_go() {
  local candidate version seen=""
  if [ -n "${GO:-}" ]; then
    set -- "$GO"
  else
    set -- /opt/homebrew/bin/go "$(command -v go || true)" /usr/local/go/bin/go
  fi
  for candidate in "$@"; do
    [ -n "$candidate" ] && command -v "$candidate" >/dev/null 2>&1 || continue
    version="$(go_version "$candidate")"
    if [ -n "$version" ] && version_ge "$version" "$MIN_GO"; then
      GO="$candidate"
      # Never let an old Go silently download a newer toolchain.
      export GOTOOLCHAIN=local
      return 0
    fi
    seen="$seen $candidate($version)"
  done
  die "no Go >= $MIN_GO found.${seen:+ Rejected:$seen.} Set GO=/path/to/go."
}

# Prints the C++ compiler that cmake/Toolchain.cmake will choose.
resolve_cxx() {
  local root
  if [ -n "${CXX:-}" ]; then echo "$CXX"; return; fi
  if [ "$(uname -s)" = Darwin ]; then
    for root in "${ONEMARKET_LLVM_ROOT:-}" /opt/homebrew/opt/llvm /usr/local/opt/llvm; do
      if [ -n "$root" ] && [ -x "$root/bin/clang++" ]; then echo "$root/bin/clang++"; return; fi
    done
  fi
  command -v c++ || true
}

env_file() {
  if [ -f "$ROOT/.env.local" ]; then echo "$ROOT/.env.local"; else echo "$ROOT/.env.example"; fi
}

command -v python3 >/dev/null || { echo "error: python3 is required" >&2; exit 1; }

check_env() { python3 "$SCRIPTS/check_env.py" --env-file "$(env_file)"; }

# The timeout matters: `docker info` can hang while Docker Desktop is starting.
docker_up() {
  python3 - <<'PY'
import subprocess, sys
try:
    r = subprocess.run(["docker", "info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    sys.exit(0 if r.returncode == 0 else 1)
except (OSError, subprocess.TimeoutExpired):
    sys.exit(1)
PY
}

# The fixed project name keeps every command away from containers we do not own.
compose() {
  docker compose -p onemarket --env-file "$(env_file)" -f "$ROOT/deploy/docker-compose.yml" "$@"
}

tool_image() { python3 "$SCRIPTS/lint_pins.py" --print-tool-image "$1"; }

is_git_root() { [ "$(git -C "$ROOT" rev-parse --show-toplevel 2>/dev/null || true)" = "$ROOT" ]; }

# Copies the files git would commit into <dest>. Outside a git checkout, a
# throwaway index applies .gitignore, so both cases leave out the same files.
stage_sources() {
  local tmp=""
  mkdir -p "$1"
  set -- "$1" git -C "$ROOT" -c core.excludesFile=/dev/null
  if ! is_git_root; then
    tmp="$(mktemp -d)"
    git init -q --bare "$tmp"
    set -- "$@" --git-dir="$tmp" --work-tree="$ROOT"
  fi
  "${@:2}" ls-files -z -co --exclude-standard | python3 -c '
import os, sys
for n in sys.stdin.buffer.read().split(b"\0"):
    if n and os.path.lexists(n):
        sys.stdout.buffer.write(n + b"\0")' | tar --null -T - -cf - | tar -xf - -C "$1"
  [ -z "$tmp" ] || rm -rf "$tmp"
  # The scanners may run as another user. An unreadable file must not be skipped.
  chmod -R a+rX "$1"
}

# scan_copy <tool> <folder> <path in container> <arguments...>
# Runs a pinned scanner, without network, on a copy of <folder>. A bind mount
# would fail: Docker Desktop stops seeing a path once any parent folder has been
# deleted and recreated, which every rebuild does.
scan_copy() (
  image="$(tool_image "$1")" || exit 1
  id="$(docker create --network none --cap-drop=ALL --security-opt=no-new-privileges \
    -e SYFT_CHECK_FOR_APP_UPDATE=false "$image" "${@:4}")" || exit 1
  trap 'docker rm -f "$id" >/dev/null' EXIT
  docker cp -q "$2/." "$id:$3" || exit 1
  docker start -a "$id" || exit 1
  # Require the scanner itself to have exited cleanly, including when the
  # client detaches without reporting the container process's exit status.
  [ "$(docker inspect --format '{{.State.Status}}:{{.State.ExitCode}}:{{.State.OOMKilled}}' "$id")" = exited:0:false ]
)

# Every script that sources this file refuses to run above the ceiling. Exit
# code 4 is used for nothing else.
check_env >/dev/null || exit 4
