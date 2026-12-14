# Routing table

Reference for `skills/revise-plan/SKILL.md` step 5: given one fact from the user's
correction, which file owns it. Heuristic, not exhaustive - use judgement at the
edges, and prefer correcting the fact where it already lives over appending it
somewhere new.

| The user's statement is about... | Target file(s) |
|---|---|
| Product name, one-liner, target user, buyer, problem, constraints, sensitive-data posture, preferred stack | `plan/main_plan.md` -> Product section |
| Cloud/LLM/deployment choice | `plan/main_plan.md` -> Deployment & Infrastructure, and `DEPLOYMENT_PLAN.md` if already drafted |
| Scope/requirement for one product step | the matching `plan/step_XX_<slug>.md` |
| Requirement or acceptance criterion for the active buildable feature | active feature’s Spec section (+ the Clarifications section if it was previously an open question) |
| Feature task breakdown | active feature’s Tasks section, synced into `TASKS.yml` |
| Architecture, data model, integration, or build/buy choice | the owning step file's architecture section, plus a `DECISIONS.md` entry |
| Platform-scale module/agent detail | `plan/PRODUCT_MAP.md` plus its canonical owner: `plan/products/<slug>/` for a sub-product, otherwise `plan/steps/NN-slug/` |
| Reversal of a prior committed decision | `DECISIONS.md` (mark prior entry superseded) + wherever that decision is materialized |
| Answer to an existing open question | `DOUBTS.md` (mark resolved) + `DECISIONS.md` + destination file above |
| Gate criteria itself changing (not just what satisfies it) | `GATES.yml` |
| Reform spanning steps, scopes, or deployment (a decision reversing another) | `loop plan-reconcile fanout --decision <id>` first, then every listed file: `PRODUCT_MAP.md` rows **and** its `Updated:` header, sibling step files, scope `TASKS.yml`/`GATES.yml` mirrors, `DEPLOYMENT_PLAN.md` by hand, `plan/PROD-GAP.md`; then `loop plan-reconcile retire` + `check` to 0 blockers |
| Dead planning the reform replaces (superseded decision, withdrawn row, deprecated pack) | `plan/RETIRED.md` via `loop plan-reconcile retire --id <old> --by <new> --reason "<why>"` - never leave it sitting live beside its replacement |

A single user statement may fan out to more than one file (e.g. changing the target user
touches `plan/main_plan.md` AND may resolve a `DOUBTS.md` entry AND invalidate a
`DECISIONS.md` entry). Apply all of them, not just the first match.
