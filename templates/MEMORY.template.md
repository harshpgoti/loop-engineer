# Memory

What a later session must know. Agents add to it with `loop record memory --note "<one line>"`.

## Current Mental State

**Now:** Fresh loop template. Product is not initialized yet.

**Direction:** Unknown until `/plan-loop` gathers product context.

**First step:** Unknown until `/plan-loop` creates `plan/step_01_<slug>.md`.

**Current mode:** Ready for first-run `/plan-loop`.

## What We Did

- Created reusable loop command contracts:
  - `skills/plan-loop/SKILL.md`
  - `skills/develop-product/SKILL.md`
  - `skills/loop-engine/SKILL.md`
- Created canonical cross-tool skill pack in `skills/`.
- Added adapters:
  - `CURSOR.md`
  - `CLAUDE.md`
  - `CODEX.md`
  - `OPENCODE.md`
  - `GROK.md`
  - `ADAPTERS.md`
- Created `plan/main_plan.md` as an uninitialized product plan template.
- Created `plan/` for future step plans.

## What We Are Doing

- Waiting for the user to run `/plan-loop`.
- On `/plan-loop`, initialize product-specific data automatically.

## What Comes Next

1. Run `/plan-loop`.
2. Ask product initialization questions if needed.
3. Create or update `plan/main_plan.md`.
4. Create `plan/step_01_<slug>.md`.
5. Write that user's tasks and gates with `loop write`, open questions with `loop doubts add`, and the state with `loop record handoff`.

## Operating Memory Rules

- A note takes 300 characters; older ones move whole to `plan/archive/MEMORY_LOG.md`. Nobody trims this file by hand.
- Keep the undated sections true for a new agent: correct them in place.
- Do not duplicate tasks, decisions or doubts; cite the id (`loop entry <ID>` prints it).
- If uncertain, record the uncertainty with `loop doubts add` and continue only on safe, reversible work.
- Start a line with `[rule]` or `[constraint]` when its exact wording must survive: rules are never moved out or trimmed, episodes are.
