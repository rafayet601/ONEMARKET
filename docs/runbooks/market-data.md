# Synthetic feed and replay

For the separate five-symbol chart and interruption drill, see [Markets replay](markets.md). It uses a synthetic session and shows depth only at the final snapshot. [DSE access](markets.md#dse-access) remains unconfirmed.

SYNTHETIC_REFERENCE · Offline DEV/SIM · [ADR-0008](../../adr/ADR-0008-synthetic-market-data.md)

## Reproduce the reference book

Run `make run-feed` from the repository root. The command builds the binaries, runs a fresh exchange session, verifies its journal, captures canonical tick history, compares it with the golden feed and verifies that full and checkpoint replay agree. It prints the final book and a directory under `build/md/`. Neither Docker nor a database is required.

To capture your own archive, use the journal directory from `make run-sim` or `make run-oms`. The following example creates a new one.

```bash
export ONEMARKET_ENV=SIM
mkdir -p build/md
run=$(mktemp -d build/md/manual.XXXXXX)
build/release/cpp/exchange_sim/exchange-sim run tests/fixtures/sim/session.json \
  tests/fixtures/sim/syn-book.r1.json "$run/journal"
ctl=tools/replayctl/replayctl.py
pin=$(python3 "$ctl" capture "$run/journal" "$run/history")
echo "$pin"
python3 "$ctl" replay "$run/history" "$pin" sim-analyst --at 3
python3 "$ctl" replay "$run/history" "$pin" sim-analyst --recover
```

Keep the printed SHA-256 independently. The example driver also stores a convenience copy next to the archive. A digest stored beside the data cannot protect against coordinated replacement. The local [grant](../../tests/fixtures/md/entitlements.json) permits internal historical replay of the dated fixture by one synthetic identity. This is a trusted local CLI with no user authentication. The identity is a scenario input. Keep the files private. No external feed or redistribution is authorized.

## Inspect and recover

- `ticks.ndjson` holds one canonical envelope per line. Each ADD increases resting depth. REMOVE decreases it. TRADE removes executed units from the resting side at its best price. CLOSE ends the session. Sequence 3 shows two ask levels, including 110 units at 1000. The final state has 10 bid units at 995 and 50 ask units at 1010.
- `--at N` is inclusive and may stop within a multi-tick command. The output always has `live_valid=false`. A replay cannot authorize automated execution.
- `snapshot.json` captures the midpoint. With `--recover`, the reader checks the manifest and history digests, verifies the snapshot and applies the suffix. It checks the final state against the pinned hash. A CLOSE-only session replays from the beginning.
- The C++ reader holds up to 32 future ticks. It ignores byte-identical repeats and rejects conflicting duplicates. A gap stays invalid even if late packets fill it. Missing CLOSE fails at end of input. Throw away the failed reader and replay a complete trusted archive. Never reset the sequence or mark the old reader valid.
- If a snapshot is damaged, use full replay. If the file history is damaged, use the independent warehouse if present or recapture the verified journal into a fresh directory and compare the original manifest pin. Preserve unexpected divergences for review. Never overwrite the archive.

## Exercise a slow subscriber

Use the history and original pin from the example above. The capacity must be 1–512 updates and smaller than the history.

```bash
python3 -B tools/replayctl/subscribers.py "$run/history" "$pin" sim-analyst --capacity 4
python3 -B tools/replayctl/bench_feed.py
```

The file reader verifies the independent pin, grant and complete history before releasing bytes to the native process. It copies selected records to a private temporary file and checks the checkpoint copy. Reserve temporary disk space for the requested range. Reading a short prefix still requires one full validation pass. Capture and the ClickHouse path have separate memory costs.

The first command drives two local C++ readers over pipes. In `observe` mode a reader reports the next sequence, buffer count, gap status and `live_valid=false` after each accepted input. Only a complete, contiguous, closed history can produce a terminal book. A deliberately paused subscriber refuses every delivery after the queue fills. The diagnostic then probes it with a later packet and the missing packet. Expect `failed_at_eof=true` for the stale reader, even after a late arrival. The fresh reader's `recovered_hash` must equal `primary_hash`. A lost CLOSE has no subsequent packet to signal the gap.

The second command generates two finite sessions and prints the folder containing `report.json`. See [M3 measurements](../certification/M3-evidence.md#slow-subscriber-and-file-replay) for scope. Timing includes local pipes and process scheduling. This exercise has no network publisher.

## Embedded ClickHouse

For macOS arm64 and Linux x86-64 the optional wheel is pinned in [requirements.txt](../../tools/replayctl/requirements.txt). The raw SQL path uses no dataframe conversion. Install once in a clean build directory.

```bash
python3 -m pip install --require-hashes --no-deps --only-binary=:all: \
  --target build/md-python -r tools/replayctl/requirements.txt
make test-history
```

For manual use set `export PYTHONPATH="$PWD/build/md-python"` and add `--clickhouse` to capture and replay. Each new archive has its own embedded MergeTree table under `warehouse/`. Reads sort by source sequence, verify the history hash and refuse duplicates. No fallback to file history occurs with this flag. Do not open an untrusted database directory. The Compose stack remains blocked by [STOP-LINE 1](../incidents/STOPLINE-1.md).
