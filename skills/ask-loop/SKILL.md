---
name: ask-loop
description: "Answer a question about the existing plan or build with citations, read-only: why did we, how does it work, what is built."
metadata:
  origin: "Loop Engineer; adapted from pstack how, why, teach and the investigation playbook (MIT, Lauren Tan) and gbrain idea-lineage, query, retrieval-reflex and correction-pipeline (MIT, Garry Tan)"
---

# Ask Loop

Inherits `docs/SKILL_CONTRACT.md`.

`/status` gives a fixed snapshot, `/session-recall` searches past sessions and `/revise-plan`
changes the plan; none answers a question about what exists now.

`/ask-loop` is that entry point. It is the exact mirror of `/revise-plan`:

- `/revise-plan` = **talk to change** - one statement, routed to the right file, written.
- `/ask-loop` = **talk to understand** - one question, answered from the right file(s), read.

Its only job is: load full context, answer the question, cite the source, change nothing.

## Failure modes

### Stop conditions

- The question is actually a change request - answer, then hand off, do not edit.
- The answer requires sensitive/regulated data that a gate hasn't cleared - say so, don't
  surface it.
- The question is a net-new feature request - route to `/feature-new`.
## Required Reads

The whole plan surface, always - no progressive disclosure - plus build artifacts, and the
product source when the question is implementation-level.

Plan surface:

1. `plan/main_plan.md`, `plan/main_plan/`
2. Every `plan/step_*.md`
3. If platform scale: `plan/PRODUCT_MAP.md`, `plan/ULTRAPLAN_STATUS.md`, root-owned `plan/steps/*/`, and every scope-owned `plan/products/*/` pack plus its `steps/` and `features/`
4. `.loop/active-feature.json` -> active feature's Spec section, the Clarifications section, the Plan section, the Tasks section
5. What is open (`loop entry --open`), and each entry the question is about: find it by its
   words (`loop entry --find "<words>"`), then `loop entry <ID>`

Build surface:

1. Where the work stands (the manifest's `## Progress`; `HANDOFF.md` and `CURRENT_STATE.md` in an older workspace), `plan/PROD-GAP.md`
2. `DEPLOYMENT_PLAN.md`
3. `docs/` (PRD, acceptance criteria, test plan, architecture notes, and any generated docs)

Answering on partial context is the failure this command exists to prevent.

## Loop

```text
READ FULL PLAN + BUILD CONTEXT -> PARSE QUESTION -> ANSWER FROM PLAN/DOCS
-> ESCALATE TO PRODUCT CODE IF NEEDED -> ROUTE BY INTENT (answer / handoff / flag drift)
-> CITE EVERY CLAIM
```

1. `loop session-start --command /ask-loop --text "<user question>"`.
2. Read everything in **Required Reads**.
3. Parse the question. If it's genuinely ambiguous about *what* is being asked (not just
   where the answer lives), ask one direct clarifying question - otherwise answer.
4. Answer from plan/docs, in the mode `skills/ask-loop/answer-modes.md` picks (how, why from
   git history, explain, investigation, lineage). Escalate to product code when the question
   is implementation-level and plan/docs can't fully answer.
5. Route by intent (table above): plain answer, or answer-plus-handoff for change requests,
   undecided items, drift, or net-new scope.
6. Attach citations to every claim.
7. `loop session-end --command /ask-loop` (read-only closeout - no memory/plan writes beyond
   the lifecycle log unless the user asked for a saved answer file).

### Command

`/ask-loop <free-form question>`, or plain language once `plan/main_plan.md` is past
`Status: INITIALIZED` - any question about the existing product rather than a request to
change it. The frontmatter description carries the trigger phrases.

### Reading the product code (escalation, when needed)

For implementation-level questions ("how does auth work?", "where is the retry logic?",
"does this endpoint validate tenant?"), the plan/docs layer may be stale or silent. When it
cannot fully answer:

1. First answer from plan/docs if they cover it, and say so.
2. If they do not, **read the actual product source code** (locate the product repo via
   `plan/main_plan.md` -> product repo strategy and `CURRENT_STATE.md`), and answer from
   what is actually built.
3. Prefer the built code as the source of truth for "how it works *now*"; prefer plan/docs
   for "why it was decided / what it's supposed to do."
4. If code and plan/docs disagree, that is **drift** - report both and flag it (see routing).

Reading code is still read-only. Never patch code from this command.

### Answer routing (by intent, not just topic)

| The user's question is really... | Do |
|---|---|
| A genuine question about the plan/build | Answer it, with citations. |
| A disguised change request ("shouldn't the target user be X?") | Answer what it currently is, then offer `/revise-plan` to change it. Do not change it yourself. |
| Asking something the plan never decided | Say so, cite the `DOUBTS.md` entry if one exists, offer `/revise-plan` or `/plan-loop`. |
| "Are we ready to build?" | Summarize the open items, then point at `/resolve-doubts` for a go/no-go. |
| Answerable only from code, plan/docs silent | Read code, answer, note the plan/docs gap. |
| Revealing drift (plan says X, code says Y) | Report and cite both sides, recommend `/sync-loop-state` (state) or `/feature-converge` (spec-vs-build). Never reconcile silently. |
| Net-new scope ("can we add Z?") | Answer feasibility, then point at `/feature-new` - not a question about the existing plan. |

### Citations

Every substantive claim in the answer names its source, e.g.
`(plan/step_02_billing.md -> Architecture)`, `(DECISIONS.md -> D-014)`, or
`(src/auth/session.ts:42)`. This keeps answers auditable and consistent with the OS's
evidence-first rule. If a claim has no source in context, say so explicitly rather than
inventing one. Never claim "all done", or any count ("every task", "three agents"), from
session memory alone: read the owning file (`TASKS.yml`, `GATES.yml`) now and cite it.

### Scope boundary

- **Read-only, non-negotiable.** No edits to plan, spec, decision, doubt, gate, task,
  or code files. The only writes are the session lifecycle log and, on request, a
  scratch answer file. Something to change means handing off to `/revise-plan` (plan)
  or `/develop-product` (code).
- No structured Q&A interview - that is `/spec-clarify`. One question in, one answer
  out, plus at most one clarifying question.
- Decides nothing, undecided or otherwise: it reports and hands off.
- No depth on production readiness - that is `/prod-gap`. For a quick "am I ready?" it
  may summarize `plan/PROD-GAP.md` and point there.

## Output

1. The answer, in plain language
2. Citations for each claim (file -> section, or code path:line)
3. Any drift or undecided item surfaced while answering
4. Suggested next command if the question implies an action (`/revise-plan`,
   `/develop-product`, `/feature-new`, `/sync-loop-state`, `/feature-converge`) - otherwise none
