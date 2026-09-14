---
name: loop-engine
description: "All-in-one product loop: route to planning or building from gates and state, and carry planning into development when the gates pass."
---

# Loop Engine

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`.

Picks the entry branch from state and keeps going across the plan/build boundary.
Both branches are routers of their own: this file decides which one runs, not how.

## Required Reads

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md` - `PHASE:` or `BUILD PHASE:`, verification state,
   `## Auto-selected`
3. `memories/MEMORY.md`, `plan/main_plan.md`, `HANDOFF.md`
4. The branch router the table below selects: `skills/plan-loop/SKILL.md` or
   `skills/develop-product/SKILL.md`

## Loop

```text
SESSION-START -> ROUTE -> [plan branch -> terminus] -> [build branch -> terminus] -> SESSION-END
```

1. Run `loop session-start --command /loop-engine --tool <tool>`, adding
   `--text "<idea>"` only for an uninitialized plan. With `plan/products/`, run
   `loop scope resolve --text "<what the user typed>"`; exit `2` means ask.
2. Route on the first row that matches, then keep executing:

| State | Go to |
|---|---|
| `## Needs a decision` in the manifest | `docs/shared/needs-a-decision.md`, then re-route |
| A scope consumes a contract nobody provides | `loop scope check`; settle `plan/contracts/<id>.yml` |
| A blocking doubt is answerable now | `skills/plan-loop/phases/resolve-doubts.md` |
| Plan uninitialized (session start writes `plan/PLAN_BOOTSTRAP.md`), or init, evidence or architecture gates blocked | `skills/plan-loop/SKILL.md` |
| No feature spec, spec not checklist-ready, or no tasks | `skills/plan-loop/SKILL.md` |
| `loop plan-reconcile check` reports blockers | reconcile first, then continue |
| Build gates pass and a task is ready | `skills/develop-product/SKILL.md` |
| Memory, handoff, tasks and gates disagree | `/sync-loop-state`, then re-route |
| Scripts fail to import or the workspace does not resolve | `/doctor` |

3. At the planning terminus, continue into the build branch when its gates pass.
   Crossing that boundary is this command's job, not the user's.
4. Close with `loop session-end --command /loop-engine --summary "<progress>"`; it runs
   `/feature-converge` on the active feature and the memory review.

## Continuation

Terminus: **build slice complete**. When build gates are still blocked, the terminus
is the planning one instead: tasks compiled and a go/no-go given.

## Failure modes

Stop when a question changes product direction and only the user can settle it, an
action needs approval or a blocker is human-owned, a failing eval case needs a product
decision rather than a fix, or context runs out. Name the condition and what you
need. Rollback and recovery: `docs/shared/stop-rollback.md`.

## Output

Which branch ran and why, files changed (paths), gates and doubts changed, the
verification record of any task finished, human blockers, and the next action.
