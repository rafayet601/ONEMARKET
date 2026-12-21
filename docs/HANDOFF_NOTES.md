# Handoff notes

How the research report was turned into an orchestration kit, and the calls that were made along the way. The spec stays authoritative; these notes resolve gaps and conflicts in it.

## What changed from the source report

- **Citation tokens stripped.** The report's inline citations were research-tool tokens with no URLs, so they couldn't be resolved. Evidence-status labels survive and still govern. If you need traceable sources (for steering packs or A0), re-export the report with URLs and drop them into `docs/spec/sources.md`.
- **Spec is read-only.** Enforced by `.claude/settings.json` and `.claude/hooks/guard.py`.

## Resolutions

| # | Issue in source | Resolution |
|---|---|---|
| 1 | Days 0-30 mixes human work (legal, procurement, infra discovery, finance) with engineering. | Orchestrator does engineering only. Human work is tracked as U-001..U-010 and gates A0-A6, all `PENDING_HUMAN`. |
| 2 | Critical path text says P02/P07 -> P04/P06, but the DAG has P04 depending only on P01. | DAG wins. P04 can start after M1. P06 needs P02 and P04. |
| 3 | P05 is on the critical path but almost every epic needs U-004 (real DSE topology). | P05 split: local observability and hardening in scope; topology, PTP and DR deferred. |
| 4 | P03 and P10 can't progress without licensed FIX specs or BSEC product approvals. | Marked `OUT_OF_PHASE`. No `market-structure` subagent shipped yet; add one when P10 opens. |
| 5 | Agent table assigns "required reviews", which could read as agents approving each other's work into production. | Subagent reviews are engineering reviews only. All gate approvals stay human. |
| 6 | MVP latency targets (e.g. sim p50 <= 10 us) are hardware-dependent. | Treated as informational on dev/CI machines. Reports must record hardware and offered vs achieved load. |
| 7 | 295 epic tasks is too much for one session to hold. | Work is chunked into milestones M0-M6 with a human checkpoint after each. |
| 8 | Baseline is dated Dec 12, 2026. T+1 (Jan 4, 2027) and scrip netting (Dec 17, 2026) are imminent and may land before this code matters. | No change to defaults: those rule packs stay inactive until a human records the approval artifact and clears U-006/U-007. Revisit the baseline table before M4. |

## Guardrail limits

The guard hook is a pattern backstop, not a sandbox. It blocks obvious production hostnames, non-SIM environment flags, likely secrets, writes to the spec or `contracts/authorized/`, and edits to Accepted ADRs. Run Claude Code without network beyond package registries if you want a hard boundary.

## Files

| Path | Purpose |
|---|---|
| `CLAUDE.md` | Orchestrator brief, rules, milestones, dispatch table |
| `.claude/agents/*.md` | 10 role subagents with scoped ownership and forbidden actions |
| `.claude/settings.json`, `.claude/hooks/guard.py` | Deny rules + PreToolUse guard |
| `manifests/program.yaml` | Projects, deps, budgets, phase and environment ceiling (human-edited) |
| `manifests/unknowns.yaml` | U-001..U-010 gates (human-edited) |
| `manifests/backlog.yaml`, `status.json` | Generated task backlog and live status ledger |
| `manifests/traceability.csv` | REQ-* to test mapping |
| `tools/scripts/gen_backlog.py` | Regenerates backlog; preserves status |
| `docs/KICKOFF_PROMPT.md` | First message to paste into Claude Code |
