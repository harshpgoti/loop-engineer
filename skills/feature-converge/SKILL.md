---
name: feature-converge
description: Compares active feature spec/plan/tasks against TASKS.yml and implementation drift. Use at /develop-product closeout or /feature-converge.
---

# Feature Converge

Inherits `docs/SKILL_CONTRACT.md`.

Post-build drift check: spec, feature-plan, tasks.md, and `TASKS.yml` stay aligned.

## Output

- `converge-report.md`
- Recommended next command: `/develop-product`, `/spec-clarify`, or `/prod-gap`

`converge-report.md`, the drift items fixed or the task IDs created for them, and
the next task.
### When

- End of each `/develop-product` session that touched code
- Before `/prod-gap` for a feature milestone

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads
1. Active feature folder
2. `TASKS.yml`, `HANDOFF.md`

3. `skills/feature-workflow/SKILL.md`
4. Active feature folder artifacts
5. `TASKS.yml`, `HANDOFF.md`, `CURRENT_STATE.md`
6. `skills/living-docs-governance/SKILL.md` when product docs exist - documentation drift is convergence too
## Continuation

Terminus: **drift resolved or captured.** Detecting drift is not the deliverable -
for each item, either fix it now (when it is a small, safe reconciliation) or write
a `TASKS.yml` entry describing the rework. Do not hand the user a drift list with
nothing tracking it. See `docs/CONTINUATION.md`.

## Loop

1. READ the active feature's `spec.md`, `feature-plan.md`, and `tasks.md`
2. READ the diff since the last converge (or the full source tree if first run)
3. COMPARE the spec to the implementation
4. EMIT `converge-report.md` with Spec / Standards axes

5. Run `loop feature converge` to write `converge-report.md`.
6. Review gaps: missing artifacts, unchecked tasks, TASK id mismatch.
7. Fix real drift via `task-compiler` or update spec if scope changed (with user approval). When the drift traces to a revised plan rather than the build - the spec matches code that the plan no longer wants - run `loop plan-reconcile check` and fix the plan side there instead of reshaping the spec around a stale build.
8. Update `HANDOFF.md` with next task from active feature `tasks.md`.

### Command

`/feature-converge`

### Script

```bash
loop feature converge
python scripts/feature_converge.py
```
