# Completed journal recovery drill

Proposed engineering exercise for P01 | SYNTHETIC_REFERENCE | DEV and SIM

## Decision

Simulate two independent processes publishing sealed exchange sessions into separate site directories on one host. An exclusive lock on a third, shared directory serializes every request. Its durable witness records the current site, fencing term, generation and bundle pin. A new witness starts at primary term 1. The site and term are mandatory on every write. A replacement generation must name the previous pin. Each generation is a complete session bundle, never an incremental continuation of an earlier book. Hold the lock across validation, file sync, publication and handoff. Require a successful sync of each file and its containing directory before acknowledging changes.

Each instrument belongs to a separate default-size M1 journal. Read the instrument and date from GENESIS, replay the completed journal through the C++ simulator under the common synthetic pack, reject snapshot warnings, and pin the full file set together with the journal and state hashes. Stage private copies on the destination site and compare their pin to the source pin before publishing a directory atomically. Recheck the entire destination bundle against the operator's separately retained latest receipt before promotion or event recovery. Never repair a corrupt replica in place.

Replication is explicit and asynchronous. Promotion is manual. Only the opposite site with the current pin and expected term may take over. Publishing the new witness advances the term and revokes the former writer in the same critical section. A failed or racing request cannot elect itself. Preserve former generations. A lost response requires inspection against an independently retained pin.

## Scope

This exercises process failure, stale requests, corruption and lost local copies on a trusted filesystem. The witness and directory permissions are trusted. Missing or rolled-back witness storage, uncooperative writers, network partitions, independent host failure and production fencing are outside this drill. No quorum, network deployment, automatic recovery, production RPO or RTO is implied. Each exchange journal keeps its original single-writer epoch. Only publication of completed bundles is fenced. Topology, replication policy and live DR depend on U-002 and U-004.

## Run locally

Build the binaries with `make build`, then run these commands from the repository root. Keep the receipt outside the two site directories. The CLI can publish up to 64 instruments and 128 MiB of completed journal files in one bundle. Every instrument must share a business date and use 65,536-byte segments and the synthetic market pack. Pass a separate `--journal ID=PATH` per instrument.

```bash
export ONEMARKET_ENV=SIM
run=$(mktemp -d build/drill.XXXXXX)
sim=build/release/cpp/exchange_sim/exchange-sim
ctl=tools/recovery/replica.py
fixtures=tests/fixtures/sim
"$sim" run "$fixtures/session.json" "$fixtures/syn-book.r1.json" "$run/source" --events > "$run/expected"
python3 "$ctl" publish "$run/sites" primary 1 --journal "123456=$run/source" > "$run/receipt"
pin=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["pin"])' < "$run/receipt")
python3 "$ctl" replicate "$run/sites" "$pin"
python3 "$ctl" verify "$run/sites" standby "$pin"
python3 "$ctl" promote "$run/sites" standby 1 "$pin"
python3 "$ctl" replay "$run/sites" standby "$pin" 123456 > "$run/recovered"
cmp "$run/expected" "$run/recovered"
python3 -m unittest discover -v -s tools/recovery
```

The new active writer is `standby` at term 2. To publish another complete session, supply that writer and term plus `--previous "$pin"` and the same set of instruments. The pin changes with each generation, including when the session files happen to be identical. Save the new receipt separately. A lagging site cannot take over until it has the exact current generation.

## Diagnosing interruption

- `status ROOT` reads the control record only. Compare it with independent evidence. Using an unverified status response as the trusted pin defeats rollback protection.
- If a crash leaves a private `.control-*` directory before the first witness is installed, bootstrap refuses the nonempty root. Keep that directory for inspection and use a fresh root for a new exercise. Never reset an existing exercise this way.
- After losing a replication reply, rerun `replicate ROOT PIN` while the active copy is intact. A completed matching copy is reusable. The CLI ignores private staging directories.
- After losing a promotion reply, check the current term and verify the candidate against the saved pin. A successful handoff advances the term exactly once. A stale term cannot write even after failback.
- If the only evidence for a new generation disappeared, witness storage is missing, or verification fails, preserve the affected directories for investigation. Never construct a replacement witness by guessing the current writer.
- [Tests](../../tools/recovery/test_replica.py) exercise disk-full errors, process death around atomic renames, a race between promotion and publication, a missing primary, corrupt or lagging standby data and byte-identical replay of both instruments after promotion.
