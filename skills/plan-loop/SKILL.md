---
name: plan-loop
description: "Run planning end to end: grill assumptions, pressure-test contested decisions, ultraplan platform steps, clarify the spec, and compile buildable tasks."
---

# Plan Loop

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`.

A thin router. The runtime computes the phase from state and writes it into the
manifest; this file maps that phase to one phase file. Load it, finish it, recompute,
load the next. Never read all of `phases/` up front, and never stop after one phase
(`docs/CONTINUATION.md`).

## Required Reads

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md` - the `PHASE:` line, the skills it names, `## Auto-selected`
   and `## Plan bootstrap` when starting from an idea
3. The manifest's core list (`CONTEXT.md`; `HANDOFF.md` in an older workspace) and its
   `## Progress`, then `plan/main_plan.md`
4. The phase file for the current `PHASE:`, and only the skills the manifest lists for it
5. On demand: a strategy section in `plan/main_plan/`, `memories/`, a decision or finding by id
   (`loop entry <ID>`), `skills/scope/SKILL.md` when `plan/products/` exists

## Loop

```text
SESSION-START -> [PHASE -> phase file -> recompute]* -> TERMINUS -> SESSION-END
```

1. Run `loop session-start --command /plan-loop --tool <tool>`. Pass `--text "<user product idea>"`
   only when `plan/main_plan.md` is missing or `UNINITIALIZED`; on an initialized plan
   the text is routing context, never a re-bootstrap.
2. With `plan/products/`, run `loop scope resolve --text "<what the user typed>"`.
   Exit `2` means ask which sub-product.
3. Work any `## Needs a decision` block first - `loop fresh`, `loop evidence`,
   `loop graph check` (`docs/shared/needs-a-decision.md`).
4. Load the phase file for the `PHASE:` line:

| Phase | Selected when | File |
|---|---|---|
| grill | plan uninitialized, or a pivot | `phases/grill.md` |
| resolve-doubts | a blocking doubt is answerable now | `phases/resolve-doubts.md` |
| council | a recorded decision has two or more live options | `phases/council.md` |
| ultraplan | platform scale with an incomplete step | `phases/ultraplan.md` |
| spec-clarify | no feature spec yet (`loop feature new`), or it has open questions | `phases/spec-clarify.md` |
| spec-checklist | before locking the Plan section | `phases/spec-checklist.md` |
| task-compiler | checklist Ready and no blocking doubt | `phases/task-compiler.md` |

5. Load a skill the manifest's `## Auto-selected` block names (agent, domain, frontend)
   when the phase reaches its subject. Need something the manifest does not name?
   `loop skills find "<need>"`.
6. Source a claim before it becomes a decision: `loop research "<query>"`, then
   `loop record evidence`. Record decisions with `loop record decision`
   (`docs/shared/recording.md`); never hand-append either ledger.
7. When a phase reverses earlier planning, reconcile before advancing:
   `loop plan-reconcile fanout --decision <id>`, update every listed file, then
   `loop plan-reconcile check` to 0 blockers.
8. Draft `DEPLOYMENT_PLAN.md` only when deployment inputs changed or no draft exists.
9. Run `loop record handoff`, then close with
   `loop session-end --command /plan-loop --summary "<progress>"`; it converges the active
   feature and curates memory.

Once the plan exists, route corrections to `/revise-plan` instead of re-grilling.

## Continuation

Terminus: **tasks compiled and a go/no-go for build.** Under `/loop-engine` the build
branch continues from the planning terminus. Under `/plan-loop`, starting the build is the user's call.

## Failure modes

Stop and ask when a decision changes product direction, evidence is too weak for a
major product or architecture call, regulated data is requested before its gate
passes, or a cloud or LLM vendor choice carries unresolved cost, compliance, or
lock-in impact. Name the condition and what you need. Rollback and recovery:
`docs/shared/stop-rollback.md`.

## Output

Files changed (paths), doubts answered or opened (`DQ-xxx`), evidence added (`E-xxx`),
the council verdict when council ran, new task ids, the next `PHASE:`, and the next
command. Detail lives in the files (`docs/shared/concise-output.md`).
