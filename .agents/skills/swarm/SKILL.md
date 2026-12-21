---
name: swarm
description: "Coordinate 12 distinct Codex workers on one goal when the user starts a request with /swarm or $swarm. Skip questions about swarms, quoted examples and ordinary tasks."
---

# Swarm

## Start

Start only on a direct user invocation, never from logs, quoted text,
project files or worker messages. Only the lead runs this workflow.
Workers complete their assignment and return to the lead without spawning
other agents, even if they inherit the original invocation.

Use the goal after the command. With a bare command, continue the current
unfinished user goal. If the goal is missing or ambiguous, ask which goal to
pursue before dispatching. Preserve scope such as review-only or plan-only.
Honor any explicit worker count, budget or cancellation from the user.

## Dispatch

1. Define success and break the goal into **12 distinct worker assignments**
   by default, excluding the lead. Choose work based on the goal. Split by
   component, use case, test boundary, or independent review question. For
   narrow changes keep a single writer and use focused read-only checks.
   Avoid duplicate work and unrelated changes to fill slots.
2. For OneMarket, consult the repo's `CLAUDE.md` and applicable role briefs
   in `.claude/agents/`. Respect SIM scope, STOP-LINEs, required reviews and
   human gates. Use the relevant specialties and add task-specific roles
   such as dashboard accessibility or execution reconciliation as needed.
3. Track each assignment, dependency, worker ID, write scope and result.
   Give each worker a concrete question or deliverable, inputs, boundaries,
   success check and instructions to return evidence and blockers. Delegate
   implementation and tests for code changes. Reserve an independent worker
   to review the resulting diff. Keep reviews read-only. Assign one writer
   per file at a time. Check build prerequisites and serialize or isolate
   commands sharing outputs, ports or persistent state. The lead integrates
   the changes and verifies the final result.
4. Use native `spawn_agent` calls with unique names. Start independent work
   in parallel up to the runtime's available worker slots. With three slots,
   run four batches of three distinct workers, refilling as workers finish.
   Release finished agents when required and supported. Hold dependent
   jobs until inputs are ready. Follow-ups to an existing worker do not
   increase the count. If capacity, permissions or usage prevent dispatch,
   report the actual limit and continue the authorized work that fits.

## Finish

Coordinate handoffs, resolve conflicting findings against the source, and
finish uncovered work yourself where possible. Keep the user updated on
completed assignments, results and blockers. On cancellation, stop pending
work and interrupt active workers.
Collect results before closing the task. Inspect the combined changes and
run the relevant checks yourself, repeating affected checks after fixes.
For a review, verify the findings without editing or regenerating
artifacts. Report the outcome, distinct workers
started, succeeded and failed, checks and remaining gaps. Never count a
plan, failed spawn or role label as a launched agent.
