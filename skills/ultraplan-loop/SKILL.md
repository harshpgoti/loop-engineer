---
name: ultraplan-loop
description: "Deep per-step planning for platform-scale products with several sub-products or agents, one step per session."
---

# ultraplan-loop

Inherits `docs/SKILL_CONTRACT.md`.
Deep per-step planning for **platform-scale** products (multiple sub-products / AI agents).

## Continuation

Terminus: **the active step is fully planned: pack complete, feature spec ready,
blocking doubts resolved or explicitly deferred, tasks compiled, and a go/no-go recorded.**
After filling the pack, continue automatically through `/spec-clarify`, `/spec-checklist`,
`/resolve-doubts`, and task compilation. Do not stop and list those for the user.

**One fully planned step per session is a deliberate context Stop Condition**, not
chunking: after its pack, spec and tasks are complete, report progress
(`plan/ULTRAPLAN_STATUS.md`), run `/session-start`, and continue the next step in a
fresh session. See `docs/CONTINUATION.md`.

## Output

One complete step pack, a ready feature spec, compiled tasks and a go/no-go.
Root steps use `plan/steps/NN-slug.md`. Sub-products own their steps and features
under `plan/products/<slug>/`. For a platform with a map, `plan/ULTRAPLAN_STATUS.md`
shows what remains.

## Required Reads

1. `AGENTS.md`

2. `skills/plan-loop/phases/ultraplan.md`
3. `plan/PRODUCT_MAP.md` (when present)

## Loop

1. READ the current product step from `plan/PRODUCT_MAP.md`
2. RUN the ultraplan harness on that step
3. EDIT the pack at the path labeled `Folder:`, which can be a single Markdown file
4. EMIT the next plan to run

### Script

For a new map only, these examples show how to detect scale and define modules.
Skip them if session start already created the map.

```bash
loop plan-loop scale -- --write
loop plan-loop modules -- "Agent A" "Portal B" --types agent product
```

Run `loop plan-loop decompose` when a new map needs packs. Select the next step
and refresh the tracker after editing its pack.

```bash
loop plan-loop ultraplan next
loop plan-loop ultraplan status
```

When the user names an existing step, target it explicitly instead of accepting the
tracker's default:

```bash
loop plan-loop ultraplan next --step "<step id or exact title>"
```

Rows bound to `plan/products/<slug>` (by `scope.json` map id or plan path), or to an
external `Workspace`, are planned by that owner and excluded from the root tracker.
Deferred rows are excluded until promoted.

### Wired From

- `/plan-loop` when `plan/PLAN_SCALE.md` says `platform`
- `/loop-engine` planning branch when ultraplan incomplete
