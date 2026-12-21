# Local exchange simulator

Run `make run-sim` from the repository root. It builds the C++ executable, runs the 16-command fixture in a fresh directory under `build/sim/`, reconstructs the session from disk and checks both reports. No Docker service, network connection or credentials are needed.

The fixture is **SYNTHETIC_REFERENCE**. It exercises one instrument and one business date. The executable builds a bounded plan in memory, persists it in order, and prints results only after durable publication. It provides no interactive or licensed order-entry endpoint.

## Reproduce and inspect

```bash
export ONEMARKET_ENV=SIM
bin=build/release/cpp/exchange_sim/exchange-sim
fixtures=tests/fixtures/sim
pack="$fixtures/syn-book.r1.json"
session="$fixtures/session.json"
mkdir -p build/sim
work=$(mktemp -d build/sim/manual.XXXXXX)
"$bin" run "$session" "$pack" "$work/journal" --events > "$work/report.json"
"$bin" replay - "$pack" "$work/journal"
python3 -m json.tool "$work/report.json"
```

The dash requests replay from GENESIS and INPUT records. Supply the original session file in its place to also pin the expected input script. Both forms validate the regenerated records, events, chain, durable mark and snapshots. For trust across machines, retain an independently authenticated journal hash. The local golden file only checks consistency with this checkout.

## Create a synthetic session

Copy `session.json` outside the golden directory. Keep the pack identifier, date and clock in sync. The pack ID is SHA-256 of its OM-CJSON/1 bytes. The gateway accepts only the dated synthetic market profile. It does not activate rules. Integer clock steps are 1 ns to 1 s, within the same UTC date. Scripts are capped at 1 MiB and 4,096 commands. The pack and each envelope are capped at 64 KiB.

| Field | Meaning |
|---|---|
| command_id | Positive integer. An identical retry yields DUPLICATE. Conflicting reuse yields ID_CONFLICT. |
| order_id | Positive integer, unique for accepted new orders. Refer to the original ID to cancel or replace. |
| action | BUY, SELL, CANCEL or REPLACE |
| price_ticks | Integer limit. Cross at the resting price. Use zero for CANCEL. |
| qty_units | Integer units. For REPLACE this is the new remaining quantity. Use zero for CANCEL. |

The best price wins, then the earliest arrival at that price. A valid replacement loses its prior queue position. An invalid replacement leaves the original order intact. Outcomes describe the command. Executions specify the two matched order IDs. Reported submitted units include replacement quantities. For reconciliation, count an execution once for the buyer and once for the seller.

## Recover an interruption

Keep the original script and pack. Pass the same segment capacity (default 65536 bytes, optional positional argument after the directory) on all invocations.

```bash
"$bin" resume "$session" "$pack" "$work/journal"
"$bin" replay - "$pack" "$work/journal"
```

Resume can finish a valid prefix, including a partially recorded event group, only for the original pinned script. A missing or invalid durable mark, damaged segment, unknown epoch, malformed nonzero tail or snapshot ahead of the journal stops recovery. Preserve the directory for investigation. Never truncate it to force a pass. A corrupt snapshot within the journal range triggers a warning and verified full replay. Snapshots are checked against regenerated prefix state before suffix replay, so they provide no startup speed claim.

Use `ctest --preset release -R exchange_recovery` after a full build for the process-kill and corruption campaign. Only the uninstalled test binary accepts failure injection.

## Grouped persistence and multiple instruments

The writer defaults to one command group per sync. For a precomputed script append `--commit-groups=16 --journal-stats` to the run or resume command. The accepted range is 1 to 64. Stats go to stderr and never enter the journal. Replay takes neither option. The offline broker uses 64 because the full script is ready before dispatch. See [commit boundaries](../architecture/journal-groups.md) and [load and recovery](load-and-recovery.md) for the controlled comparison and the four-instrument run.
