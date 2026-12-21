"""Repeat both full M4 receipt interruptions on a running Linux SIM host."""
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import bench_receipts as bench
from assess_scale import LABEL, digest, read, require
from run_continuous import OPENING, canonical

BASELINE = Path("docs/certification/load/receipts-512-restart.json")
# The observer can see more revisions before SIGKILL reaches the writer.
# Leave room before the first posting, then interrupt during paired postings.
MARKERS = (256, 768)


@lru_cache(maxsize=1)
def expected_replies(inputs):
    # Replaying 1,024 projections is costly. Share one result between the two
    # trials only when the opening, ordered deliveries and obligations agree.
    _, replies, _, _ = bench.expected(*json.loads(inputs), changing=True)
    return tuple(replies)


def verify(report, baseline, marker):
    trial = report["restart"]
    n = trial["visible_revisions"]
    counts = ("requested_after", "visible_revisions", "resumed_revisions", "original_reply_bytes")
    require(all(type(trial[k]) is int for k in counts) and
            marker in MARKERS and trial["requested_after"] == marker and
            trial["signal"] == "SIGKILL" and trial["original_reply_bytes"] == 0 and
            marker <= n < 1024 and trial["resumed_revisions"] == 1024 - n,
            "incomplete interruption evidence")
    require(report["label"] == LABEL and report["environment"] == "SIM" and
            report["trades"] == 512 and report["revisions"] == report["distinct_state_hashes"] == 1024,
            "unexpected receipt workload")
    grouped = report["summary"]["grouped"]
    require(report["grouped_only"] is True and type(grouped["invocations"]) is int and
            grouped["invocations"] == 1 and grouped["offered"] == grouped["completed"] == 1024,
            "incomplete grouped receipt delivery")
    require(all(report[k] == baseline[k] for k in ("portfolio_head", "receipt_head", "settlement_hash"))
            and trial["recovered_head"] == baseline["receipt_head"]
            and trial["final_reply_sha256"] == baseline["restart"]["final_reply_sha256"],
            "recovered state differs from retained M4 evidence")

    # Rebuild the prefix from scheduled legs and bind the postings and
    # balances to the historical reply.
    batches, obligations = bench.schedule(baseline["portfolio_head"], 512, revisions=1024)
    opening = read(OPENING)
    replies = expected_replies(canonical([opening, batches, obligations]))
    require(replies[-1] == (baseline["receipt_head"], baseline["restart"]["final_reply_sha256"]),
            "scheduled history differs from retained M4 evidence")
    require(replies[n-1] == (trial["prefix_head"], trial["historical_reply_sha256"]),
            "prefix differs from the scheduled receipt history")
    last = batches[n-1]
    scenario = {k: last[k] for k in ("label", "head", "as_of", "settlement_rule_set_id")}
    rows = {(r["trade_id"], r["leg"]): r for b in batches[:n] for r in b["receipts"]}
    scenario["receipts"] = [rows[k] for k in sorted(rows)]
    projection = bench.project(opening, obligations, scenario)
    reply = dict(sequence=n, head=trial["prefix_head"], projection=projection)
    require(digest(canonical(reply) + b"\n") == trial["historical_reply_sha256"],
            "historical postings or balances diverged")
    settled = projection["state"]["ledger"]["settled"]
    require(settled == 0 if marker == MARKERS[0] else 255 <= settled < 512,
            "writer missed the intended posting phase")
    return settled


def run_trials(root, filesystem):
    baseline = read(BASELINE)
    for marker in MARKERS:
        folder = root / str(marker)
        folder.mkdir(mode=0o700)
        report = bench.run(folder, pairs=1, trades=512, revisions=1024, grouped_only=True,
                           interrupt_after=marker)
        count = verify(report, baseline, marker)
        report.update(filesystem=filesystem, settled_at_interruption=count)
        # Only the synthetic report goes to the collector's stage log.
        # Receipt archives and command inputs stay in the private folder.
        encoded = json.dumps(report, sort_keys=True)
        with (folder / "report.json").open("x") as out:
            print(encoded, file=out)
        print(encoded)
        print("Verified", folder, report["restart"]["visible_revisions"], "revisions,",
              count, "trades settled before restart, recovered", report["receipt_head"], flush=True)


def main():
    require(os.environ.get("ONEMARKET_ENV") == "SIM", "SIM required")
    require(sys.platform == "linux", "Linux required for the M4 filesystem drill")
    base = Path("build/receipts")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    # Keep 1,024 delivery arguments within the benchmark's command limit.
    root = Path(os.path.relpath(tempfile.mkdtemp(prefix="linux.", dir=base)))
    filesystem = subprocess.check_output(["stat", "-f", "-c", "%T", root], text=True).strip()
    print(LABEL, "Linux process recovery on", filesystem, "in", root, flush=True)
    run_trials(root, filesystem)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        sys.exit(f"M4 Linux recovery failed: {exc}")
