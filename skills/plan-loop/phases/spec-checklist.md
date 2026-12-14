# Phase: Spec Checklist

> Loaded by `skills/plan-loop/SKILL.md` when `PHASE: spec-checklist`, or when the user types `/spec-checklist`.

## Purpose

Quality gate on the active feature spec - completeness, testability, alignment with product plan.

## Read First

1. `skills/feature-workflow/SKILL.md`
2. Active feature’s Spec section, the Clarifications section
3. `plan/main_plan.md`, active `plan/step_*.md`
4. `templates/feature_spec_checklist.template.md`

## Steps

1. Use the template as a guide. Write results into the active feature's Spec checklist section.
2. Use level-three headings inside the section. Mark pass or fail with brief notes and check exactly one verdict.
3. Flag duplicates vs step plan or `plan/main_plan.md`.
4. If **Needs clarify**, stop and go back to the `spec-clarify` phase.
5. If **Ready for feature-plan**, proceed to the Plan section and the `task-compiler` phase.

## Output

- Updated the Spec checklist section with verdict
- Blockers list (if not ready)

## Continue automatically

- **Verdict Ready** → continue into `resolve-doubts` (if `DOUBTS.md` has open
  items) then `phases/task-compiler.md`. Terminus: **tasks compiled + go/no-go**.
- **Verdict Needs clarify** → go back into `phases/spec-clarify.md` and resolve the
  listed blockers, then re-run this checklist. Do not hand the loop back to the
  user mid-cycle.

Do not stop and tell the user to run the next command. See `docs/CONTINUATION.md`.
