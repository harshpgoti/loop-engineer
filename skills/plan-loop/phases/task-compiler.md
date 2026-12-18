# Phase: Task Compiler

> Loaded by `skills/plan-loop/SKILL.md` when `PHASE: task-compiler` - the last planning phase, run after `spec-checklist` is Ready and before `/develop-product`.

## Purpose

Turn strategy into small, gated engineering tasks.

## Required Reads

- `plan/main_plan.md`
- active `plan/step_*.md`
- active feature’s Spec section, the Plan section, the Tasks section (`.loop/active-feature.json`)
- What is open (`loop entry --open`), and the decisions, gates and tasks the plan names, by id
  (`loop entry <ID>`)
- `templates/acceptance_criteria.template.md`
- `templates/test_plan.template.md`
- `templates/feature_tasks.template.md`

## Cut vertically

A task is a **tracer bullet**: a narrow but complete path through every layer the behaviour
touches - schema, service, interface, tests - not a horizontal slice of one layer. A finished
task is demoable or verifiable on its own.

"Add the claims table", "add the claims endpoint", "add the claims screen" is three tasks that
each prove nothing and cannot be checked until all three land. "A user can see one imported
claim" is one task that proves the whole path works, thinly.

Prefactoring goes first: make the change easy, then make the easy change.

Then the riskiest unknown: the task most likely to change the plan lands before the tasks
that build on it. A measured goal (a score, a latency, a cost) gets a harness-plus-baseline
task ahead of the work units, so each unit's check reads the old value against the new.

A change of one or two files with an obvious approach is one task: skip the slicing and
sequencing ceremony.

## The one exception: a wide refactor

One mechanical change whose blast radius fans across the codebase - rename a column, retype a
shared symbol - cannot be a tracer bullet. A single edit breaks thousands of call sites and no
vertical slice lands green. Sequence it **expand -> migrate -> contract** instead:

| Task | What it does | Blocked by |
|------|--------------|------------|
| expand | Add the new form beside the old. Nothing breaks | - |
| migrate (one per batch) | Move call sites over, batched by package or directory | expand |
| contract | Delete the old form once no caller remains | every migrate |

Tests stay green batch to batch because the old form still exists. When even a batch cannot
stay green alone, keep the sequence but let the batches share an integration branch that all
block a final integrate-and-verify task - green is promised there, and only there.

For an internal API (every caller is in this repo), migrate the callers and delete the legacy
API in the same task wave, with no shim left for later. A test that only protected the old
internals is deleted by a task whose `files:` names it, and reported. An external API is
deprecated per `skills/api-design/SKILL.md` instead.

## Compilation Rules

- Every task must map to a user-visible outcome, platform capability, risk reduction, or validation need.
- Every development task needs acceptance criteria, and each one is independently checkable.
  Number them `AC-1: ...`, `AC-2: ...`; the test that proves a line names its id, and
  converge reports any id no test names.
- Set `files:` to the paths the task should touch, and `max_files` / `max_loc` from the
  plan's estimate. Converge flags a diff over either cap: an oversized change is the
  strongest predictor of an agent pull request that is never merged (arXiv:2601.15195).
- Risky tasks need a gate (`loop write gate`).
- **Reconcile before compiling.** Run `loop plan-reconcile check`: superseded or
  retired ids cited as live, scope/root mirror divergence, and map-vs-tracker
  mismatches must be fixed or retired (`loop plan-reconcile retire`) first -
  compiling tasks on top of a contradicted plan bakes the old story into the
  build. Blockers must read 0.
- **Sized for one fresh context window.** A task an agent cannot hold in a single session gets
  split, or it gets abandoned halfway and picked up wrong.
- Name the **seam** the task's tests will observe from (`skills/codebase-design/SKILL.md`).
  Prefer an existing seam, and the highest one that reaches the behaviour.
- Blockers must be explicit: `blocked_by` names the tasks that genuinely gate this one, and a
  task with none can start immediately. Work the frontier - whatever has no unfinished blocker.
- **No placeholders.** No `TBD` or empty acceptance line survives into `TASKS.yml`: resolve
  it from the plan, ask it per `docs/shared/choice-gate.md`, or record a blocking doubt
  (`loop doubts add`) and compile that task once it is answered.
- Write human-readable tasks to the active feature’s Tasks section using `[P]` for parallel-safe items and `files:` paths.
- Sync the same task ids into `TASKS.yml` - do not maintain two conflicting lists.
- The command is `loop write task --json <file>`, one JSON object per task with the fields under
  Task Shape. All are checked before the first is written. A field over its limit is refused:
  shorten it, and keep the detail in the feature's Tasks section.

## Output Files

Update or create (touch-only):

- new and changed tasks and gates, with `loop write`
- active feature’s Tasks section (when `.loop/active-feature.json` exists)
- `docs/ACCEPTANCE_CRITERIA.md` and `docs/TEST_PLAN.md` - only when
  acceptance/tests changed this run (generated views of `tasks.md`/`TASKS.yml`,
  never a second hand-maintained copy)
- the hand-off, with `loop record handoff`

A one-document feature (`plan/features/NNN-slug.md`) keeps `spec.md`, `clarifications.md`, `spec-checklist.md` and `tasks.md` as its Spec, Clarifications, Spec checklist and Tasks sections.

## Task Shape

Each task should include:

- id
- title
- phase
- gate
- status
- priority
- blocked_by
- acceptance (`AC-n:` numbered)
- files, max_files, max_loc
- the seam its tests observe from
- verified_by - never written by the compiler; `loop verify done` sets it

## Output (summary only)

- New/updated tasks (ids + titles only, not full YAML)
- New/updated gates (changed only)
- Acceptance criteria summary (one line + link)
- Next build task (`T-xxx`)

## Continue automatically

This is the **planning terminus**: tasks are compiled and the feature is buildable.

- Invoked via `/loop-engine`: continue into `skills/develop-product/SKILL.md` when the
  build gates pass - do not stop at the plan/build boundary.
- Invoked via `/plan-loop` (or a phase command that cascaded here): report the
  go/no-go and the compiled tasks, then run `loop session-end`. Starting the build
  is a scope change the user opts into with `/develop-product` or `/loop-engine`.

Either way, finish the run: `loop record handoff`, and `loop record memory` when a later
session must know something, before ending. See `docs/CONTINUATION.md`.

Adapted from pstack/skills/figure-it-out/SKILL.md, pstack/skills/poteto-mode/playbooks/multi-phase-plan.md and pstack/skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md, and gbrain/skills/ask-user/SKILL.md and gbrain/skills/resolve-before-asking/SKILL.md (pstack and gbrain, MIT); see THIRD_PARTY_NOTICES.md.
