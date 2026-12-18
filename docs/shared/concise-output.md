# Concise Output (shared)

All planning/build skills inherit this. It caps verbosity, kills duplicate
stores, and makes heavy closeout steps conditional.

## Budgets (hard caps)

- Chat summary: **<= 15 lines**. Status + files touched + next action. No
  full plan restatement, no phase-by-phase replay.
- Plan doc edit per run: **<= 40 lines changed** unless the user asked for a
  rewrite. Targeted patch, not file rewrite.
- New plan file: **<= 60 lines** (templates already enforce this). No TBD
  padding - leave the section out if there is nothing to say.
- Grill round: **max questions**, each with a recommended default.
- Council output: verdict + max must-fix items. Role-by-role dumps stay in
  `DECISIONS.md`, not chat.
- Task compiler: new/changed tasks only, with IDs. Never read or reprint the full
  `TASKS.yml`.

## Single source + pointers (no duplicate content)

One fact lives in **one** canonical file. Everywhere else links to it.

| Fact | Canonical home | Others do |
|---|---|---|
| Product, stack, deployment | `plan/main_plan.md` | link |
| Market, customers, pricing, go-to-market | `plan/main_plan/<nn-slug>.md` | link |
| Standing constraints, the product's words | `CONTEXT.md` | link; it never repeats the plan |
| Step scope/acceptance | `plan/step_XX_<slug>.md` | link |
| Feature requirements | `plan/features/NNN-slug/spec.md` | link |
| Feature technical plan | `plan/features/NNN-slug/feature-plan.md` | link |
| Tasks/gates status | `TASKS.yml` / `GATES.yml` (+ `tasks.md` mirror) | link, never copy acceptance text |
| Durable decision | `DECISIONS.md` (a line in the record) | cite `D-xxx` |
| Sourced claim | `EVIDENCE_LOG.md` | cite `E-xxx` |
| Open question | `DOUBTS.md` | cite `DQ-xxx` |

Rules:
- **Reference, never restate.** Name the path + id (`spec.md FR-2`,
  `D-014`, `T-022`). Do not copy paragraphs across files.
- A handoff, `MEMORY.md`, chat output: pointers only.
  A copy goes stale the moment the original moves.
- Step files do not repeat `main_plan.md`. Feature specs do not repeat step
  files. PRD/ultraplan docs do not repeat the spec - they link to it.
- `docs/ACCEPTANCE_CRITERIA.md` and `docs/TEST_PLAN.md` are generated views.
  Do not hand-maintain them beside `tasks.md`/`TASKS.yml`.

## Conditional work (not every run)

Run these only when their trigger fires. Never as unconditional closeout.

| Artifact | Run when |
|---|---|
| `DEPLOYMENT_PLAN.md` | deployment inputs changed, or first draft missing |
| `plan/PROD-GAP.md` (`prod-gap`) | build slice landed, or release phase reached |
| `loop release-check` | manifest reports launch blockers |
| The session page (`loop session-start`) | long session, many files changed, or tool switch |
| `plan/MEMORY_REVIEW.md` | explicit `loop memory review` only - session-end records the review line in its `session.ended` event + metadata |
| `docs/ACCEPTANCE_CRITERIA.md`, `docs/TEST_PLAN.md` | task-compiler changed acceptance/tests |
| Full ultraplan pack (8 files) | platform scale AND this step is the active one; otherwise core 3 only (see `phases/ultraplan.md`) |
| Council (8 roles) | strategy/architecture lock or pivot; skip for detail corrections (`/revise-plan`) |

## Claims and verdicts

- Label each claim in a summary or report: **measured** (you ran it and saw the result),
  **inferred** (it follows from something measured or read), or **guess**. Never write a
  guess as a measured fact.
- Never hand the user a check you could run. Run it and report what it showed
  (`docs/shared/needs-a-decision.md`).
- "No" is an acceptable answer. Asked whether to do something, give your real judgement, and
  decline or push back when the idea does not earn its place.
- One verdict vocabulary for any check: **VERIFIED**, **NOT VERIFIED** or **INCONCLUSIVE**,
  as in `docs/shared/keep-or-revert-loop.md`. INCONCLUSIVE is never reported as a pass.

## Touch-only writes

Update only files the run actually changed. Do not "refresh" an untouched
memory, handoff, doubt or gate to prove the reads happened. Closeout still runs
`loop record handoff` and `loop record memory`, as short pointers, not summaries of
every file.

Adapted from pstack/skills/poteto-mode/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
