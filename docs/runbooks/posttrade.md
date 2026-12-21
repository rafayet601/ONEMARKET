# Settlement and surveillance

SYNTHETIC_REFERENCE · Offline · [ADR-0009](../../adr/ADR-0009-synthetic-posttrade.md) · [Measured results](../certification/M4-evidence.md)

Use the repository root and the local release build. The broker reports support DEV/SIM. The recoverable portfolio exercise requires `ONEMARKET_ENV=SIM`. Both use synthetic rules, balances and responses. Leave Compose, external connections and release gates untouched.

## Run the three reference cases

Run `make run-posttrade` from the repository root. This builds the local binaries, executes two broker batches, captures the M3 archives, and verifies three end-of-day reports under a fresh `build/posttrade/session.*` directory. No services, network or external approvals are needed for these synthetic fixtures.

| Report | Expected result |
|---|---|
| clean.json | One trade settles for 60000 minor units and 60 shares. No alert. |
| failure.json | Same execution with a failed securities leg. Neither leg moves. One open LEG_FAILED exception. |
| review.json | Two settled trades and four signals for human review. |

For an independent replay of the clean scenario, run `make run-oms`, set `session` to its printed directory and use the following commands.

```bash
export ONEMARKET_ENV=SIM
build/tools/posttrade "$session" tests/fixtures/posttrade/clean.json "$session/clean.json"
python3 -m json.tool "$session/clean.json"
```

Running the same command verifies the saved bytes. Use a new path for a different as-of date or response scenario. Output is published with a synced temporary file and an exclusive link. The runner refuses to repair an incomplete OMS directory or overwrite a changed report.

## Interpret the ledger

The trusted input is a completed, verified broker session. The [scenario](../../tests/fixtures/posttrade/clean.json) pins the exact intent and journal, the canonical rule identifiers, a participant for each account, the as-of date and separate synthetic cash and securities responses. A scenario is test input only. A hash cannot authenticate a human or a financial institution.

One obligation pairs a buyer cash debit with a seller securities delivery. The buyer receives the shares and the seller receives the cash. Both mock responses must be READY on the scheduled date with exact amounts. A repeated identical response is harmless. Conflicting, misdated, unknown or mismatched responses stop publication. The gross pack includes a finite synthetic calendar and explicit T+2 and T+3 instruments. It skips December 14 in the reference calendar. This says nothing about any real calendar.

A PENDING obligation is before its due date. A missing or failed leg on or after that date creates an exception. A corporate action between trade date and due date, including the due date, requires review. None of these dispositions move settled balances. The ledger compares trade-date positions against the broker and independently reconciles the difference from settled positions against outstanding obligations. A reconciled ledger can contain an open, fully explained exception.

## Recover a closed portfolio in SIM

Run the [receipt exercise](../../tools/scripts/check_receipts.py) with the local workers. It creates a fresh private `build/receipts/new.*` directory. Save the printed path and both hashes outside the inbox. The exercise submits a two-wave portfolio, checks the close, reconstructs every gross settlement revision and compares the final result with [the one-shot fixture](../../tests/fixtures/posttrade/continuous.json).

```bash
export ONEMARKET_ENV=SIM
make run-receipts
```

The `first` directory contains the portfolio, six delivery files and an inbox. `restart` repeats the same history with a lost reply. `alternate` changes arrival order and reaches the same final settlement. The settlement hash describes the economic state and its inputs. The receipt head commits to the entire ordered history, including repeats.

Set `run` to the directory printed by the command above. These pins apply **only** to this exact six-delivery fixture. From Bash, verify the existing inbox, rebuild the same chain in a fresh directory with a single grouped call and compare it with a fresh read and one-shot settlement.

