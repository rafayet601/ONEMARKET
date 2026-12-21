#!/usr/bin/env bash
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"
export ONEMARKET_ENV="${ONEMARKET_ENV-SIM}"
umask 077
mkdir -p build/access
run="$(mktemp -d build/access/session.XXXXXX)"
access=tests/fixtures/access
files=tests/fixtures/disclosure
for name in application verified journey rejected; do
  vault="$run/vault"
  if [ "$name" = rejected ]; then vault="$run/denied"; fi
  build/tools/accessctl "$access/$name.json" "$vault" > "$run/$name.json"
  as_of="$(python3 -c 'import json,sys; print(json.load(sys.stdin)["as_of"])' < "$access/$name.json")"
  build/tools/accessctl status "$vault" "$as_of" > "$run/$name-recovered.json"
  cmp "$run/$name.json" "$run/$name-recovered.json"
done
build/tools/accessctl "$access/journey.json" "$run/vault" > "$run/replayed.json"
cmp "$run/journey.json" "$run/replayed.json"

for name in original amendment original; do
  build/tools/disclosurectl validate "$files/$name.json" > "$run/$name.sha256"
  build/tools/disclosurectl publish "$files/$name.json" "$run/series" > "$run/published.sha256"
  cmp "$run/$name.sha256" "$run/published.sha256"
done
for lang in en bn; do
  for version in 1 2 latest; do
    build/tools/disclosurectl read "$run/series" "$version" "$lang" > "$run/$version-$lang.json"
  done
  cmp "$run/2-$lang.json" "$run/latest-$lang.json"
done

python3 - "$run" "$access" "$files" <<'PY'
import hashlib, json, sys
from pathlib import Path

run, access, files = map(Path, sys.argv[1:])
def canonical(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode()

for group in (access, files):
    expected = json.loads((group / "expected.json").read_bytes())
    for name, digest in expected["hashes"].items():
        raw = (run / f"{name}.json").read_bytes()
        obj = json.loads(raw)
        data = canonical(obj)
        if raw != data + b"\n" or hashlib.sha256(data).hexdigest() != digest or obj["label"] != "SYNTHETIC_REFERENCE":
            sys.exit(f"unexpected {name} state")
        if group == access:
            print(name, obj["status"], "next", obj["next_stage"] or "none")
            for q in obj["requests"]:
                if q["stage"] in ("FX", "REPATRIATION"):
                    print(q["stage"], q["owner"], q["status"], q["requested_at"], q["updated_at"])

previous = ""
for n, name in enumerate(("original", "amendment"), 1):
    source = canonical(json.loads((files / f"{name}.json").read_bytes()))
    archived = (run / "series" / f"{n:08d}.json").read_bytes()
    if source != archived:
        sys.exit("source changed")
    current = hashlib.sha256(archived).hexdigest()
    for lang in ("en", "bn"):
        publication = json.loads((run / f"{n}-{lang}.json").read_bytes())
        if (publication["source_hash"] != current or publication["previous_hash"] != previous or
                publication["text"] != json.loads(source)["filing"][lang]):
            sys.exit("broken publication lineage or translation mismatch")
    print(name, "en + bn", current)
    previous = current
print("Verified private replay and bilingual publication in", run)
PY
