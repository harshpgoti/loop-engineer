---
name: revise-plan
description: "Apply a free-form correction or addition to an existing plan, choosing the files that change: actually X should be Y."
metadata:
  origin: "Loop Engineer; adapted from gbrain correction-pipeline, meeting-ingestion, voice-note-ingest, media-ingest and voice-post-call (MIT, Garry Tan)"
---

# Revise Plan

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`
(budgets: <= 40 lines changed per run, chat <= 15 lines; single-source +
pointers; touch-only writes). Stop/rollback: see
`docs/shared/stop-rollback.md`.

`/plan-loop` builds a plan once, phase by phase, with progressive disclosure (load only the
active phase). `/spec-clarify` fills gaps in one unfinished feature spec via structured Q&A.
Neither fits the moment after a plan already exists and the user just wants to correct or add
one fact - they don't know or care which of a dozen files holds it.

`/revise-plan` is that entry point. Its only trick is: **load the entire plan surface every
time, never progressively**. The command's whole value is that the agent - not the user -
knows where a fact lives.

## Continuation

Terminus: **plan consistent again.** The edit is not done until everything it
invalidated is reconciled in the same run - gates walked back to `blocked`, rework
tasks written, doubts resolved, decisions logged, active feature converged, and the
product tree re-synced by session closeout. Never leave the workspace
describing the old requirement. See `docs/CONTINUATION.md`.
### Scope boundary

- Edits **plan, spec, decision, doubt, gate and task files only** - never product code.
  A revision affecting something already built becomes a `TASKS.yml` entry pointing at
  `/develop-product` or `/feature-converge`, not a patch from here.
- No `/spec-clarify`-style interview. If the statement is ambiguous about which file it
  targets, ask one direct question about that ambiguity.
- No re-litigating settled direction. A "correction" that contradicts the product thesis
  rather than a detail is a pivot: say so and route to `skills/plan-loop/phases/council.md`
  instead of editing silently.

## Failure modes

### Stop conditions and rollback

`docs/shared/stop-rollback.md`, plus one specific to this command: a request that adds
net-new scope rather than correcting existing scope is `/feature-new`, not this. The
locked-area stop is step 6; the pivot stop is under Scope boundary.
## Required Reads

The whole plan surface, always - no progressive disclosure.

1. `plan/main_plan.md`
2. Every `plan/step_*.md`
3. If platform scale: `plan/PRODUCT_MAP.md`, `plan/ULTRAPLAN_STATUS.md`, root-owned `plan/steps/*/`, and every scope-owned `plan/products/*/` pack plus its `steps/` and `features/`
4. `.loop/active-feature.json` -> active feature's Spec section, the Clarifications section, the Plan section, the Tasks section
5. `DECISIONS.md`, `DOUBTS.md`, `EVIDENCE_LOG.md`
6. `TASKS.yml`, `GATES.yml`
7. `DEPLOYMENT_PLAN.md`, `CURRENT_STATE.md`, `HANDOFF.md`

Routing on partial context is the failure this command exists to prevent.

## Loop

```text
READ FULL PLAN CONTEXT -> ASSIMILATE PARENT CONTEXT/FINDINGS
-> PARSE STATEMENT INTO FACTS -> ROUTE EACH FACT TO ITS FILE -> CHECK GATE/BUILD LOCK -> APPLY EDIT(S)
-> LOG DECISIONS.md -> UPDATE TASKS.yml IF NEEDED -> CONVERGE -> UPDATE HANDOFF/MEMORY
```

1. `loop session-start --command /revise-plan --text "<user statement>"`.
2. Read everything in **Required Reads**.
3. When the edit changes what one sub-product promises another, update `plan/contracts/`
   and re-run the cross-scope check in the same run.
4. Parse the statement into discrete facts. Route each one separately, never as a blob.
5. For each fact, find its current home via the routing table - it may already be stated
   somewhere and need correcting rather than appending.
5a. If the revision introduces or changes an agent, re-run `loop auto-agent-skills --write`,
    read `skills/agent-development/SKILL.md`, and reconcile the selected capability chain,
    agent artifacts, eval requirements, tasks, and gates in the same revision.
1. Before writing, check whether the target area is **locked** - an unanswered finding
   from another scope covers the same ground, or the feature is already built (tasks
   `done`, or `/feature-converge` has run). If locked, name the gate or decision this
   reopens and get a go-ahead first: a hard stop, not a note-and-continue. Otherwise
   apply the edit.
2. Apply the edit(s) - targeted patch to the specific section/line, not a rewrite of the file.
3. **If the area was locked and the user approved (step 6):** make the plan-level edit
   only - never product code. Write the rework into `TASKS.yml` with `blocked_by` on the
   now-stale build and `acceptance` describing what reconciles it, mirrored into the
   feature's `tasks.md` when feature-scoped. Walk the invalidated `GATES.yml` entry back
   to `blocked` with a one-line `note:` - never leave a stale "passed" gate beside a plan
   it no longer matches.

   One-document features keep `tasks.md` as their Tasks section.
4. Log the revision in `DECISIONS.md` under `## Revision Log`: date, what changed, why in
   the user's own words, files touched, and whether it reopened a gate or made tasks.
5. If the fact resolves an open `DOUBTS.md` question, close it with the command so the
   count every other command reads actually moves - never hand-edit the status:

   ```bash
   loop doubts resolve DQ-007 "<the answer this fact gives>" --decision D-014
   ```
6. Update `memories/MEMORY.md` and `HANDOFF.md` with what changed and any new outstanding
    tasks. Run `loop plan-reconcile check`: blockers must read 0 before the run is done.
7. `loop session-end --command /revise-plan --summary "<what changed>"`. Closeout
    automatically runs feature convergence when active and re-syncs the product tree.

### Command

`/revise-plan <free-form correction or addition>`, or plain language once
`plan/main_plan.md` is past `Status: INITIALIZED` and the user is correcting rather than
starting a new planning session. The frontmatter description carries the trigger phrases.

### Routing table

`skills/revise-plan/routing.md` maps a fact to the file that owns it. A disputed agent
claim follows `skills/revise-plan/wrong-claim.md`; meeting, call or voice notes follow
`skills/revise-plan/meeting-input.md`.

### Not a question - if the user is asking, not changing

If the user's statement is a **question** about the existing plan/build ("why did we pick
X?", "how does auth work?", "what's built so far?") rather than a correction or addition,
that's `/ask-loop` (`skills/ask-loop/SKILL.md`) - the read-only mirror of this command. Route
there instead of editing. Only stay in `/revise-plan` when something should actually change.

## Output

1. Which facts changed, in which files - paths and ids, no pasted paragraphs
2. Any `GATES.yml` entry walked back to `blocked`, and why
3. Any `TASKS.yml` entries this revision created or changed, with ids
4. Any `DOUBTS.md` entry resolved (`DQ-xxx`)
5. What remains to reconcile already-built work with the revised plan
6. Next command - usually whatever `HANDOFF.md` pointed at, or `/develop-product` if the
   revision made tasks
