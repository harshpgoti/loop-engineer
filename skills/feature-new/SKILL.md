---
name: feature-new
description: "Create a numbered feature document and make it the active feature."
---

# feature-new

Inherits `docs/SKILL_CONTRACT.md`.
Create a numbered feature document and set it as the active feature.

## Required Reads

1. `skills/feature-workflow/SKILL.md`
2. `plan/main_plan.md`
3. Active `plan/step_*.md` (if any)

### Wired From

- `/plan-loop` step 14-15 (after step plan, before task-compiler)
- `/loop-engine` when entering planning for a new module

## Continuation

Terminus: **tasks compiled + go/no-go for build.** Creating the document is the
start of the work, not the end - cascade through spec-clarify → spec-checklist →
resolve-doubts → task-compiler. See `docs/CONTINUATION.md`.

## Failure modes

### Stop conditions

- The spec needs product input only the user has - ask the question directly.
## Output

- `plan/features/NNN-slug.md`
- `.loop/active-feature.json`
- Downstream results of the cascade (clarifications, checklist verdict, tasks) -
  or the Stop Condition that halted it

## Loop

1. Read the step plan and infer the title from it or the request.
2. Run `loop feature new` with the related step file. The command sets the active
   pointer and creates one document with Spec and Tasks sections.
3. Fill `spec.md` from PRD / step plan content - do not duplicate entire step plan; link and summarize.
4. **Continue into `/spec-clarify` yourself** - then `/spec-checklist` → resolve-doubts → task-compiler. Do not stop here and list those as steps for the user.

A one-document feature (`plan/features/NNN-slug.md`) keeps `spec.md`, `clarifications.md`, `spec-checklist.md` and `tasks.md` as its Spec, Clarifications, Spec checklist and Tasks sections. Add a section only when it has content.

### Script

```bash
loop feature new "<title>" --step plan/step_XX_<name>.md
loop feature list
```
