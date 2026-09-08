---
name: spec-checklist
description: "Validate active feature spec quality before feature-plan and tasks. Invoke when the user types /spec-checklist or asks for this workflow."
---

# spec-checklist

Inherits `docs/SKILL_CONTRACT.md`.
Validate active feature spec quality before feature-plan and tasks.

## Required Reads

1. `skills/plan-loop/phases/spec-checklist.md`
2. Active feature `spec.md`, `clarifications.md`, `spec-checklist.md`

## Wired From

- `/plan-loop` after `/spec-clarify`, before `feature-plan.md` and task-compiler

## Continuation

Terminus: **tasks compiled + go/no-go for build.**

- Verdict **Ready** → continue into `resolve-doubts` (if `DOUBTS.md` has open
  items) then `task-compiler`.
- Verdict **Needs clarify** → loop back into `spec-clarify` yourself, resolve the
  listed blockers, then re-run this checklist. This is a loop-back, **not** a stop:
  do not hand it to the user.

Do not compile tasks while the verdict is Needs clarify. See `docs/CONTINUATION.md`.

## Failure modes

### Stop conditions

- A blocker needs an answer only the user has - ask it directly.
- Repeated clarify↔checklist cycles with no progress - report what is unresolvable.
## Output

Updated `spec-checklist.md` with ready/blocked verdict, plus the downstream results
(doubts cleared, tasks compiled) - or the Stop Condition and what it needs.

## Loop

1. READ the active feature's `spec.md`
2. RUN each checklist item from `phases/spec-checklist.md`
3. RECORD pass/fail per item
4. EMIT the pass/fail decision; halt if any HIGH or CRITICAL item fails

## Prompt defense

See `skills/safeguard/SKILL.md` (single copy - do not paste here).
