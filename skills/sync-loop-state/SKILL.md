---
name: sync-loop-state
description: Reconciles MEMORY, HANDOFF, TASKS, GATES, COMPACT, and PROD-GAP drift and writes SYNC_REPORT.md. Use when the user types /sync-loop-state or state files look inconsistent.
---

# Sync Loop State

Inherits `docs/SKILL_CONTRACT.md`.

Keep durable loop state aligned so the next agent does not follow stale handoff or gate information.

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

- Do not overwrite product decisions or task content.
- Safe fixes only: missing pointers, sync notes, and obvious handoff/compact references.
- Record drift instead of guessing when reconciliation is ambiguous.
## Script

### Optional script

Use `scripts/sync_loop_state.py` for deterministic drift detection and safe fixes.

```bash
python scripts/sync_loop_state.py
```

Custom workspace:

```bash
python scripts/sync_loop_state.py --workspace ../product
```

## Closeout

Recommend `/status` after sync so the user can see the reconciled snapshot.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. `memories/MEMORY.md`
3. `HANDOFF.md`
4. `TASKS.yml`
5. `GATES.yml`
6. `plan/SESSION_MANIFEST.md`
7. `plan/PROD-GAP.md`
8. `CURRENT_STATE.md`

- `memories/MEMORY.md`
- `HANDOFF.md`
- `TASKS.yml`
- `GATES.yml`
- `plan/SESSION_MANIFEST.md`
- `plan/PROD-GAP.md`
- `CURRENT_STATE.md`
## Loop

```text
READ STATE FILES -> DETECT DRIFT -> APPLY SAFE FIXES -> WRITE SYNC_REPORT.md -> UPDATE MEMORY/HANDOFF
```

Also run `loop plan-reconcile check` and carry any blockers into the report (owned
by `/revise-plan`, not fixed here).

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
