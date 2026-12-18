---
name: loop-engine
description: "All-in-one loop: turns described work into a skill chain (plan, build, test, review, security, release), runs each stage to its exit, asks before deploying."
metadata:
  origin: "Loop Engineer; unattended runs adapted from pstack overnight guide, worker brief, autonomous-run and babysit playbooks, principle-never-block-on-the-human and principle-make-operations-idempotent (MIT, Lauren Tan) and gbrain maintain, minion-orchestrator, conventions/untrusted-content and core-cycle (MIT, Garry Tan)"
---

# Loop Engine

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`.

Picks the entry branch from state and keeps going across the plan/build boundary.
Both branches are routers of their own: this file decides which one runs, not how.
When the user describes the work, session start routes their words to a work chain
instead: ordered stages, each closed by recorded evidence, never by saying so.

Apply the write budget to every stage. Update the existing plan or record and
return one-off findings inline. Never use `.loop/` for extra checkouts, builds,
downloads, environments or reports. Use `loop scratch -- <command>` for temporary
output, or the runner's `LOOP_SCRATCH` when unattended.

## Required Reads

1. `AGENTS.md`
2. The session manifest - the page `loop session-start` prints, or `plan/SESSION_MANIFEST.md`
   in a workspace from before the record: `PHASE:` or `BUILD PHASE:`, or `CHAIN:` and
   `STAGE:` with the `## Chain` block; verification state, `## Auto-selected`
3. The manifest's core list: `CONTEXT.md`, and `HANDOFF.md` where the workspace has one.
   `plan/main_plan.md`, `memories/` and the ledgers wait for their trigger; in a chain the
   stage agents read them
4. The branch router the table below selects: `skills/plan-loop/SKILL.md` or
   `skills/develop-product/SKILL.md`

## Loop

```text
SESSION-START -> ROUTE -> [plan branch -> terminus] -> [build branch -> terminus] -> SESSION-END
SESSION-START -> ROUTE -> [chain stage -> exit evidence -> loop skills chain]* -> SESSION-END
```

1. Run `loop session-start --command /loop-engine --tool <tool> --text "<the user's words>"`
   every time, with whatever they typed after the command. The router decides whether
   the words start a chain and whether an empty plan is bootstrapped from them. With
   `plan/products/`, run `loop scope resolve --text "<what the user typed>"`; exit `2`
   means ask.

   For a new plan, read `## Plan bootstrap` in the manifest.

   Print the required files in that same command, and open no source file yet: in a chain
   the stage agent reads it, not you. The manifest is a file only in a workspace from before
   the record; elsewhere session start has printed it.

   ```bash
   loop session-start --command /loop-engine --tool <tool> --text "<words>" && cat <app>/AGENTS.md <app>/skills/loop-engine/chain.md && cat plan/SESSION_MANIFEST.md 2>/dev/null
   if grep -qs "^## Needs a decision" plan/SESSION_MANIFEST.md; then cat <app>/docs/shared/needs-a-decision.md; loop evidence | head -30; fi
   ```
2. Route on the first row that matches, then keep executing:

| State | Go to |
|---|---|
| `## Needs a decision` in the manifest | `docs/shared/needs-a-decision.md`, then re-route |
| A scope consumes a contract nobody provides | `loop scope check`; settle `plan/contracts/<id>.yml` |
| A blocking doubt is answerable now | `skills/plan-loop/phases/resolve-doubts.md` |
| `## Chain` in the manifest | `skills/loop-engine/chain.md` - run each stage in its own fresh agent, then the next |
| Plan uninitialized, or init, evidence or architecture gates blocked | `skills/plan-loop/SKILL.md` |
| No feature spec, spec not checklist-ready, or no tasks | `skills/plan-loop/SKILL.md` |
| `loop plan-reconcile check` reports blockers | reconcile first, then continue |
| Build gates pass and a task is ready | `skills/develop-product/SKILL.md` |
| Memory, handoff, tasks and gates disagree | `/sync-loop-state`, then re-route |
| Scripts fail to import or the workspace does not resolve | `/doctor` |

3. At the planning terminus, continue into the build branch when its gates pass.
   Crossing that boundary is this command's job, not the user's.
4. Run `loop record handoff`, then close with
   `loop session-end --command /loop-engine --summary "<progress>"`; it runs
   `/feature-converge` on the active feature and the memory review.

## Continuation

Terminus: **build slice complete**. When build gates are still blocked, the terminus
is the planning one instead: tasks compiled and a go/no-go given.

With a `## Chain` block, the terminus is the chain's **last offered stage done**, or a
named Stop Condition. Deploy always stops once for approval (Stop Condition 2): "ship
it" asks for the stage and never answers the approval. A stage the chain did not offer
is reported as an offer, not run.

Unattended runs are started only by `loop run`. In one, read `skills/loop-engine/unattended.md`
(the run's copy is `.loop/run-brief/unattended.md`): never ask, park every irreversible step.

## Failure modes

Stop when a question changes product direction and only the user can settle it, an
action needs approval or a blocker is human-owned, a failing eval case needs a product
decision rather than a fix, a chain stage fails (a Block or a red run) on more than 2
sources, or context runs out. Name the condition and what you need. Rollback and
recovery: `docs/shared/stop-rollback.md`.

## Output

Which branch ran and why, files changed (paths), gates and doubts changed, the
verification record of any task finished, human blockers, and the next action.
With a chain: the chain id and each stage's state and evidence id, read from
`loop skills chain`, never recalled. `loop verify stage <stage>` checks a stage's exit
and records its evidence id.
