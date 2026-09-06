---
name: compact-loop
description: Compacts long-running product-loop context into COMPACT.md, preserving current state, decisions, doubts, gates, tasks, and next actions. Use when the user types /compact-loop, before tool switches, or during long /loop-engine runs.
---

# Compact Loop

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Prevent context-window loss by creating a durable, human-readable context summary.

## When To Use

- User types `/compact-loop`.
- Before switching tools.
- Before or after a long `/loop-engine` run.
- When the chat is getting long.
- When `.ai/SESSION_LOG.md`, `HANDOFF.md`, or active planning docs become hard to scan.

## Required Reads

- `memories/MEMORY.md`
- `DOUBTS.md`
- `plan/main_plan.md`
- active `plan/step_*.md`
- `TASKS.yml`
- `GATES.yml`
- `DECISIONS.md`
- `EVIDENCE_LOG.md`
- `HANDOFF.md`
- `.ai/SESSION_LOG.md`

## Write

Update:

- `COMPACT.md`
- `HANDOFF.md`
- `.ai/SESSION_LOG.md`

## Summary Must Preserve

- Product name and status
- Current phase/gate
- Active task
- Latest completed work
- Open doubts
- Decisions
- Evidence status
- Files changed or important files
- Next command
- Do-not-do warnings

## Cite Live Decisions Only

`COMPACT.md` is read at the start of every session, so a dead decision cited
here misleads every chain. Summarize the **live** position and name the live
decision id behind each claim; never carry a superseded `Status:` or a
`plan/RETIRED.md` entry forward as current. When the plan recently changed,
run `loop plan-reconcile check` before writing.

## Native Tool Compaction

If the current tool has native context compaction, run it only after `COMPACT.md` is current. The repo summary is the source of truth across tools.

## Output

- Compact summary path
- Next action
- Anything still unsafe or unresolved


## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Related skills

- `strategic-compact` decides *when* to compact (phase boundaries). This skill is the *what* and *how* of the actual compact operation.