```bash
set -eu
export ONEMARKET_ENV=SIM
d="${run:?Set run to the printed build/receipts/new.* directory}/first"
opening=tests/fixtures/sim/portfolio.json
portfolio_head=999989d623c080e799d3062f7c6585ddfae7dfc4942c9081f238ce77b1675c2d
tip=57b4d3c91d191c93a908f05000072bb48eaba5248d2246e88fd2a4f4634a7f36
trial=$(mktemp -d "$run/manual.XXXXXXXX")
ctl=(build/tools/receiptctl "$opening" "$d/portfolio" "$portfolio_head")
"${ctl[@]}" "$d/inbox" "$tip" > "$trial/original.json"
"${ctl[@]}" "$trial/inbox" GENESIS "$d"/delivery-{1..6}.json > "$trial/ack.json"
"${ctl[@]}" "$trial/inbox" "$tip" > "$trial/replayed.json"
cmp "$trial/original.json" "$trial/ack.json"
cmp "$trial/ack.json" "$trial/replayed.json"
build/tools/settleportfolio "$opening" "$d/portfolio" "$portfolio_head" \
  tests/fixtures/posttrade/continuous.json > "$trial/settlement.json"
python3 -B - "$trial" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
ack = json.loads((root / "replayed.json").read_bytes())
projection = json.dumps(ack["projection"], sort_keys=True, separators=(",", ":")).encode()
if ack["sequence"] != 6 or projection + b"\n" != (root / "settlement.json").read_bytes():
    raise SystemExit("receipt and one-shot settlement differ")
print(ack["head"], ack["projection"]["state_hash"])
PY
```

Expect settlement hash `dd5e0fb001ca6f2abaecd14b8d5df2ea7d7fd44d143cce542153b3cb50c06998`. On December 15 the first cash confirmation alone leaves one due exception. Its repeat changes only the receipt head. On December 16 the other trade's securities leg brings the count to two. Late securities for the first trade and cash for the second reduce the count to one and then zero. Account A ends with 20,000 BDT minor units and 20 and 60 shares of instruments 123456 and 123457 respectively.

### Submit, retry or investigate a delivery

`receiptctl OPENING PORTFOLIO PORTFOLIO_HEAD INBOX EXPECTED [DELIVERY ...]` checks the closed source and dated pack on every call. Keep the portfolio and inbox in separate, non-overlapping private directories under trusted, stable local parents. Use mode 0700 for directories and 0600 for records. Avoid symlinks. The writer serializes calls and syncs each numbered revision.

- **Open.** Use `GENESIS` for the first parent. Copy the field structure of `first/delivery-1.json`. Supply the exact label, portfolio head, settlement rule ID, a unique `delivery_id`, trade date as `as_of` and empty `receipts`. IDs begin with an ASCII letter or digit and permit up to 63 more ASCII letters, digits, underscores or hyphens.
- **Append.** Use the separately retained current receipt head as `EXPECTED`. Dates may stay level or advance. Each CASH or SECURITIES leg names the trade, original due date, exact cash and quantity fields and READY or FAILED outcome. A late delivery keeps its original due date. Each trade and leg can have only one outcome. An identical repeat under a new delivery ID creates a new revision. A changed outcome, including an attempted replacement of FAILED, is refused.
- **Bound the request.** The inbox holds up to 1,024 revisions. Pass at most 1,024 regular delivery files, 512 legs per file, 4 MiB per file and 64 MiB of new inputs per invocation. A group returns one JSON acknowledgement for its last requested revision. Save `head`, `sequence` and `projection.state_hash` alongside the original parent and ordered delivery files. The receipt head is SHA-256 over the raw canonical numbered record, starting with `00000001.json`.
- **Read current state.** Omit all delivery arguments and supply the independently retained latest inbox head. A stale pin, changed source, missing revision or altered projection requires investigation. Preserve the inputs and numbered records. Never derive a new trusted tip from a suspect archive or promote temporary files. Follow the discrepancy procedure below.

### Recover a missing acknowledgement

