---
name: agentic-engineering
description: "Run engineering work that agents carry end to end: eval-first execution, decomposition, and cost-aware model routing."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack figure-it-out and the multi-phase-plan playbook (MIT, Lauren Tan)"
user-invocable: false
---

# Agentic Engineering

Use this skill for engineering workflows where AI agents perform most implementation work and humans enforce quality and risk controls.

## Loop Engineer integration

See `docs/shared/loop-engineer-integration.md` (single copy - do not paste here).

Inherits `docs/SKILL_CONTRACT.md`.

## Operating Principles

1. Define completion criteria before execution.
2. Decompose work into agent-sized units.
3. Route model tiers by task complexity.
4. Measure with evals and regression checks.
5. Sequence the riskiest unknown first: the unit most likely to change the plan runs
   before the units that build on it.

A change of one or two files with an obvious approach skips this ceremony: plan it with
`skills/implementation-planner/SKILL.md`, build it, test it.

## Eval-First Loop

1. Define capability eval and regression eval.
2. Before any work unit, one task builds the harness and captures the baseline from the
   pre-change state, with its failure signatures, so every check reads old against new.
3. Execute implementation.
4. Re-run evals and compare deltas.

A measured goal (a score, a latency, a cost) runs each unit as a keep-or-revert
experiment: `docs/shared/keep-or-revert-loop.md`.

## Task Decomposition

Apply the 15-minute unit rule:
- each unit should be independently verifiable
- each unit should have a single dominant risk
- each unit should expose a clear done condition

## Model Routing

- Haiku: classification, boilerplate transforms, narrow edits
- Sonnet: implementation and refactors
- Opus: architecture, root-cause analysis, multi-file invariants

### Session strategy

- Continue session for closely-coupled units.
- Start fresh session after major phase transitions.
- Compact after milestone completion, not during active debugging.

## Review Focus for AI-Generated Code

Prioritize:
- invariants and edge cases
- error boundaries
- security and auth assumptions
- hidden coupling and rollout risk

Do not waste review cycles on style-only disagreements when automated format/lint already enforce style.

## Cost Discipline

Track per task:
- model
- token estimate
- retries
- wall-clock time
- success/failure

Escalate model tier only when lower tier fails with a clear reasoning gap.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
