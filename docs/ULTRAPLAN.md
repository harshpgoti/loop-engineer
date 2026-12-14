# Ultraplan - Platform-Scale Planning

When a user's idea is a **full platform** (multiple sub-products, AI agents, or major modules), Loop Engineer handles it **automatically**. The user only types their idea.

## User command (all you need)

```text
/plan-loop A platform with support triage agent, admin portal, and billing API
```

Or in chat:

```text
/plan-loop <full product idea>
/loop-engine <full product idea>
```

The agent runs:

```bash
loop session-start --command /plan-loop --text "<idea>"  # internal agent runtime
```

## What runs automatically

1. When a new idea starts a plan, Loop saves the idea in `plan/IDEA.md` and its scale
   in `plan/PLAN_SCALE.md`. The `## Plan bootstrap` section of `plan/SESSION_MANIFEST.md`
   shows the scale and next step when available.
2. For a platform, Loop uses the existing `plan/PRODUCT_MAP.md` or extracts modules
   from the idea. If the modules are unclear, the agent proposes the map first.
3. A platform with a map gets a progress report in `plan/ULTRAPLAN_STATUS.md`.
   The agent completes **one step per session**.

## Per-step ultraplan pack

Each root step has a short index at `plan/step_NN_slug.md` and one document at
`plan/steps/NN-slug.md`. Its sections cover Overview, Requirements, Architecture,
Data model, Integrations, Risks, Acceptance and, for agents, Agents.

Each sub-product owns its pack under `plan/products/<slug>/`. When Loop has combined
that pack, edit the sections in `overview.md`. Older workspaces with separate files
remain readable. Follow the path returned by `loop plan-loop ultraplan next`.

## Workflow

```text
User: /plan-loop <idea>  OR  /loop-engine <idea>
  → Plan bootstrap in SESSION_MANIFEST.md
  → [platform] ultraplan one step → feature spec → task-compiler
  → [convenient] standard step + feature spec
  → /develop-product
```

## When a step becomes its own sub-product

A `PRODUCT_MAP.md` row can stay a plain module planned here, or become a **scope** with
its own plan folder, tasks and gates once it is big enough to be planned and built on its
own:

```bash
loop scope new auth --name "Auth and Identity" --map-id 01 --code-dir services/auth
```

The row stays the platform-level contract; the scope owns its PRD, tasks and gates. Its
code can live anywhere - a folder here, or another repo - but its plan stays in this
workspace, so one sub-product can depend on another directly.

See [`docs/SCOPES.md`](docs/SCOPES.md).

## Agent-only advanced CLI

Not for users - debugging or recovery only:

```bash
# Internal runtime reference for skill authors and maintainers:
loop plan-loop scale -- --write --text "..."
loop plan-loop decompose
loop plan-loop ultraplan next
loop plan-loop ultraplan next --step "19"  # explicit existing step
```

## Skills

- `skills/plan-loop/phases/ultraplan.md`
- Wired in `skills/plan-loop/SKILL.md` and `skills/loop-engine/SKILL.md`
