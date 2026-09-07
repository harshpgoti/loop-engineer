# Phase: Ultraplan

> Loaded by `skills/plan-loop/SKILL.md` when `PHASE: ultraplan`, or when the user types `/ultraplan-loop`.
> Deep per-step planning for **platform-scale** products (multiple sub-products / AI agents).

## Purpose

When the user's idea is **platform-scale** (multiple sub-products, agents, or major modules), each module becomes one step - but planning must go **deep**, not shallow TBD step files.

## When to use

| Scale | Harness |
|-------|---------|
| `convenient` | Standard `plan/step_XX.md` + feature spec - skip ultraplan |
| `platform` | `PRODUCT_MAP.md` + canonical owner folder per row |

Detect scale: automatic via `loop plan-loop "<idea>"` → `plan/PLAN_SCALE.md`.

## Read First

1. `plan/PLAN_BOOTSTRAP.md`
2. `plan/PLAN_SCALE.md`
3. `plan/PRODUCT_MAP.md`
4. `plan/ULTRAPLAN_STATUS.md`
5. Active step index `plan/step_XX_*.md`
6. The `Folder:` printed by `loop plan-loop ultraplan next --step ...`
7. `plan/main_plan.md`, `EVIDENCE_LOG.md`, `DOUBTS.md`

## Auto-bootstrap (default)

User says `/plan-loop <idea>` or `/loop-engine <idea>`. Agent runs `loop session-start --text "<idea>"` or `loop plan-loop "<idea>"`. Read `plan/PLAN_BOOTSTRAP.md` first.

When the user's message contains a product idea, bootstrap already ran. Verify `plan/PLAN_BOOTSTRAP.md`. If platform and modules missing from bootstrap, propose rows in `PRODUCT_MAP.md` and re-run `loop plan-loop "<idea>"`.

## Deep-plan one step (one session)

1. If the user named a step, run `loop plan-loop ultraplan next --step "<id or title>"`;
   otherwise run `loop plan-loop ultraplan next` to pick the next incomplete root-owned step.
2. Use the printed `Folder:` as the only write target. For a scope-owned sub-product it
   is `plan/products/<slug>/`; for root-owned work it is `plan/steps/NN-slug/`.
3. Fill the ultraplan artifacts in that folder - **core 3 always, extended 5
   only on signal** (single-source rule: link the step index and spec, never
   copy them):
   - Core (every step): `overview.md` (role in platform, metrics, <= 60 lines),
     `prd.md` (numbered requirements + NFRs), `architecture.md` (components,
     boundaries, ADRs by id).
   - Extended (only when the step signals need them): `data-model.md` (new
     schema/migration), `integrations.md` (new vendor/contract),
     `agents.md` (required for type `agent`, else N/A), `risks.md` (new
     material risk), `acceptance.md` (only if acceptance differs from the
     feature spec - otherwise link `spec.md`).
   - Each file <= 60 lines. Facts already in `plan/main_plan.md`, the step
     index, or `spec.md` are linked (`D-xxx`, `FR-x`), not restated.
4. When the owner is a sub-product, decompose its build into authored step indexes and
   deep packs under `plan/products/<slug>/steps/`; create its feature workflow under
   `plan/products/<slug>/features/`. Never recreate the sub-product pack under root
   `plan/steps/`.
5. Run `loop plan-loop ultraplan status` - refresh tracker.
6. Repeat until all steps complete.
7. For the **active** step only: `loop feature new` → `spec-clarify` → `spec-checklist` → `task-compiler`.

Do **not** shallow-fill all steps in one session - ultraplan one step at a time with council + evidence.

## Quality gate (per step)

Before marking a step ultraplan-complete:

- [ ] No more than 2 `TBD` tokens across the pack
- [ ] PRD has numbered requirements
- [ ] Architecture names components and boundaries
- [ ] Agents doc complete if type is `agent`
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
