# Main Plan

Status: **UNINITIALIZED**

This file will become the product-specific master plan for whoever downloads this loop OS.

Reusable loop mechanics live in `skills/`, `commands/`, and adapter files. Product-specific planning belongs here and in `plan/`.

## First-Run Rule

When `/plan-loop` runs and this file is still uninitialized, the agent must:

1. Ask the user for product name, target user, problem, first step, constraints, desired build stack, and deployment targets (cloud provider, single vs multi-cloud, LLM provider/model).
2. If the user is unavailable, record each question with `loop doubts add`.
3. Replace this template with the user's product plan: only what every planning session needs.
   Strategy sections (market, customers, pricing, go-to-market) go in
   `plan/main_plan/<nn-slug>.md`, read on demand.
4. Use `templates/main_plan.template.md` and `templates/step_plan.template.md` as structure.
5. Create `plan/step_01_<slug>.md`.
6. Capture deployment choices in `plan/main_plan.md` and with `loop record decision`.
7. Write tasks and gates with `loop write`, then run `loop record handoff` and `loop record memory`.

## Product

- **Name:** TBD
- **One-line description:** TBD
- **Target user:** TBD
- **Buyer / decision-maker:** TBD
- **Problem:** TBD
- **First product step:** TBD
- **Constraints:** TBD
- **Sensitive data / compliance:** TBD
- **Preferred stack:** TBD

## Deployment & Infrastructure

| Item | Choice |
|------|--------|
| Cloud provider | TBD |
| Cloud strategy | TBD |
| Primary region(s) | TBD |
| Compute model | TBD |
| Database hosting | TBD |
| LLM provider | TBD |
| LLM model(s) | TBD |
| Embedding provider/model | TBD |
| Agent runtime | TBD |
| CI/CD platform | TBD |
| Secrets management | TBD |

## Product Thesis

TBD.

## Step Plan Index

No product steps created yet. First `/plan-loop` should create:

```text
plan/step_01_<slug>.md
```

## Operating Principles

- Evidence before major product decisions.
- Ask hard questions before building.
- Build the smallest useful first step.
- Keep product-specific data out of reusable `skills/` and `commands/`.
- Treat sensitive data carefully and define compliance gates before using it.
- Human approval for risky external actions unless the product plan explicitly allows otherwise.

## Planning Workflow

When `/plan-loop` runs:

1. Update this file for the product, `plan/main_plan/` for strategy.
2. Create/update `plan/step_XX_<module>.md` for module-level detail.
3. Record evidence and decisions with `loop record`, questions with `loop doubts add`.
4. Write tasks and gates with `loop write`.
5. Select tools from `tools/registry.md` only when useful.

## Current Product State

| Area | State |
|------|-------|
| Product | Uninitialized |
| Product repo | TBD |
| Customer/user evidence | None |
| Sensitive data policy | TBD |
| Next command | `/plan-loop` |

## Development Workflow

When `/develop-product` runs:

1. Read the active task on the page `loop session-start` prints: the task, its gate and the doubts that block it.
2. Build only the next safe task, from its step file in `plan/`.
3. Validate with QA/security/compliance skills.
4. Close it with `loop verify done <ID>`, then `loop record handoff`.

## Open Questions

`loop doubts list` prints them.

## Tooling References

See `tools/registry.md`.
