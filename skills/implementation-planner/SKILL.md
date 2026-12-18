---
name: implementation-planner
description: "Plans implementation like a senior engineer before coding: reads the active task, identifies files/modules, risks, tests, rollout, and rollback. Use inside /develop-product before editing code."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack architect, the feature playbook and principle-foundational-thinking, redesign-from-first-principles, subtract-before-you-add, build-the-lever, make-operations-idempotent, sequence-verifiable-units and model-the-domain (MIT, Lauren Tan)"
user-invocable: false
---

# Implementation Planner

Inherits `docs/SKILL_CONTRACT.md`.

Prevent sloppy implementation by planning the smallest safe diff.

## Required Reads

- `plan/BUILD_CONTEXT.md` - the active task, its gate and its doubts; without it, `loop entry <ID>`
- active `plan/step_*.md`
- the decisions in the area being changed, by id (`loop entry <ID>`)
- `CONTEXT.md` - the repo's own names for things; use them
- `skills/codebase-design/SKILL.md` - module, interface, depth, seam, adapter
- product repo structure

### Planning Checklist

- What behavior changes?
- What files/modules are likely touched?
- **Which seam does this change sit behind, and which seam do its tests observe from?**
  Prefer an existing seam to a new one, and the highest one that reaches the behaviour. Name
  them before writing a test (`skills/tdd/SKILL.md`).
- Several work streams? Write a throughput check before committing to the plan: what
  must run first, which streams are independent, what state they share, and why one
  worker if one is best (`skills/parallel-execution-optimizer/SKILL.md`).
- If frontend motion/3D signals exist: run `python scripts/frontend_skill_router.py --write` and read `plan/AUTO_SKILLS.md`
- What data model or API contracts change?
- What tests must be added or updated?
- What security/risk checks apply?
- What docs must change?
- What rollback path exists?

## Design Checklist

Citing principles is optional.

- **Trace** every system the change touches: callers, stored data, jobs, docs.
- **Data shape first:** types and structure for the dominant path. A growing if/else
  chain or two flags kept in sync means the shape is missing.
- **One-way door:** sketch two shapes; pick the one where each piece of state has one
  owner, each task one supported way, and callers know least.
- **End state first**, then steps within `max_files` / `max_loc`. A redesign bigger
  than the task becomes a new task or a doubt.
- **Subtract first**, only inside what the change touches.
- **Sweeps get a script:** first unit by hand, prove the script on it, check every
  unit, keep the script in the diff, commit locally through `/commit` with explicit
  paths (`--path`).
- **Run it twice:** a state change converges on a rerun and after a crash anywhere.
- **Proving order:** failing test before fix, removal before reshape, baseline before
  treatment.
- **Contested design:** `skills/arena/SKILL.md`.

## Output

Before coding, write a short implementation plan:

- task id
- intended files
- the data shape, and for one-way-door work the shape rejected
- acceptance criteria
- the seams the tests observe from
- test plan
- risks
- rollback/handoff notes

Then implement only that scope.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
