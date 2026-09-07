---
name: sync-loop-state
description: Reconciles MEMORY, HANDOFF, TASKS, GATES, COMPACT, and PROD-GAP drift and writes SYNC_REPORT.md. Use when the user types /sync-loop-state or state files look inconsistent.
---

# Sync Loop State

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Keep durable loop state aligned so the next agent does not follow stale handoff or gate information.

## Read First

- `skills/sync-loop-state/SKILL.md`
- `memories/MEMORY.md`
- `HANDOFF.md`
- `TASKS.yml`
- `GATES.yml`
- `plan/SESSION_MANIFEST.md`
- `plan/PROD-GAP.md`
- `CURRENT_STATE.md`

## Write

- `SYNC_REPORT.md`
- safe updates to `memories/MEMORY.md` and `HANDOFF.md`
- `.ai/SESSION_LOG.md`

## Rules

- Do not overwrite product decisions or task content.
- Record ambiguous drift instead of guessing.
- Prefer pointers and sync notes over destructive edits.
- Plan-surface drift is reported, not fixed here: run `loop plan-reconcile check`
  and carry its blockers into the report with the owning command (`/revise-plan`
  for plan edits). Sync never rewrites planning narrative to match memory.

## Optional Script

Use `scripts/sync_loop_state.py` for deterministic drift detection and safe fixes.

## Closeout

Recommend `/status` after sync so the user can see the reconciled snapshot.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Reconcile product-loop state files when memory, handoff, tasks, gates, or compact summaries drift apart.

## How To Interpret

If the user says `/sync-loop-state`, `sync loop state`, `reconcile state`, or state files look inconsistent, execute this file directly.

## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. `skills/sync-loop-state/SKILL.md`
3. `memories/MEMORY.md`
4. `HANDOFF.md`
5. `TASKS.yml`
6. `GATES.yml`
7. `plan/SESSION_MANIFEST.md`
8. `plan/PROD-GAP.md`
9. `CURRENT_STATE.md`

## Loop

```text
READ STATE FILES -> DETECT DRIFT -> APPLY SAFE FIXES -> WRITE SYNC_REPORT.md -> UPDATE MEMORY/HANDOFF
```

Also run `loop plan-reconcile check` and carry any blockers into the report (owned
by `/revise-plan`, not fixed here).

<!-- merged from the /sync-loop-state command -->

### Rules (invocation)

- Do not overwrite product decisions or task content.
- Safe fixes only: missing pointers, sync notes, and obvious handoff/compact references.
- Record drift instead of guessing when reconciliation is ambiguous.

<!-- merged from the /sync-loop-state command -->

### Optional Script (invocation)

```bash
python scripts/sync_loop_state.py
```

Custom workspace:

```bash
python scripts/sync_loop_state.py --workspace ../product
```

## Continuation

**Reconcile, then resume - do not stop.** `/sync-loop-state` is mid-flight repair:
after fixing drift, continue the command that was interrupted. A drift report with
nothing acted on is not a result. Stop only if a conflict needs a user decision.
See `docs/CONTINUATION.md`.

## Output

Return:

1. `SYNC_REPORT.md` path
2. Drift items found
3. Safe fixes applied
4. Next recommended command
