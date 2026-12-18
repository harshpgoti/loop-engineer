---
name: sync-loop-state
description: "Reconcile drift between memory, handoff, tasks, gates and prod-gap state, and report what drifted."
---

# Sync Loop State

Inherits `docs/SKILL_CONTRACT.md`.

Keep durable loop state aligned so the next agent does not follow stale handoff or gate information.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. Where the work stands (the manifest's `## Progress`; `HANDOFF.md` and `CURRENT_STATE.md` in an older workspace), `memories/MEMORY.md`
3. `loop entry --open` - open questions, tasks and gates; `loop entry <ID>` prints one
4. The session manifest, `plan/PROD-GAP.md`

## Loop

```text
READ STATE FILES -> DETECT DRIFT -> APPLY SAFE FIXES -> REPORT (SYNC_REPORT.md) -> RECORD MEMORY/HANDOFF
```

Also run `loop plan-reconcile check` and carry any blockers into the report (owned
by `/revise-plan`, not fixed here).

### Rules

- Do not overwrite product decisions or task content.
- Record ambiguous drift instead of guessing.
- Prefer pointers and sync notes over destructive edits.
- Plan-surface drift is reported, not fixed here: run `loop plan-reconcile check`
  and carry its blockers into the report with the owning command (`/revise-plan`
  for plan edits). Sync never rewrites planning narrative to match memory.
- Safe fixes only: missing pointers, sync notes, and obvious handoff references.
- Record drift instead of guessing when reconciliation is ambiguous.

### Optional script

Use `scripts/sync_loop_state.py` for deterministic drift detection and safe fixes. A workspace that keeps one record prints the report and keeps no file: `--output <file>` keeps a copy. A workspace from before the record keeps `SYNC_REPORT.md` as it did.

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

1. The report, and the path of `SYNC_REPORT.md` where one is kept
2. Drift items found
3. Safe fixes applied
4. Next recommended command

### Write

- the report (`SYNC_REPORT.md` where one is kept)
- safe fixes, through `loop record memory`, `loop record handoff` and `loop write status`

### Closeout

Recommend `/status` after sync so the user can see the reconciled snapshot.
