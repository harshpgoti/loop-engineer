---
name: feature-workflow
description: Routes feature spec folders under plan/features - create, clarify, checklist, compile tasks, develop, converge. Wired into /plan-loop and /develop-product.
---

# Feature Workflow

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Build one feature at a time with a durable spec folder. This is Loop Engineer's built-in spec-driven path - not a vendored external tool.

## Layout

```text
plan/features/001-slug/
  spec.md
  clarifications.md
  feature-plan.md
  tasks.md
  research.md
  spec-checklist.md
  converge-report.md
  contracts/
.loop/active-feature.json   # pointer to active feature
```

## Commands

| Command | When |
|---------|------|
| `/feature-new` | New buildable feature during `/plan-loop` |
| `/spec-clarify` | Resolve open questions before feature-plan |
| `/spec-checklist` | Quality gate before task compile |
| `/feature-converge` | After dev slices - drift vs spec/tasks |

## Scripts

```bash
loop feature new "auth login" --step plan/step_01_auth.md
loop feature list
loop feature converge
```

## Wiring (required)

- **`/plan-loop`:** After step plan, run `loop feature new` (or update active feature `spec.md`).
- **`task-compiler`:** Write `tasks.md` in active feature; sync ids to `TASKS.yml`.
- **`/develop-product`:** Read active feature `tasks.md` and `feature-plan.md`.
- **`session-start`:** Manifest includes active feature artifacts.
- **`session-end`:** Run `loop feature converge` when implementation changed.

## Read First

1. `.loop/active-feature.json`
2. Active feature `spec.md`
3. `plan/main_plan.md` and related `plan/step_*.md`

## Output

- Numbered feature folder
- Active feature pointer
- No duplicate task sources - `tasks.md` is human view; `TASKS.yml` is machine sync

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Run the spec-driven per-feature pipeline: spec -> clarify -> checklist -> feature
plan -> task compiler. The skill is wired into the chain; this command is
for direct invocation when the user wants a focused feature pass.

## How To Interpret

If the user says `/feature-workflow`, `run the feature pipeline`, `spec the
feature`, or asks to drive a single feature through the workflow, execute
this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/feature-workflow/SKILL.md`
3. `plan/features/<id>/spec.md` (when present)
4. `.loop/active-feature.json` (when present)
5. `TASKS.yml`, `GATES.yml`

## Loop

```text
DETECT active feature -> LOAD phase files -> RUN clarify -> RUN checklist -> WRITE feature-plan.md -> COMPILE tasks -> SYNC with TASKS.yml
```

<!-- merged from the /feature-workflow command -->

### Output (invocation)

- `plan/features/<id>/spec.md` (clarified)
- `plan/features/<id>/feature-plan.md` (locked)
- `plan/features/<id>/tasks.md` (compiled)
- `TASKS.yml` updated
- Gate status for the feature

## Continuation

After `/feature-workflow`, the chain continues with `/develop-product`
to build the feature, or with `/feature-converge` to drift-check an
already-built feature. The active-feature pointer (`.loop/active-feature.json`)
is set to the just-worked feature so subsequent commands can find it.
