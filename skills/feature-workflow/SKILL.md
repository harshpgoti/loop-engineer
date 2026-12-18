---
name: feature-workflow
description: Routes feature documents under plan/features - create, clarify, checklist, compile tasks, develop, converge. Wired into /plan-loop and /develop-product.
disable-model-invocation: true
---

# Feature Workflow

Inherits `docs/SKILL_CONTRACT.md`.

Build one feature at a time in a single document. Use the active path from the
session manifest. Older folders remain readable. Never recreate a separate file
for a section already in the document.

## Output

- `plan/features/NNN-slug.md` holds the feature scope, plan and human-readable tasks.
- `.loop/active-feature.json` selects the active feature.
- `TASKS.yml` tracks the same task IDs and gate status.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md` and `plan/SESSION_MANIFEST.md`
2. The active feature's Spec section when present
3. The feature's tasks and gate, by id (`loop entry <ID>`), `plan/main_plan.md` and the
   related step plan

## Loop

```text
DETECT active feature -> LOAD phase files -> RUN clarify -> RUN checklist -> UPDATE Plan section -> COMPILE tasks -> `loop write task`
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

Use `## Spec` and `## Tasks`. Add `## Clarifications`, `## Spec checklist`,
`## Plan` and `## Research` as needed. Create a contracts directory only for
actual contracts. Compile tasks into the Tasks section and write the same ids with
`loop write task`. During development read the Spec, Plan and Tasks sections. At closeout use
`loop feature converge` for drift and record actionable work with `loop write task`.

## Continuation

After `/feature-workflow`, the chain continues with `/develop-product`
to build the feature, or with `/feature-converge` to drift-check an
already-built feature. The active-feature pointer (`.loop/active-feature.json`)
is set to the just-worked feature so subsequent commands can find it.
