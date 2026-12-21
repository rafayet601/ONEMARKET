#!/usr/bin/env bash
# Checks the local toolchain. Installs nothing.
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

missing=0
ok() { printf '  ok       %-9s %s\n' "$1" "$2"; }
bad() { printf '  MISSING  %-9s %s\n' "$1" "$2"; missing=1; }
warn() { printf '  warn     %-9s %s\n' "$1" "$2"; }

echo "bootstrap: checking tools (nothing is installed)"

if version="$(python3 -c 'import platform; print(platform.python_version())' 2>/dev/null)" && version_ge "$version" "$MIN_PYTHON"; then
  ok python3 "$version"
  if yaml="$(python3 -c 'import yaml; print(yaml.__version__)' 2>/dev/null)"; then
    ok pyyaml "$yaml"
  else
    bad pyyaml "python3 -m pip install --user --require-hashes -r tools/scripts/requirements.txt"
  fi
else
  bad python3 "need >= $MIN_PYTHON, found ${version:-none}"
fi

version="$(cmake --version 2>/dev/null | sed -n '1s/cmake version //p' || true)"
if [ -n "$version" ] && version_ge "$version" "$MIN_CMAKE"; then ok cmake "$version"; else bad cmake "need >= $MIN_CMAKE, found ${version:-none}"; fi

if version="$(ninja --version 2>/dev/null)"; then ok ninja "$version"; else bad ninja "not found"; fi

cxx="$(resolve_cxx)"
probe="$(mktemp -d)"
trap 'rm -rf "$probe"' EXIT
printf '#include <expected>\nint main() { std::expected<int, int> e{0}; return *e; }\n' > "$probe/probe.cpp"
if [ -n "$cxx" ] && "$cxx" -std=c++23 -fsyntax-only "$probe/probe.cpp" 2>/dev/null; then
  ok c++ "$cxx ($("$cxx" --version | sed -n 1p))"
else
  bad c++ "'${cxx:-none}' cannot compile C++23 <expected>; set CXX or ONEMARKET_LLVM_ROOT"
fi

if (resolve_go) 2>/dev/null; then resolve_go; ok go "$GO ($(go_version "$GO"))"; else bad go "need >= $MIN_GO; set GO=/path/to/go"; fi

if ! python3 -B "$SCRIPTS/docker_check.py" --tools-only; then
  warn docker "offline builds can continue. Docker setup is incomplete."
fi

[ "$missing" -eq 0 ] || die "toolchain incomplete"
check_env
echo "bootstrap: ok"
