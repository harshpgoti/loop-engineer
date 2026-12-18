# Feature Workflow

Built-in spec-driven development for one feature at a time. This is Loop Engineer's own workflow - not a vendored external CLI.

The slash commands are the public interface. Any `loop` shell operations below are
internal implementation references for coding agents and maintainers.

## When to use

- **`/plan-loop`:** After a step plan exists, create the active feature spec.
- **`/develop-product`:** Implement from active feature’s Tasks section.
- **Closeout:** Drift check via `/feature-converge` (auto on `loop session-end` for develop-product).

## Layout

New features use one document at `plan/features/001-auth-login.md` with
`## Spec` and `## Tasks` sections. Add `## Clarifications`, `## Spec checklist`,
`## Plan` and `## Research` when needed. Keep the active pointer in
`.loop/active-feature.json`. Older folders remain readable. A merged document
takes precedence over a sibling folder, which may hold contracts.
Report drift inline and record outstanding work with `loop write task`.

## Commands

| Command | Script |
|---------|--------|
| `/feature-new` | `loop feature new "<title>" --step plan/step_XX.md` |
| `/spec-clarify` | agent skill - updates the Clarifications section |
| `/spec-checklist` | agent skill - validates spec before feature-plan |
| `/feature-converge` | `loop feature converge` |

## Flow

```text
/plan-loop → step plan → /feature-new → Spec
     → /spec-clarify → /spec-checklist → Plan
     → task-compiler → Tasks + TASKS.yml
/develop-product → implement tasks → /feature-converge → session-end
```

## No duplication

| Source | Role |
|------|------|
| `plan/main_plan.md` | Product strategy |
| `plan/step_XX.md` | Module/phase plan |
| the Spec section | One buildable feature slice |
| the Tasks section | Human-readable tasks for the feature |
| `TASKS.yml` | Machine record - the same task ids, written with `loop write task` |

Do not copy entire step plans into the Spec section. Link and summarize.

## Session wiring

- `loop session-start` names the active feature's files in the session manifest it prints.
- `frontend_skill_router.py` reads active feature spec for auto-skills.
- `loop session-end` runs feature converge when command is `/develop-product`.

## Principles

Product engineering principles live in `memories/SOUL.md` (constitution-style). Feature specs must align with SOUL boundaries.
