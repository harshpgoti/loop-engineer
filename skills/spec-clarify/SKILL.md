---
name: spec-clarify
description: "Turn the active feature spec's open questions into answered clarifications, asking only what blocks."
---

# spec-clarify

Inherits `docs/SKILL_CONTRACT.md`.
Structured clarification for the active feature spec.

## Required Reads

1. `skills/plan-loop/phases/spec-clarify.md`
2. Active feature’s Spec section, the Clarifications section
3. `loop doubts list`, and the decisions the spec cites (`loop entry <ID>`)

### Wired From

- `/plan-loop` after feature spec draft, before spec-checklist
- `/develop-product` when blocked on ambiguous requirements

## Continuation

Terminus: **tasks compiled + go/no-go for build.** After clarifying, continue
automatically into `spec-checklist` → `resolve-doubts` (if open doubts) →
`task-compiler`. Do not stop and tell the user to run those - see
`docs/CONTINUATION.md`.

## Failure modes

### Stop conditions

- A blocking question only the user can answer - ask it, report what you need.
- A strategic pivot - route to `skills/plan-loop/phases/council.md`.
- Sensitive/regulated data before `G-SENSITIVE-DATA` passes.
## Output

Updated `clarifications.md` and resolved open questions in `spec.md`, plus the
downstream results (checklist verdict, doubts cleared, tasks compiled) - or the
Stop Condition that halted the cascade and what it needs.

A one-document feature (`plan/features/NNN-slug.md`) keeps `spec.md`, `clarifications.md`, `spec-checklist.md` and `tasks.md` as its Spec, Clarifications, Spec checklist and Tasks sections.

## Loop

1. READ the active feature's Spec section
2. RUN each clarifier from `phases/spec-clarify.md`
3. WRITE the answers into the spec
4. EMIT a `## Clarifications` block in the spec
