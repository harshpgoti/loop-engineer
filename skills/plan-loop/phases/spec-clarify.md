# Phase: Spec Clarify

> Loaded by `skills/plan-loop/SKILL.md` when `PHASE: spec-clarify`, or when the user types `/spec-clarify`.

## Purpose

Turn open questions in the active feature’s Spec section into answered rows in the Clarifications section.

## Read First

1. `skills/feature-workflow/SKILL.md`
2. `.loop/active-feature.json`
3. Active feature’s Spec section
4. `loop doubts list`, and the decisions and evidence the spec cites (`loop entry <ID>`)
5. Related `plan/step_*.md`

## Steps

1. If no active feature, run `loop feature new "<title>"` or ask which feature to clarify.
2. List every open question from the Spec section and step plan.
3. Reuse answers from `clarifications.md`, `DOUBTS.md`, `DECISIONS.md`, manifest `## Recall` - inform the user; do not re-ask.

   A one-document feature (`plan/features/NNN-slug.md`) keeps `spec.md`, `clarifications.md`, `spec-checklist.md` and `tasks.md` as its Spec, Clarifications, Spec checklist and Tasks sections.
4. Ask only blocking unknowns, one at a time in the format of `docs/shared/choice-gate.md`,
   with a hypothesis: "Searched X. Found Y. Is Z right? Confirm, Correct or Skip." High
   confidence resolves it and tells the user (an approval is always asked); medium asks
   with the hypothesis; low asks openly. A safe, reversible default is applied without asking, and said. Record the rest
   in `DOUBTS.md`.
   - Each with `loop doubts add "<title>" "<question>" --default "<answer>"`
5. Update the Clarifications section with question / answer / source table.
6. Update open questions in the Spec section - remove resolved items. No `TBD` survives into
   the spec: each is answered, defaulted, or an open question with a doubt id.
7. Record evidence-backed answers with `loop record evidence` when needed.

## Output

- Updated the Clarifications section
- Updated the Spec section
- List of still-open questions (if any)

## Continue automatically

**Do not stop here and tell the user to run `/spec-checklist`.** Load
`phases/spec-checklist.md` and keep going: spec-checklist → resolve-doubts (if
`DOUBTS.md` has open items) → task-compiler. Terminus: **tasks compiled + go/no-go
for build**. See `docs/CONTINUATION.md`.

Stop early only on a Stop Condition - a blocking question the user must answer, a
strategic pivot (→ `phases/council.md`), or a sensitive-data boundary. When you
stop, report the unanswered question, not a command to run.

Adapted from gbrain/skills/ask-user/SKILL.md and gbrain/skills/resolve-before-asking/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
