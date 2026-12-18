---
name: feature-converge
description: Compares active feature spec/plan/tasks against TASKS.yml and implementation drift. Use at /develop-product closeout or /feature-converge.
---

# Feature Converge

Inherits `docs/SKILL_CONTRACT.md`.

Compare the feature document and `TASKS.yml` with the implementation.

## Output

Report drift inline, with the fixes or task IDs and the next task. The runtime
can maintain a gap report in an existing legacy feature folder.

### When

- End of each `/develop-product` session that touched code
- Before `/prod-gap` for a feature milestone

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `skills/feature-workflow/SKILL.md`
2. Active feature document or legacy folder
3. The feature's tasks, by id (`loop entry <ID>`), `HANDOFF.md`, `CURRENT_STATE.md`
4. `skills/living-docs-governance/SKILL.md` when product docs exist - documentation drift is convergence too

## Continuation

Terminus: **drift resolved or captured.** Detecting drift is not the deliverable -
for each item, either fix it now (when it is a small, safe reconciliation) or write
a `TASKS.yml` entry describing the rework. Do not hand the user a drift list with
nothing tracking it. See `docs/CONTINUATION.md`.

`loop write task` adds that entry.

## Loop

1. READ the active feature's Spec section, the Plan section, and the Tasks section
2. READ the diff since the last converge (or the full source tree if first run)
3. COMPARE the spec to the implementation
4. REPORT Spec and Standards findings inline

5. Run `loop feature converge` to check for drift.
6. Review gaps: missing artifacts, unchecked tasks, TASK id mismatch.
7. Fix real drift via `task-compiler` or update spec if scope changed (with user approval). When the drift traces to a revised plan rather than the build - the spec matches code that the plan no longer wants - run `loop plan-reconcile check` and fix the plan side there instead of reshaping the spec around a stale build.
8. `loop record handoff` with the next task from the active feature’s Tasks section.

### Command

`/feature-converge`

### Script

```bash
loop feature converge
python scripts/feature_converge.py
```
