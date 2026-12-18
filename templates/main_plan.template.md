# Main Plan - {{PRODUCT_NAME}}

> Budget: <= 60 lines for a new plan. Single source for the product, its stack and its
> deployment: only what every planning session needs. Strategy sections (market, customers,
> pricing, go-to-market) go in `plan/main_plan/<nn-slug>.md`, read on demand. Step/feature
> files and `CONTEXT.md` link here - never copy from here. See `docs/shared/concise-output.md`.

Status: **INITIALIZED**

## Product

- **Name:** {{PRODUCT_NAME}}
- **One-line description:** {{ONE_LINE_DESCRIPTION}}
- **Target user:** {{TARGET_USER}}
- **Buyer / decision-maker:** {{BUYER}}
- **Problem:** {{PROBLEM}}
- **First product step:** {{FIRST_STEP}}
- **Constraints:** {{CONSTRAINTS}}
- **Sensitive data / compliance:** {{SENSITIVE_DATA}}
- **Preferred stack:** {{PREFERRED_STACK}}

## Tech Stack

Finalized during the grill phase of `/plan-loop`. No layer has a silent default; an
undecided layer is an open doubt with a stated fallback, not a build-time guess.

| Layer | Choice |
|-------|--------|
| Language + runtime | TBD |
| Backend framework | TBD |
| Frontend | TBD |
| Datastore | TBD |
| Data access / migrations | TBD |
| Auth | TBD |
| Background work | TBD |
| File / object storage | TBD |
| Package / build | TBD |
| Test runners | TBD |

## Deployment & Infrastructure

Captured during `/plan-loop`. Reused by `/deployment-plan` unless the user changes it.

| Item | Choice |
|------|--------|
| Cloud provider | {{CLOUD_PROVIDER}} |
| Cloud strategy | {{CLOUD_STRATEGY}} |
| Primary region(s) | {{REGIONS}} |
| Compute model | {{COMPUTE_MODEL}} |
| Database hosting | {{DATABASE_HOSTING}} |
| LLM provider | {{LLM_PROVIDER}} |
| LLM model(s) | {{LLM_MODELS}} |
| Embedding provider/model | {{EMBEDDING_MODEL}} |
| Agent runtime | {{AGENT_RUNTIME}} |
| CI/CD platform | {{CICD_PLATFORM}} |
| Secrets management | {{SECRETS_MANAGEMENT}} |

## Product Thesis

{{PRODUCT_THESIS}}

## Read on demand (`plan/main_plan/`)

- None yet. One line for each strategy section held there.

## Step Plan Index

| Step | File | Status |
|------|------|--------|
| 01 | `plan/step_01_{{STEP_SLUG}}.md` | Planning |

## Plan scale

| Field | Value |
|-------|-------|
| Scale | `convenient` or `platform` - see `plan/PLAN_SCALE.md` |
| Platform map | `plan/PRODUCT_MAP.md` when scale is platform |
| Ultraplan tracker | `plan/ULTRAPLAN_STATUS.md` when scale is platform |

Run `loop plan-loop scale -- --write` after capturing the user's idea.

## Operating Principles

- Evidence before major product decisions.
- Ask hard questions before building.
- Build the smallest useful first step.
- Keep reusable logic out of product-specific files.
- Treat sensitive data carefully and define gates before using it.

## Current Product State

| Area | State |
|------|-------|
| Product | {{PRODUCT_NAME}} |
| Product repo | {{PRODUCT_REPO_STRATEGY}} |
| Customer/user evidence | {{EVIDENCE_STATUS}} |
| Sensitive data policy | {{SENSITIVE_DATA_POLICY}} |
| Next command | `/plan-loop` |

## Open Questions

Questions you can state are doubts: `loop doubts list` prints them.

## Not yet specified

Decisions you can see coming but cannot yet phrase as a question. The test is whether you can
**state** it precisely now, not whether you can answer it - sharp enough to state means it
is a doubt instead (`loop doubts add`). Write each as loosely as the view allows.

Fog is meant to clear. A patch that sits unchanged is either a question you can now state
(`loop fog promote <n>`) or work you have quietly decided not to do - move that below.

- TBD

## Out of scope

Work ruled beyond this plan. Scope, not sharpness, lands an item here, and it never
graduates: it returns only if the plan's destination is redrawn, and then as a fresh
decision. Recording the deliberate no is as valuable as recording the yes.

- TBD

## Tooling References

See `tools/registry.md`.
