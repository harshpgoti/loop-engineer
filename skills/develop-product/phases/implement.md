# Phase: Implement

> Loaded by `skills/develop-product/SKILL.md` when `BUILD PHASE: implement`.
> Load only this file. The other phase files are for other phases.

## Purpose

Build the one task named in `plan/BUILD_CONTEXT.md`, in the smallest safe diff, with
the tests that prove it.

## Read First

1. `plan/BUILD_CONTEXT.md` - the active task, its dependencies, its gate, and the
   doubts that block it
2. The active feature's Spec, Plan and Tasks sections
3. `skills/implementation-planner/SKILL.md`, and `skills/codebase-design/SKILL.md`
   when the change places a seam or shapes an interface
4. `skills/tdd/SKILL.md` - the bar a test has to clear
5. `skills/feature-workflow/SKILL.md`, and any skill the manifest's `## Auto-selected`
   block names for this task

Do **not** preload the security, deployment, prod-gap or release skills - they load
in the `release` phase.

## Process

1. **Blockers first.** Do not build past an unanswered blocking question listed in
   `plan/BUILD_CONTEXT.md`; each comes with a recommended answer.
2. **Set the task `in_progress`**: `loop write status <ID> in_progress`. While it is,
   existing tests are protected: where hooks are installed (`loop hooks install`), an edit to a tracked
   test the task does not name is denied. A test whose behaviour the task changes goes
   in its `files:`.
3. **Plan the diff** with `skills/implementation-planner/SKILL.md`: files, the seam
   the tests observe from, risks, rollback. Then run `loop plan-check --plan <file>`
   on that plan. Anything it reports - a file, contract or behaviour the spec and task
   never mention - becomes a doubt with a recommended default before you edit.
4. **Frontend work:** run `loop auto-skills --write`, read `plan/AUTO_SKILLS.md`, and
   use only layers marked `available`.
5. **Implement the smallest change** that satisfies the task's `acceptance` list.
   Match surrounding conventions; no drive-by refactors (`AGENTS.md` #9). Stay inside
   the task's `max_files` / `max_loc` when the compiler set them.
6. **Write the tests with the code**, at the seam the plan named, one per acceptance
   line. `loop tests impacted` lists existing tests that cover the files you changed.
7. **Run `loop test`.** It records the result against the current source. A red run
   is information: fix the code, never the existing test - unless the request changes
   what that test checks; then update it and list it in the report (`AGENTS.md` #10).
8. **Set the task `review`** when the code is complete. Do not set `done` by hand -
   `loop verify done <task>` does that in `converge`, citing the green run.

## Gate check

Blocked until the relevant gate passes: production features, sensitive or regulated
data, external integrations, an unanswered `error` finding from the parent product.
Reversible synthetic scaffolding is allowed when the doubts are recorded.

## Continue automatically

- **Task `review`, run recorded** -> recompute the phase and continue in this turn:
  `test` when the run is not green for the current source, `converge` when it is.
- **A blocking question has no answer you can derive** -> Stop Condition. Name it and
  what you need (`docs/CONTINUATION.md`).

## Output

Task built, files changed, tests added, the `loop test` record id and its result, and
the next phase.
