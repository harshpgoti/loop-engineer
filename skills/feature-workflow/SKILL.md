---
name: feature-workflow
description: Routes feature spec folders under plan/features - create, clarify, checklist, compile tasks, develop, converge. Wired into /plan-loop and /develop-product.
---

# Feature Workflow

Inherits `docs/SKILL_CONTRACT.md`.

Build one feature at a time with a durable spec folder. This is Loop Engineer's built-in spec-driven path - not a vendored external tool.

## Output

- Numbered feature folder
- Active feature pointer
- No duplicate task sources - `tasks.md` is human view; `TASKS.yml` is machine sync

- `plan/features/<id>/spec.md` (clarified)
- `plan/features/<id>/feature-plan.md` (locked)
- `plan/features/<id>/tasks.md` (compiled)
- `TASKS.yml` updated
- Gate status for the feature
## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md`
2. `plan/features/<id>/spec.md` (when present)
3. `.loop/active-feature.json` (when present)
4. `TASKS.yml`, `GATES.yml`

5. `.loop/active-feature.json`
6. Active feature `spec.md`
7. `plan/main_plan.md` and related `plan/step_*.md`
## Loop

```text
DETECT active feature -> LOAD phase files -> RUN clarify -> RUN checklist -> WRITE feature-plan.md -> COMPILE tasks -> SYNC with TASKS.yml
```

### Command

| Command | When |
|---------|------|
| `/feature-new` | New buildable feature during `/plan-loop` |
| `/spec-clarify` | Resolve open questions before feature-plan |
| `/spec-checklist` | Quality gate before task compile |
| `/feature-converge` | After dev slices - drift vs spec/tasks |

### Script

```bash
loop feature new "auth login" --step plan/step_01_auth.md
loop feature list
loop feature converge
```

### Layout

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

### Wiring (required)

- **`/plan-loop`:** After step plan, run `loop feature new` (or update active feature `spec.md`).
- **`task-compiler`:** Write `tasks.md` in active feature; sync ids to `TASKS.yml`.
- **`/develop-product`:** Read active feature `tasks.md` and `feature-plan.md`.
- **`session-start`:** Manifest includes active feature artifacts.
- **`session-end`:** Run `loop feature converge` when implementation changed.

## Continuation

After `/feature-workflow`, the chain continues with `/develop-product`
to build the feature, or with `/feature-converge` to drift-check an
already-built feature. The active-feature pointer (`.loop/active-feature.json`)
is set to the just-worked feature so subsequent commands can find it.
