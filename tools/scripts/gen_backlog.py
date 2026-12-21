#!/usr/bin/env python3
"""Generate manifests/backlog.yaml and manifests/status.json from manifests/program.yaml.
Re-run after a human changes program.yaml or unknowns.yaml. Preserves existing status entries."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

import yaml

from inventory import check_register, check_ledger, read_yaml, unique

ROOT = Path(__file__).resolve().parents[2]

# epic -> (milestone, scope note, blocking unknowns, extra acceptance)
PLAN = {
 "P00-E01": ("M0", "Repo-local inventory + open U-001..U-010 register. DSE estate inventory is human work.", [], ["manifests/unknowns.yaml lists every gate with owner"]),
 "P00-E02": ("M0", "Event envelope, identifiers, fixed-point types, schema versioning.", [], ["envelope schema validates golden sample", "no float type in money/price/qty schemas (lint)"]),
 "P00-E03": ("M0", "Pinned deps, SBOM, provenance in CI.", [], ["CI emits SBOM + provenance (REQ-SC-001)", "no 'latest' tags"]),
 "P00-E04": ("M0", "ADR template, immutability guard, change control.", [], ["ADR-0001..0005 written"]),
 "P00-E05": ("M6", "Environment tiers + admission policy for SIM only.", [], ["deployment admission rejects non-SIM (REQ-AUTH-001)"]),
 "P01-E01": ("M1", "", [], ["price-time priority matches reference model", "executed+resting+canceled qty conserved"]),
 "P01-E02": ("M1", "Simulator protocol only.", [], ["gateway rejects malformed/duplicate commands deterministically"]),
 "P01-E03": ("M1", "", [], ["same seed -> identical journal SHA-256 (REQ-DET-001)", "kill before/after durable accept -> identical replayed state"]),
 "P01-E04": ("M1", "Interface + stub only until U-001 clears.", ["U-001"], ["adapter interface compiles against sim; real adapter absent"]),
 "P01-E05": ("M6", "Synthetic acceptance harness only.", ["U-002"], ["harness runs full fixture suite against sim"]),
 "P02-E01": ("M2", "", [], ["idempotent client commands (REQ-IDEM-001)", "UNKNOWN_PENDING_RECONCILIATION on post-route disconnect"]),
 "P02-E02": ("M2", "", [], ["cash/qty reservation conservation across fill/cancel/expiry (RI-07)"]),
 "P02-E03": ("M2", "Route to simulator; drop copy from simulator.", [], ["duplicate execution booked once"]),
 "P02-E04": ("M4", "", [], ["end-of-session reconciliation clean on all fixtures"]),
 "P02-E05": ("M6", "Minimal admin/terminal for demo.", [], []),
 "P02-E06": ("DEFERRED", "", ["U-003"], []),
 "P04-E01": ("M3", "Synthetic sequenced feed from simulator only.", [], []),
 "P04-E02": ("M3", "", [], ["no sequence regression (REQ-ORD-001)", "bounded reorder buffer"]),
 "P04-E03": ("M3", "", [], ["100% injected-gap detection (REQ-MD-001)", "reconstructed state == golden hash", "invalid book never silently valid"]),
 "P04-E04": ("M3", "ClickHouse local.", [], ["history replay reproduces book hash"]),
 "P04-E05": ("M3", "Synthetic entitlements; no redistribution.", ["U-009"], []),
 "P05-E01": ("DEFERRED", "", ["U-004"], []),
 "P05-E02": ("DEFERRED", "", ["U-004"], []),
 "P05-E03": ("M6", "Local hardening baseline + service identities only.", [], []),
 "P05-E04": ("DEFERRED", "", ["U-002", "U-004"], []),
 "P05-E05": ("M0", "Local OTel/Prometheus/Grafana only.", ["U-010"], ["every service exports metrics + structured logs"]),
 "P06-E01": ("M4", "", [], ["every execution -> exactly one obligation or exemption (REQ-SET-001)"]),
 "P06-E02": ("M4", "T+2/T+3 active; T+1 and netting packs inactive.", [], ["recompute from same events+rule pack -> identical hash", "inactive packs cannot activate without approval artifact"]),
 "P06-E03": ("M4", "Stub only.", ["U-005"], []),
 "P06-E04": ("M4", "Stub only.", ["U-006"], []),
 "P06-E05": ("M4", "", [], ["settlement-failure fixture produces exception case"]),
 "P06-E06": ("DEFERRED", "", ["U-006", "U-007"], []),
 "P07-E01": ("M2", "", [], ["RI-01..RI-10 each have a property test", "fail closed when risk unavailable (REQ-RISK-001)"]),
 "P07-E02": ("M2", "Effective-dated, content-addressed rule sets.", [], ["activated rule set immutable", "every decision records rule_set_id"]),
 "P07-E03": ("M2", "", [], ["kill switch atomic by scope", "deterministic STP when enabled"]),
 "P07-E04": ("M4", "Synthetic labeled abuse suite.", [], ["spoofing/layering/wash/excess-cancel fixtures detected"]),
 "P07-E05": ("M4", "", [], ["alerts produce evidence, never sanctions (RI-10)"]),
 "P07-E06": ("M6", "", [], []),
 "P08-E01": ("M5", "", [], ["APPROVED only via authoritative callback (REQ-ONB-001)"]),
 "P08-E02": ("M5", "Synthetic PII only.", [], []),
 "P08-E03": ("M5", "Stub AD/NITA.", [], []),
 "P08-E04": ("M5", "Stubs.", ["U-005"], []),
 "P08-E05": ("M5", "", [], ["every FX/repatriation request has owner/status/timestamps"]),
 "P08-E06": ("M6", "", [], []),
 "P09-E01": ("M5", "", [], []),
 "P09-E02": ("M5", "Synthetic taxonomy.", [], []),
 "P09-E03": ("M5", "Synthetic taxonomy governance only.", [], []),
 "P09-E04": ("M5", "", [], ["originals immutable; amendments linked (REQ-DISC-001)"]),
 "P09-E05": ("M5", "", [], []),
}
CLASSES = [("T01", "ADR/design"), ("T02", "implementation"), ("T03", "unit/property tests"),
           ("T04", "integration/security/negative tests"), ("T05", "runbook/evidence")]
REVIEWS = {"T01": ["chief-architect", "security"], "T02": ["qa-certification"], "T03": ["qa-certification"],
           "T04": ["qa-certification", "security"], "T05": ["chief-architect"]}


def generate(prog, unk):
    open_unknowns = {u["id"] for u in unk if u["status"] != "CLEARED"}
    tasks = []
    for pid, p in prog["projects"].items():
        for i, epic in enumerate(p["epics"], 1):
            eid = f"{pid}-E{i:02d}"
            ms, note, unks, acc = PLAN.get(eid, ("OUT_OF_PHASE", "Project out of scope for SIMULATOR_ONLY.", [], []))
            live_unks = [u for u in unks if u in open_unknowns]
            for k, (cls, label) in enumerate(CLASSES):
                tid = f"{eid}-{cls}"
                deps = [f"{eid}-{CLASSES[k-1][0]}"] if k else []
                if pid != "P00" and k == 0:
                    deps.append("P00-E02-T02")
                if live_unks:
                    status = "BLOCKED-STAKEHOLDER"
                elif ms == "M0" and k == 0 and not deps:
                    status = "READY"
                else:
                    status = "BACKLOG"
                tasks.append({
                    "task_id": tid, "project": pid, "epic": epic, "class": label, "milestone": ms,
                    "owner_role": p["owner"], "status": status, "scope_note": note or None,
                    "dependencies": deps, "unknowns": live_unks,
                    "acceptance": acc if cls in ("T03", "T04") else
                                  (["ADR accepted by the human owner"] if cls == "T01" else
                                   ["builds clean; no float in money/price/qty paths"] if cls == "T02" else
                                   ["runbook + evidence linked in status.json"]),
                    "production_access": False,
                    "required_reviews": REVIEWS[cls],
                })

    return tasks


def ledger(prog, tasks, old):
    previous = old["tasks"]
    lost = set(previous) - {t["task_id"] for t in tasks}
    if lost:
        raise ValueError(f"would discard recorded tasks: {sorted(lost)}")
    return {"phase": prog["current_phase"], "environment_ceiling": prog["environment_ceiling"],
            "tasks": {t["task_id"]: previous.get(t["task_id"], {"status": t["status"], "evidence": [], "notes": ""})
                      for t in tasks}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="verify inventory, backlog and ledger without writing")
    options = parser.parse_args()

    base = ROOT / "manifests"
    prog = read_yaml(base / "program.yaml")
    unk = read_yaml(base / "unknowns.yaml")["unknowns"]
    check_register(ROOT, prog, unk, PLAN)
    tasks = generate(prog, unk)
    backlog = {"generated_from": "manifests/program.yaml", "tasks": tasks}
    path = base / "status.json"
    old = json.loads(path.read_text(), object_pairs_hook=unique) if path.exists() else {"tasks": {}}
    state = ledger(prog, tasks, old)
    target = base / "backlog.yaml"
    if options.check:
        if read_yaml(target) != backlog:
            raise ValueError("outdated backlog.yaml, review changes and run tools/scripts/gen_backlog.py")
        check_ledger(ROOT, tasks, old, state)
    else:
        target.write_text(yaml.safe_dump(backlog, sort_keys=False, width=120))
        if old != state:
            path.write_text(json.dumps(state, indent=1) + "\n")
    print("Inventory:", len(unk), "stakeholder gates,", len(tasks), "tasks, live states",
          dict(Counter(t["status"] for t in state["tasks"].values())))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, yaml.YAMLError) as err:
        sys.exit(f"inventory: {err}")