1. **Pause new deliveries.** A timeout, lost reply or error during link, sync, close or output leaves the outcome uncertain. Any prefix, including the whole group, may already be on disk. `receiptctl` waits for archive close before writing its reply. Require both a successful exit and a complete, verified acknowledgement before advancing your saved head.
2. **Preserve the evidence.** Save the original parent, ordered delivery files, portfolio pin, prior acknowledgements, exit status, stdout and stderr outside both archives. Preserve the inbox, including any `.pending-*` files. A pending name can share the same underlying file as a numbered record. Never edit, promote or remove it during recovery.
3. **Retry in a fresh process** after resolving the storage or path error and confirming the private directories are intact. Submit the identical ordered files with their **original** parent to the same inbox. The controller syncs the directory before reading existing records, verifies the whole chain, matches the prefix and appends only missing revisions. For an invalid delivery, retain the rejected input and correct only a demonstrably uncommitted suffix. Stop on a conflict or unexplained discrepancy.
4. **Verify the latest head.** An exact historical retry returns the acknowledgement for its last requested revision. Keep any separately verified newer head. Read the current state using that latest pin and compare the projection. At 1,024 records, reads and exact retries still work. A new revision would exceed capacity. Preserve the full chain and stop appending.

The separate NEXA desk drill displays five saved revisions. Inspect the opening, two cash responses, duplicate cash, purchase securities and sale securities. Revisiting a stage leaves the practice account and the inbox unchanged.

## Repeat the local measurements

After building the fixtures, run the focused tests, receipt comparison and paired surveillance benchmarks from the repository root. Check that both `BenchmarkReviewVerified` cases ran. They require the local release exchange binary. The Go timer excludes fixture construction and exchange replay.

```bash
export ONEMARKET_ENV=SIM GOCACHE="$PWD/build/gocache"
go test -count=1 ./go/common/canonjson ./go/settlement_mock ./go/surveillance
make bench-receipts
GOMAXPROCS=1 go test -count=5 -run '^$' -bench '^BenchmarkReview(Verified)?$' \
  -benchmem -benchtime=250ms ./go/surveillance
```

`make bench-receipts` uses three pairs, 128 trades and bursts of 15 legs. This schedule includes a delivery that only repeats an earlier burst. To reproduce the earlier five-pair comparison, set `reference` to a trusted, preserved executable whose SHA-256 matches `binary_hashes.reference` in the [recorded report](../certification/load/receipts.json). Omit `--reference` and its value to measure the current executable alone.

```bash
ONEMARKET_ENV=SIM python3 -B tools/scripts/bench_receipts.py \
  --pairs 5 --trades 128 --burst 15 --reference "${reference:?Set reference to the verified executable}"
```

### Compare changing projections at 64 and 1,024 revisions

For this comparison, use the controller from commit `23d900e`. It was the **current** binary (`binary_hashes.receiptctl`) in the earlier report. Build it from a trusted local Git history in a fresh private directory. Use Bash from the repository root with the current tools already built and Go dependencies cached. The hidden directory keeps the archived sources out of `go list ./...`.

```bash
set -euo pipefail
umask 077
export ONEMARKET_ENV=SIM GOCACHE="$PWD/build/gocache"
previous=$(mktemp -d "$PWD/build/.receipt-reference.XXXXXXXX")
baseline=23d900e995fc33c2b6df7a78a04af86fcc2688d2
git archive --format=tar "$baseline" | tar -xf - -C "$previous"
reference="$previous/receiptctl"
(
  cd "$previous"
  export GOWORK=off GOPROXY=off GOTOOLCHAIN=local
  go version
  go build -trimpath -buildvcs=false -o "$reference" ./tools/receiptctl
)
shasum -a 256 "$reference" build/tools/receiptctl
```

Save the commit, Go version and both hashes. Different toolchains can produce different binaries. Check the hashes against `binary_hashes.reference` and `binary_hashes.receiptctl` in each paired comparison report. Investigate unexpected differences before comparing timings.

In the same shell, run both individual and grouped delivery at 64 revisions. At the ceiling, measure only grouped delivery for both controllers. Each interruption run times one current-controller trial, then kills a separate writer outside the timing window.

```bash
python3 -B tools/scripts/bench_receipts.py \
  --pairs 1 --trades 512 --revisions 64 --reference "$reference"
python3 -B tools/scripts/bench_receipts.py \
  --pairs 3 --trades 512 --revisions 1024 --grouped-only --reference "$reference"
for revision in 512 768; do
  python3 -B tools/scripts/bench_receipts.py \
    --pairs 1 --trades 512 --revisions 1024 --grouped-only --interrupt-after "$revision"
done
```

