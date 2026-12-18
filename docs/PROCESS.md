# Process Architecture

Loop Engineering OS runs three master commands. Each is a thin router: a deterministic
script computes the phase from workspace state, and the command loads the one file that
runs it. Skills outside the phase stay unread until a phase, the session manifest, or
`loop skills find` names them (`manifests/skill_triggers.json`).

## `/plan-loop`

`scripts/plan_phase.py` puts a `PHASE:` line in the session manifest, the page a session start prints.

```text
session-start       upkeep by code, then the manifest
-> grill            plan uninitialized, or a pivot
-> resolve-doubts   a blocking doubt is answerable now
-> council          an open decision records two or more options (Options: A | B)
-> ultraplan        platform scale with an incomplete step
-> spec-clarify     no feature spec yet, or it has open questions
-> spec-checklist   before locking feature-plan.md
-> task-compiler    AC-numbered acceptance, files, max_files / max_loc
-> session-end      converge, memory review
```

Terminus: tasks compiled and a go/no-go. Tasks and gates go through `loop write`, decisions
through `loop record decision`, claims through `loop record evidence`, and reversals through
`loop plan-reconcile`.

Key files: `skills/plan-loop/SKILL.md`, `skills/plan-loop/phases/*.md`.

## `/develop-product`

`scripts/build_phase.py` writes a `BUILD PHASE:` line, the verification state, and - when
`worker.command` is configured - the isolated `loop worker enqueue` command for the task.

```text
session-start
-> clarify     a blocking doubt is answerable now
-> scaffold    no source tree yet
-> implement   plan the diff, loop plan-check, smallest change, tests at the seam, loop test
-> test        a QA task, or built but not verified for the current source
-> converge    feature converge (caps, duplicates, acceptance ids, spec-silent code),
               independent review (loop review on a second provider when configured),
               loop verify done
-> evaluate    eval cases exist and the score is stale or regressed
-> release     prod-gap, security, deployment plan, CI/CD, release-check
-> deploy      approval, then every resource recorded as it is created
-> session-end
```

Terminus: the build slice is complete. A task is done only when `loop verify done`
accepts it: a green `loop test` run for the current source, or a recorded waiver.
`/commit` runs `loop check` first.

Key files: `skills/develop-product/SKILL.md`, `skills/develop-product/phases/*.md`.

## `/loop-engine`

```text
session-start
-> needs a decision / contracts / blocking doubts first
-> a work chain, when the user's words route to one: its stages in order, each run
   by its own fresh agent (`agents/<stage>.md`) and closed by recorded evidence
   (`loop skills chain`)
-> plan branch while plan gates are blocked
-> build branch once they pass
-> session-end
```

Terminus: the build slice, or the planning terminus when build gates stay blocked. With a
chain: its last offered stage done, or a named Stop Condition; deploy always stops once
for approval.

Key files: `skills/loop-engine/SKILL.md`, `skills/loop-engine/chain.md`.

## `/revise-plan`, `/ask-loop`, `/resolve-doubts`

- `/revise-plan` loads the full plan surface, routes each stated fact to the file that owns
  it, reopens gates the change invalidates, and records the revision.
- `/ask-loop` answers from the plan and, when the docs are silent, the code. Read-only.
- `/resolve-doubts` walks every blocking doubt plan-wide and ends GO or NO-GO.

## Read-only reports

`/prod-gap` writes launch blockers; `/release-check` a readiness verdict; `/status` a
snapshot; `/doctor` runtime health; `/sync-loop-state` drift between memory, handoff, tasks
and gates. Each prints its report; `/prod-gap` also keeps `plan/PROD-GAP.md`, which the
release phase reads. They report and name the next command; they do not cascade.

## What keeps the loop honest

| Mechanism | Where |
|---|---|
| Phase routing from state, not model judgement | `scripts/plan_phase.py`, `scripts/build_phase.py` |
| Verification ledger and the done gate | `scripts/verification.py` (`loop test`, `loop verify done`) |
| Executable constraints | `scripts/constraints.py` (`loop check`) |
| Ledgers written through one checked helper, and kept small by code | `scripts/loop_write.py` (`loop write`, `loop entry`), `scripts/upkeep.py` |
| A correction seen twice becomes a proven check a person accepts | `scripts/corrections.py`, `scripts/checks.py` (`loop correct`, `loop checks`), `docs/FACTORY.md` |
| What Loop's own changes did, and the HOLD on a recipe | `scripts/factory.py` (`loop factory`) |
| Clarification from the plan and the diff | `scripts/plan_check.py` |
| Hard enforcement where verified | `scripts/install_hooks.py` (Claude Code, Cursor) |
| Degraded runtime steps surfaced | `scripts/degraded.py` -> `## Degraded` in the manifest |
| Trace of tools, phases, tokens, duration | `scripts/trace_log.py` (`loop trace`) |

## Validation

```bash
python scripts/validate_template.py
python scripts/skill_audit.py
python scripts/skill_triggers.py check
python scripts/validate_outputs.py --workspace <product-workspace>
```

Rubrics: `evals/plan_quality_rubric.md`, `evals/development_quality_rubric.md`.
