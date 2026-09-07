---
name: feature-new
description: "Create a numbered feature spec folder and set it as the active feature. Invoke when the user types /feature-new or asks for this workflow."
---

# feature-new

Inherits `docs/SKILL_CONTRACT.md`.
Create a numbered feature spec folder and set it as the active feature.

## How To Interpret

If the user says `/feature-new`, `feature new`, or planning needs a buildable feature slice, execute this file.

## Required Reads

1. `skills/feature-workflow/SKILL.md`
2. `plan/main_plan.md`
3. Active `plan/step_*.md` (if any)

## Script

```bash
loop feature new "<title>" --step plan/step_XX_<name>.md
loop feature list
```

## Steps

1. Infer title from current step plan or user message.
2. Run `loop feature new` with `--step` pointing at the related step file.
3. Fill `spec.md` from PRD / step plan content - do not duplicate entire step plan; link and summarize.
4. **Continue into `/spec-clarify` yourself** - then `/spec-checklist` → resolve-doubts → task-compiler. Do not stop here and list those as steps for the user.

## Wired From

- `/plan-loop` step 14-15 (after step plan, before task-compiler)
- `/loop-engine` when entering planning for a new module

## Continuation

Terminus: **tasks compiled + go/no-go for build.** Creating the folder is the
start of the work, not the end - cascade through spec-clarify → spec-checklist →
resolve-doubts → task-compiler. See `docs/CONTINUATION.md`.

## Stop Conditions

- The spec needs product input only the user has - ask the question directly.

## Output

- `plan/features/NNN-slug/`
- `.loop/active-feature.json`
- Downstream results of the cascade (clarifications, checklist verdict, tasks) -
  or the Stop Condition that halted it

## Loop

1. READ the step plan the new feature belongs to
2. CREATE `plan/features/NNN-<slug>/` with `spec.md`, `feature-plan.md`, `tasks.md`
3. POPULATE the spec from the step plan
4. WRITE the active-feature pointer `.loop/active-feature.json`