Choose either `--burst` or `--revisions`. For 4 to 512 trades in multiples of four, `--revisions` accepts 4 through `min(1024, 1 + 2 * trades)`. Count the empty opening once. Every later delivery adds fresh confirmations, and the third revision also repeats one prior leg. In this mode `burst` reports the largest observed delivery.

Both schedules distribute 1,024 distinct cash and securities legs across two delivery dates. At the ceiling expect 1,023 changing deliveries and 1,024 distinct state hashes. The 64- and 1,024-revision histories have different receipt heads. All four runs should agree on the portfolio head and final settlement hash `ea1a7c45d1a5a1c97a6b7c9a0d1a0243d1ffc8e3fd2ac0fbf0e1f93bb9c23267`.

### Check the interruption and retain the reports

`--interrupt-after` starts the current controller in a fresh `interrupted` inbox and kills that child once the requested numbered file appears. Revision 512 precedes the first posting. Revision 768 includes 255 settled trades. More records can become visible before the signal arrives. Check `restart.visible_revisions` is at least `requested_after` and below 1,024, `original_reply_bytes` is zero, `resumed_revisions` accounts for the rest and `recovered_head` matches `receipt_head`. The [drill](../../tools/scripts/check_receipt_restart.py) checks the observed prefix against independently computed bytes, retries from `GENESIS`, then verifies current, full retry and historical replies. It checks that pending files stay unchanged. This is an untimed process interruption on a local filesystem.

Retain each fresh `build/receipts/bench.*` directory with the inputs, archives and `report.json`. Preserve partial runs and errors separately. Require a successful exit and a verified report before using a sample. Compare hashes for identical workloads before comparing wall times. Individual calls return every intermediate projection. Grouped submissions share source verification, sync every revision and return only the final projection. Full replay and last-delivery retry validate the receipt chain. One-shot settlement reads only the closed portfolio and complete scenario. These fixed local backlogs establish no live service rate or recovery objective.

### Verify process recovery on Linux

On an isolated Linux host with local storage, run
`ONEMARKET_ENV=SIM make test-linux-recovery`. Two new writers receive 512
trades over 1,024 revisions. The [drill](../../tools/scripts/check_linux_recovery.py)
requests interruption at 256 and 768. The actual prefix must precede the
first posting in trial one and contain 255 to 511 settled trades in trial two.
It checks each recovered prefix against the scheduled legs and the final
results against [retained evidence](../certification/load/receipts-512-restart.json).

Retain both reports under `build/receipts/linux.*/{256,768}/report.json`.
The [pilot collector](pilot-evidence.md) keeps the JSON in its local
recovery log. The CI summary shows the verdict and overall report digest.
Keep the underlying archives private.
Record the storage type separately when evaluating durability. A writer
kill leaves the operating system running, so power-loss and cross-host
failover still need separate drills.

## Investigate

- Posttrade owns exceptions. Review the matching obligation, cash and stock legs, source journal and dated case file. Preserve the original scenario and result. Deliver a missing confirmation under a fresh ID. A change to an already recorded outcome requires a separate synthetic scenario and separate output. No real partner callback or retry occurs.
- Surveillance owns review cases. Use the journal hash, event IDs and source sequences to look up the private exchange outcomes in `exchange-sim replay - tests/fixtures/sim/syn-book.r1.json "$session/journal" --events` using the binary under `build/release/cpp/exchange_sim/`. A signal requires human investigation. The batch cancels resting quantities at session end, so cancellation patterns can have benign causes.
- On an unexpected reconciliation discrepancy, halt affected processing, retain the session and hashes, write a STOP-LINE incident and notify the owner. Never edit the evidence to force agreement. Roll back by discarding only the proposed calculation and replaying the preserved inputs with the previously verified binary and rule files into a new location.
- Keep all files local and synthetic. STP is account-scoped. The labeled wash example maps distinct accounts A and B to one synthetic participant. The analytics path cannot change reservations, cancel orders or impose sanctions.
