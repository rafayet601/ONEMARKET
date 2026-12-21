#!/usr/bin/env bash
# build.sh [release|asan-ubsan]: configure and build C++ for one preset. The
# release preset also builds Go.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
preset="${1:-release}"

if [ "$preset" = release ] && { [ -L build ] || [ -L build/tools ]; }; then
  die "refusing a linked build or tools directory"
fi
cmake --preset "$preset"
cmake --build --preset "$preset"
# The configure-time check cannot see flags added to individual targets.
if grep -nE -e '-ffast-math|-Ofast|-funsafe-math-optimizations|-ffinite-math-only|-fassociative-math' "build/$preset/compile_commands.json"; then
  die "forbidden math flag in build/$preset/compile_commands.json"
fi

if [ "$preset" = release ]; then
  resolve_go
  "$GO" build -trimpath -buildvcs=false ./...
  # `go build -o <dir>` fails when there are no main packages, so ask first.
  mains="$("$GO" list -f '{{if eq .Name "main"}}{{.ImportPath}}{{end}}' ./...)"
  # Services under go/ are released. Build tools under tools/ are not.
  rm -rf build/go
  # Keep the installed tools available to running SIM clients during rebuilds.
  stage="$(mktemp -d build/.tools.XXXXXXXX)"
  trap 'rm -rf "$stage"' EXIT
  trap 'exit 1' HUP INT TERM
  set --  # collect the expected tool names, including the empty-set case
  if [ -n "$mains" ]; then
    while IFS= read -r package; do
      case "$package" in
        onemarket/go/*) folder=build/go ;;
        *)
          folder="$stage"
          name="${package##*/}"
          case "$name" in ""|.|..) die "invalid tool name" ;; esac
          [ ! -e "$stage/$name" ] && [ ! -L "$stage/$name" ] || die "duplicate tool name"
          set -- "$@" "$name"
          ;;
      esac
      mkdir -p "$folder"
      "$GO" build -trimpath -buildvcs=false -o "$folder/$(basename "$package")" "$package"
    done <<< "$mains"
  fi
  mkdir -p build/tools
  # Serialize publishers, validate the whole set, then atomically replace each
  # entry. Never copy across devices or follow a destination directory link.
  python3 - "$stage" "$@" <<'PY'
import fcntl, os, stat, sys

flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
stage = os.open(sys.argv[1], flags)
tools = os.open("build/tools", flags)
fcntl.flock(tools, fcntl.LOCK_EX)
names = set(sys.argv[2:])
if (len(names) != len(sys.argv) - 2 or names != set(os.listdir(stage))
        or os.fstat(stage).st_dev != os.fstat(tools).st_dev):
    sys.exit("incomplete, duplicate or cross-device tool staging")
previous = set(os.listdir(tools))
for name in previous:
    if not stat.S_ISREG(os.stat(name, dir_fd=tools, follow_symlinks=False).st_mode):
        sys.exit("unexpected entry in build/tools")
for name in names:
    info = os.stat(name, dir_fd=stage, follow_symlinks=False)
    if not (stat.S_ISREG(info.st_mode) and info.st_mode & stat.S_IXUSR and info.st_size):
        sys.exit("expected a nonempty executable in tool staging")
for name in sorted(names):
    os.replace(name, name, src_dir_fd=stage, dst_dir_fd=tools)
for name in previous - names:
    os.unlink(name, dir_fd=tools)
PY
fi
