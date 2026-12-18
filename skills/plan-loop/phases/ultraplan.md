# Phase: Ultraplan

> Loaded by `skills/plan-loop/SKILL.md` when `PHASE: ultraplan`, or when the user types `/ultraplan-loop`.
> Deep per-step planning for **platform-scale** products (multiple sub-products / AI agents).

## Purpose

When the user's idea is **platform-scale** (multiple sub-products, agents, or major modules), each module becomes one step - but planning must go **deep**, not shallow TBD step files.

## When to use

| Scale | Harness |
|-------|---------|
| `convenient` | Standard `plan/step_XX.md` + feature spec - skip ultraplan |
| `platform` | `plan/PRODUCT_MAP.md` and one pack per active row |

Session start records the scale of a new idea in `plan/PLAN_SCALE.md`.

## Read First

1. `plan/SESSION_MANIFEST.md`, including `## Plan bootstrap` when present
2. `plan/PLAN_SCALE.md`
3. `plan/PRODUCT_MAP.md` when present
4. `plan/ULTRAPLAN_STATUS.md` for a platform with a map
5. Active step index `plan/step_XX_*.md`
6. The `Folder:` printed by `loop plan-loop ultraplan next --step ...`
7. `plan/main_plan.md`, the strategy section in `plan/main_plan/` the step rests on, and
   what is open (`loop entry --open`)

## Auto-bootstrap (default)

For a new idea, the router already captured `plan/IDEA.md` and selected a scale.
If the platform lacks a module map, propose rows in `plan/PRODUCT_MAP.md` and run
`loop plan-loop decompose` once the map is ready.

## Deep-plan one step (one session)

1. If the user named a step, run `loop plan-loop ultraplan next --step "<id or title>"`.
   Otherwise run `loop plan-loop ultraplan next` to pick the next incomplete root step.
2. Follow the path printed as `Folder:`. A root step uses `plan/steps/NN-slug.md`.
   A sub-product uses `plan/products/<slug>/`. Edit its `overview.md` if the pack
   has been combined. For older split packs, edit the existing files in place.
3. Fill the ultraplan artifacts in that folder - **core 3 always, extended 5
   only on signal** (single-source rule: link the step index and spec, never
   copy them):
   - Cover the step's role and metrics in Overview, numbered requirements and
     non-functional requirements in Requirements, and components, boundaries and
     ADRs in Architecture.
   - Record schema changes in Data model, contracts in Integrations, material
     risks in Risks and testable criteria in Acceptance. Link to shared criteria
     in the spec. Complete Agents for type `agent`.

   A combined pack holds the artifacts as the existing sections of one document: fill
   those, keep each to 60 lines or less, and link to the step index, spec and decisions
   by path or ID.
4. When the owner is a sub-product, decompose its build into authored step indexes and
   deep packs under `plan/products/<slug>/steps/`. Create its feature workflow under
   `plan/products/<slug>/features/`. Never recreate the sub-product pack under root
   `plan/steps/`.
5. Run `loop plan-loop ultraplan status` to refresh the tracker for the map.
6. For the **active** step only, continue from `loop feature new` through
   `spec-clarify`, `spec-checklist` and `task-compiler`.

Do **not** shallow-fill all steps in one session - ultraplan one step at a time with council + evidence.

## Quality gate (per step)

Before marking a step ultraplan-complete:

- [ ] No more than 2 `TBD` tokens across the pack
- [ ] PRD has numbered requirements
- [ ] Architecture names components and boundaries
- [ ] Agents section complete if type is `agent`
- [ ] Acceptance checklist filled
- [ ] Product council consulted for major boundaries (`council` phase)
- [ ] Evidence logged for non-obvious claims

## Output

- Updated ultraplan pack for one step
- `plan/ULTRAPLAN_STATUS.md` refreshed
- Next step id or "all complete"
- Handoff: ultraplan next step OR feature spec for completed step

## Wiring

- **`/plan-loop`:** After scale detect - branch here for platform scale
- **`/loop-engine`:** Routes here when `PLAN_SCALE.md` is platform and ultraplan incomplete

## Continue automatically

When the active step's pack is complete: create its feature spec
(`loop feature new "<title>" --step plan/step_NN_*.md`), then load
`phases/spec-clarify.md` and continue to the planning terminus for that step.
Do not stop and ask the user to run the next command.

**Deliberate boundary:** fully plan **one step per session**. Ultraplan packs are
context-heavy, so finish that step through spec clarification, checklist, doubt
resolution and task compilation; then report progress (`plan/ULTRAPLAN_STATUS.md`)
rather than starting another step's pack. Run `/session-start` and continue the next
step in a fresh session. This is a context Stop Condition, not a chunking habit. See
`docs/CONTINUATION.md`.
