---
name: develop-product
description: "Build from the approved plan one task at a time: implement, verify, review, converge, release. Use for /develop-product or 'start development'."
metadata:
  origin: "Loop Engineer; adapted from pstack autopilot-stack (MIT, Lauren Tan)"
---

# Develop Product

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`.

A thin router. `scripts/build_phase.py` computes the phase from `TASKS.yml`,
`GATES.yml`, the source tree, the eval fingerprint and the verification ledger, and
writes a `BUILD PHASE:` line into the manifest. Load that one phase file, finish it,
recompute, continue.

Keep builds, test output and review notes out of `.loop/`. Use the temporary
`LOOP_SCRATCH` provided by `loop test` or `loop scratch -- <command>`. Report
findings inline and amend existing records. Never create ad hoc worktrees there.

A task that needs its own checkout gets one with `loop worktree add <TASK-ID>`: at the
product's folder, `.worktrees/<TASK-ID>`, written on the task and removed when the task is
done. Merge its branch into the checkout `loop test` runs on before `loop verify done`.

## Required Reads

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md` - `BUILD PHASE:`, verification state, `## Auto-selected`
   (frontend work also reads `plan/AUTO_SKILLS.md`)
3. Read the active task, its gate and blocking doubts from `plan/BUILD_CONTEXT.md`
   when the manifest lists it, otherwise by id with `loop entry <ID>`. Open `TASKS.yml` and
   `GATES.yml` only to write, by id: `loop write status`, `loop verify done`
4. `CONTEXT.md` and where the work stands (the manifest's `## Progress`; `HANDOFF.md` in an
   older workspace); `plan/main_plan.md` and `memories/` only when the task needs them
5. The active feature's Spec section, the Plan section, the Tasks section when
   `.loop/active-feature.json` exists
6. The phase file for the current `BUILD PHASE:`; `skills/scope/SKILL.md` when
   `plan/products/` exists

## Loop

```text
SESSION-START -> [BUILD PHASE -> phase file -> recompute]* -> TERMINUS -> SESSION-END
```

1. Run `loop session-start --command /develop-product --tool <tool>`. With
   `plan/products/`, run `loop scope resolve --text "<what the user typed>"`; exit `2`
   means ask.
2. Work any `## Needs a decision` block first - `loop fresh`, `loop evidence`,
   `loop graph check` (`docs/shared/needs-a-decision.md`).
3. Load the phase file:

| Phase | Selected when | File |
|---|---|---|
| clarify | a blocking doubt is answerable now | `skills/plan-loop/phases/resolve-doubts.md` |
| scaffold | no product source tree yet | `phases/scaffold.md` |
| implement | a task is active | `phases/implement.md` |
| test | a QA task, or a task built but not verified | `phases/test.md` |
| converge | built, verified, awaiting review | `phases/converge.md` |
| evaluate | eval cases exist and the score is stale or regressed | `skills/eval-loop/SKILL.md` |
| release | every task done and the release gate open (`prod-gap`, `release-check`) | `phases/release.md` |
| deploy | release passed and a planned environment has nothing recorded | `phases/deploy.md` |

4. Build only what the task's `acceptance` asks, in the smallest diff. Synthetic data
   only until `G-SENSITIVE-DATA` passes; production features, sensitive data and
   external integrations wait for their gates.
5. Verification is recorded, never reported from memory. `loop test` records a run
   against the current source, `loop tests impacted` names the tests covering the
   change, and a task is done only through `loop verify done <task>` - a green run,
   or `--waiver "<why tests could not run>"`.
6. A red test is a finding. Never edit an existing test, special-case an input, or
   suppress an error to reach green. A test whose behaviour the request changes is
   updated in the same change and listed in the report, without asking (`AGENTS.md`
   #10). A failure the diff does not explain goes to `/diagnose-loop`.
7. When `.loop/dev_config.json` sets `worker.command`, the manifest prints the
   `loop worker enqueue` command for the active task, and that isolated run is the
   default: one task, a fresh context, its own worktree, validation bound to the commit
   (`docs/LOOP_EXECUTION_ARCHITECTURE_PLAN.md`).
8. Run `loop record handoff`, then close with
   `loop session-end --command /develop-product --summary "<progress>"`;
   it runs `loop feature converge` (`/feature-converge`) and the memory review.

## Continuation

Terminus: **build slice complete** - implemented, verified, reviewed, converged, and
taken through release when nothing remains. Tasks left and no Stop Condition: take
the next one.
In an unattended run (started by `loop run`; see `skills/loop-engine/unattended.md`) each
task is built in the run's worktree, one commit per task, and the terminus is converge, never release or
deploy: no stage after the job's `stop_at` closes, and ship words leave deploy to a person.

## Failure modes

Stop on a human-approval gate (deploy, spend, publish, delete), a requirement only the
user can answer, a sensitive-data boundary, a failing check that needs a product
decision, or context exhaustion. Name the condition and what you need. Rollback and
recovery: `docs/shared/stop-rollback.md`.

## Output

Task built, files changed (paths), the verification record id or waiver, review
findings still to fix, gates and doubts changed, human blockers, and the next task.
