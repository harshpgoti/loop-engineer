---
name: develop-product
description: "Runs product engineering from the approved plan: frontend, backend, database, agent loops, QA, auto-validation, docs, security, compliance, CI/CD, and deployment readiness. Use when the user types /develop-product or asks to start development."
---

# Product Develop

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`
(budgets, single-source + pointers, conditional work). Stop/rollback: see
`docs/shared/stop-rollback.md`.

## Isolated execution runs

When a compiled task is deliberately delegated to a separate local coding-agent
process, use the internal `loop worker` bridge documented in
`docs/LOOP_EXECUTION_ARCHITECTURE_PLAN.md`. Prepare the run before launch, keep
all edits inside its recorded worktree, bind independent validation to the exact
candidate commit, and run cleanup only after its landed-work proof succeeds.
Ordinary single-agent development remains unchanged.

## Purpose

Build the product from `plan/main_plan.md` and `plan/` while respecting gates.

## Command

`/develop-product`

## Read First

> **Progressive disclosure - the one rule.** Read this file every development session.
> Load a **phase file** only when the harness selects it. This list used to hold 32
> entries, 27 of them unconditional, so a session that only needed to write a test
> still pulled in the agent-builder, deployment-plan and security-compliance skills.

Always:

1. `plan/SESSION_MANIFEST.md` (after `loop session-start`) - get the **`BUILD PHASE:`** line
2. `plan/BUILD_CONTEXT.md` - the active task, its dependencies, its gate, its blocking
   doubts. This **replaces** reading `TASKS.yml`, `GATES.yml` and `DOUBTS.md` whole;
   they remain the place to *write*, and to read when you need another task's detail
3. `AGENTS.md`
4. `memories/SOUL.md`, `memories/USER.md`, `memories/MEMORY.md`
5. `plan/main_plan.md`, `HANDOFF.md`
6. Active feature: `.loop/active-feature.json` → `spec.md`, `feature-plan.md`, `tasks.md`
7. `plan/AUTO_SKILLS.md` / `plan/AUTO_AGENT_SKILLS.md` / `plan/AUTO_DOMAIN_SKILLS.md` / `plan/AUTO_AGENTS.md` (only when the manifest lists them)

Then load **one** phase file from the router below, and only the skills it names.

## Build phase router

`scripts/build_phase.py` computes the phase from `TASKS.yml`, `GATES.yml`, the source
tree, and the eval suite's behaviour fingerprint, and writes a `BUILD PHASE:` line into the manifest. Rules first, never a model
judgement (`AGENTS.md` non-negotiable #4).

| Phase | Selected when | File | Skills it loads |
|-------|---------------|------|-----------------|
| **clarify** | a blocking doubt can be answered now | `plan-loop/phases/resolve-doubts.md` | research-search |
| **scaffold** | no product source tree yet | `phases/scaffold.md` | implementation-planner, tool-orchestrator |
| **implement** | a task is active | `phases/implement.md` | implementation-planner, feature-workflow |
| **test** | the active task is QA-phase | `phases/test.md` | qa-validation |
| **converge** | task built, awaiting verification | `phases/converge.md` | feature-converge, code-reviewer |
| **evaluate** | eval cases exist and the last score no longer describes the current agent, or a case regressed | `skills/eval-loop/SKILL.md` | eval-loop |
| **release** | tasks complete, release gate open | `phases/release.md` | security-compliance, prod-gap, deployment-plan, cicd-release |
| **deploy** | release passed, plan names a provider, an environment has nothing recorded | `phases/deploy.md` | deploy, deployment-plan, cicd-release, security-compliance |

Read on demand, not up front: `skills/agent-builder/SKILL.md` (when the product is or
includes an AI agent), `skills/frontend-animation/SKILL.md` (when `AUTO_SKILLS.md`
lists it), `skills/docs/SKILL.md`, `skills/plan-loop/phases/spec-clarify.md` (when
requirements are blocked), `skills/session-lifecycle/SKILL.md`, and the product repo's
own instructions.

Domain work is selected deterministically at session start: database, schema, migration,
pipeline, or lineage signals load `skills/data-engineering/SKILL.md`; training, inference,
dataset, or drift signals load `skills/ml-engineering/SKILL.md`; SLO, incident, backup,
capacity, or runbook signals load `skills/operations/SKILL.md`. The selections and matched
signals are recorded in `plan/AUTO_DOMAIN_SKILLS.md`.

## Needs a decision

`plan/SESSION_MANIFEST.md` carries a **`## Needs a decision`** block when something in
this workspace has gone out of date. It is absent when there is nothing to do, so if it
is there, work it before planning or building on top of it:

| Condition | Response |
|-----------|----------|
| Generated file no longer matches its sources | `loop fresh`, then re-run whatever generates it - the report names the changed input |
| Evidence past its validity window | `loop evidence` - re-check the claim or record a fresh `Date checked`. Uncertain, not disproved: it still supports whatever cited it |
| Reference to an id nothing defines | `loop graph dangling` - fix the id or add the record |
| Reference-graph rule violation | `loop graph check` - each finding names its own fix |

Never report these to the user as a list of commands to run. Run them, act on what they
say, and report what changed (`docs/CONTINUATION.md`).

## Gate Classification

- Planning docs: allowed.
- Reversible synthetic scaffold: allowed when doubts are recorded.
- Production sensitive-data workflow: blocked until relevant gates pass.
- High-risk external action: human approval required unless the product plan says otherwise.

## Build Loop

```text
SESSION-START -> ANSWER PARENT FINDINGS + BLOCKING DOUBTS -> SELECT TASK (from active feature tasks.md + TASKS.yml) -> READ MANIFEST/AUTO-SKILLS -> PLAN DIFF -> BUILD -> TEST -> FEATURE-CONVERGE -> SESSION-END
```

The lifecycle syncs the full product tree at both bookends. For a sub-product, answering a
parent finding includes updating the owning local plan/spec/tasks before selecting build
work; for a main product, generated parent context is published to linked children. Session
closeout runs feature convergence. None of these are manual user steps.

Run `loop session-start --command /develop-product` first and `loop session-end` last. Frontend motion/3D skills and agent-development skills are auto-detected at session-start and included in the manifest when signals match (`plan/AUTO_SKILLS.md`, `plan/AUTO_AGENT_SKILLS.md`). Before frontend coding, always run `loop auto-skills --write` so selected external layers are installed or refreshed for this use. Re-run `loop auto-agent-skills --write` only if the agent-task description changed after session-start.

## Development Domains

1. Monorepo scaffold
2. Frontend - motion/3D skills auto-selected via `frontend_skill_router.py` → `plan/AUTO_SKILLS.md`
3. Backend
4. Database and migrations
5. Authentication, RBAC, tenant isolation
6. Audit logging
7. Secure file ingestion
8. Deterministic parsers and validators
9. Agent loops with schema validation - execute the selected chain from `skills/agent-builder/SKILL.md` and `skills/agent-development/SKILL.md` when the product itself is/includes an AI agent
10. QA and auto-validation
11. Documentation
12. Security checks
13. Compliance checks
14. CI/CD
15. Deployment readiness

## Required Closeout (conditional - run on trigger, not every task)

- Run relevant tests or record why not.
- Update active feature `tasks.md` checkboxes and `TASKS.yml` status.
- Run `loop feature converge` (also runs on `loop session-end` for `/develop-product`).
- Run `prod-gap` only after a build slice lands or the release phase is reached - not after every task.
- Run `loop release-check` only when the manifest reports launch blockers.
- Run `deployment-plan` only when deployment inputs changed or no draft exists (reconcile-first, verify-after; never blind-regenerate).
- Reuse cloud, LLM, and deployment answers already in `DECISIONS.md`, resolved `DOUBTS.md`, or `plan/main_plan.md`. Ask the user only for unresolved deployment questions.
- Fix safe P0/P1 technical blockers found by `prod-gap` when in scope.
- Add human-required blockers from `prod-gap` with `loop doubts add` - never by appending
  prose, which leaves an entry no command can count or close.
- Update only files this run changed (`MEMORY.md`, `DOUBTS.md`, `HANDOFF.md`, `DEPLOYMENT_PLAN.md`, `.ai/SESSION_LOG.md`) - pointers only, 3-5 lines each.
- Run `session-start` only on its trigger (long dev, many files, heavy context, tool switch).
- Run `loop session-end --command /develop-product` (mandatory; includes converge + memory-review, which applies directly).

## Recording a decision or a finding

Never hand-append to `DECISIONS.md` or `EVIDENCE_LOG.md`. Both are written with the
schema-shaped writer, the same discipline `loop doubts resolve` has always had:

```bash
loop record decision --id D-M-071 --title "<short title>"   --claim "<the decision, one paragraph>"   --detail "<rationale, evidence, consequences - kept in full>" [--supersedes D-M-042]

loop record evidence --id E-M-272 --title "<short title>"   --claim "<the finding, one paragraph>"   --detail "<citations, method, caveats>" --type "<source>" --confidence "<high|medium|low>"
```

The claim stays inline and is capped at 700 characters; the detail goes straight to
`plan/archive/`. That is why these files stay inside their read ceilings without ever
being compacted - a record written this way is already in its final shape. An
over-long claim is **refused**, with the instruction to move the reasoning to
`--detail`; do not work around it by editing the file directly.

## Output (summary only, <= 15 lines)

- What was built + files changed (paths only)
- Tests/checks run (command + result)
- Changed gates/blockers (`G-xxx`, `DQ-xxx`); prod-gap/deployment status only if those steps ran on trigger
- Next task (`T-xxx`)

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Run Step 2: build the product from the approved plan, including frontend, backend, database, agent loops, QA, auto-validation, docs, security, compliance, CI/CD, deployment readiness, and handoff.

## How To Interpret

If the user says `/develop-product`, `develop-product`, `start development`, or `develop product`, execute this file directly. Do not ask for boot prompts or separate setup files.

## Scope resolution (unified workspaces)

When this workspace plans sub-products as scopes (`plan/products/` exists), decide **which
sub-product** this run is about before reading a plan or writing a file. You run this,
not the user:

```bash
loop scope resolve --text "<exactly what the user typed>" --session "<session id>" --remember
```

- Exit `0` - print the returned `banner`, then read and write only inside `plan_dir` and
  `code_dir`.
- Exit `2` - **ask the user which sub-product**, listing the returned candidates plus
  "shared platform work". Do not proceed on a guess, and never treat an unnamed scope as
  platform work.

A change this run needs in a *different* sub-product: locate it (`loop scope impact
<contract-id>`), ask the user with the specific change named, and apply it there on their
yes. See `skills/scope/SKILL.md`.

A workspace with no scopes skips this entirely and behaves exactly as before.

## Required Reads

Plus `skills/scope/SKILL.md` whenever `plan/products/` exists.

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files and product code in the folder you run in.

1. `AGENTS.md`
2. `memories/SOUL.md`
3. `memories/USER.md`
4. `memories/MEMORY.md`
5. `CONTEXT.md`
6. `DOUBTS.md`
7. `plan/SESSION_MANIFEST.md` (after session-start)
8. `skills/develop-product/SKILL.md`
9. `skills/session-lifecycle/SKILL.md`
10. `skills/feature-workflow/SKILL.md`
11. `skills/plan-loop/phases/spec-clarify.md` (when requirements ambiguous)
12. `skills/feature-converge/SKILL.md`
13. `skills/frontend-animation/SKILL.md` (when `plan/AUTO_SKILLS.md` present)
14. `skills/implementation-planner/SKILL.md`
15. `skills/code-reviewer/SKILL.md`
16. `skills/qa-validation/SKILL.md`
17. `skills/security-compliance/SKILL.md`
18. `skills/prod-gap/SKILL.md`
19. `skills/deployment-plan/SKILL.md`
20. `plan/SESSION_MANIFEST.md`
21. `skills/memory-review/SKILL.md`
22. `plan/main_plan.md`
23. relevant `plan/step_*.md`
24. `.loop/active-feature.json` and active feature `spec.md`, `feature-plan.md`, `tasks.md`
25. Manifest `## Recall` (past sessions, inline)
26. `plan/AUTO_SKILLS.md` (if present - read before frontend work)
27. `CURRENT_STATE.md`
28. `TASKS.yml`
29. `GATES.yml`
30. `DECISIONS.md`
31. `HANDOFF.md`
32. Product repo `AGENTS.md` if a product repo exists

Product-state files (`plan/main_plan.md`, `plan/`, `memories/MEMORY.md`, `TASKS.yml`, etc.) must come from the product workspace, not from the reusable `loop-engineer/` repo.

## Gate Check

Before building, classify the work:

- **Planning-only build instruction:** allowed anytime.
- **Synthetic prototype / reversible scaffold:** allowed if `DOUBTS.md` blockers are documented.
- **Production feature / sensitive data / external integration:** blocked until relevant gates pass.

Do not process real sensitive or regulated data until the relevant gate passes.

Check both before selecting a task:

```bash
loop doubts ask       # blocking doubts, with their recorded defaults
```

## Loop

```text
SESSION-START → RECALL → AUTO-SKILLS → SELECT TASK → IMPLEMENTATION PLAN → BUILD → TEST → REVIEW → CONVERGE → PROD-GAP → SESSION-END
```

## Cycle checklist (all develop features)

| Step | Feature | Command / script |
|------|---------|------------------|
| Start | Session lifecycle | `loop session-start --command /develop-product` |
| Hierarchy | Assimilate parent context | Automatic sync; resolve findings and update local plan/tasks before selecting work |
| Bootstrap | Manifest + recall + auto-skills | `SESSION_MANIFEST.md`, `AUTO_SKILLS.md` |
| Pre-build | Active feature tasks | `tasks.md` + `TASKS.yml` |
| Blocked? | Clarify spec | `/spec-clarify` |
| Build | Plan diff + implement | `implementation-planner`, `codebase-design` |
| Broken? | Diagnose before theorising | `/diagnose-loop` |
| Frontend | Design/motion/3D chain | Run `loop auto-skills --write` for selected install/update, then read `AUTO_SKILLS.md` - do not ask user for a pack/library |
| Agent product | Agent-development chain | Run `loop auto-agent-skills --write`, then execute only capabilities selected in `AUTO_AGENT_SKILLS.md` via `skills/agent-development/SKILL.md` |
| Quality | Review + QA + security | `code-reviewer`, `qa-validation`, `security-compliance` |
| Sync | Tasks + converge | Update `tasks.md`; `loop feature converge` |
| Release | Gaps + deploy | `/prod-gap`, `/deployment-plan` |
| End | Memory + compact | `memory review`, `/session-start` if long |
| End | Session lifecycle | `loop session-end --command /develop-product` |

## Always-on lifecycle (first and last step)

```bash
loop session-start --command /develop-product --tool "<tool>"
```

Read `plan/SESSION_MANIFEST.md` first - it lists recall, memory, and auto-skills.

At closeout:

```bash
loop session-end --command /develop-product --summary "<progress>"
```

Session closeout runs feature convergence automatically. The agent may run
it earlier to re-check after a risky edit, but never leaves it as a user chore.

## Development Scope

Build in the order defined by active feature `tasks.md`, `TASKS.yml`, and the active `plan/step_*.md`. If no active feature, run `loop feature new` or continue from `TASKS.yml` only.

```bash
loop feature list   # show active feature (*)
```

At session start, recall is included in `loop session-start`. For manual recall:

```bash
loop recall
```

For each task:

1. Run `skills/implementation-planner/SKILL.md`. Name the seams the tests will observe
   from before writing one (`skills/codebase-design/SKILL.md`, `skills/tdd/SKILL.md`).
2. Implement the smallest safe diff.
3. Run relevant tests/checks. A red test whose cause is not obvious from the diff routes to
   `/diagnose-loop` - build the loop that goes red before forming a theory.
4. Run `skills/code-reviewer/SKILL.md`. Two axes, reported separately, neither re-ranked
   against the other.
5. Run `skills/qa-validation/SKILL.md` when behavior changes.
6. Run `skills/security-compliance/SKILL.md` when data, auth, external calls, or risk changes.
7. Update docs and handoff (touch-only, pointers).
8. Run `/prod-gap` only after a build slice lands or the release phase is reached - not after every task.
9. If `/prod-gap` finds P0/P1 technical blockers that are safe and in scope, add/update tasks and continue fixing them.
10. If `/prod-gap` finds human-required blockers, list them in `plan/PROD-GAP.md`, `DOUBTS.md`, and `HANDOFF.md`, then ask the user at the end.
11. At loop closeout, run `/feature-converge` (or rely on `loop session-end` which runs converge for `/develop-product`):
    ```bash
    loop feature converge
    ```
12. At loop closeout, run `/deployment-plan` only when deployment inputs changed or no draft exists (`scripts/deployment_plan.py`). Reuse cloud, LLM, and deployment answers already recorded in `DECISIONS.md`, resolved `DOUBTS.md`, or `plan/main_plan.md`. Ask the user only for unresolved deployment questions.
13. Run `/memory-review` at closeout (applies directly; `--stage` only when the user explicitly asks for approval-gated writes):
   ```bash
   loop memory review
   ```
14. Run `/session-start` only on its trigger (long dev, many files changed, heavy context, tool switch).
15. **Session end** (mandatory - runs memory-review + feature converge):
    ```bash
    loop session-end --command /develop-product --summary "<progress>"
    ```

## Required Checks

Run relevant tests before marking done:

- Backend: lint, typecheck where configured, unit/integration tests, migration tests
- Frontend: lint, typecheck, unit tests, Playwright smoke
- Security: gitleaks, dependency audit, Bandit/Semgrep where configured
- Risk/compliance: no sensitive data in logs, tenant isolation when applicable, audit events where needed
- Tooling: lint, format, test, and commit run through the workspace config layer - `skills/dev-tooling/SKILL.md`
- Latency: a change on a user-visible hot path carries its p99 budget and before/after profile - `skills/latency-critical-systems/SKILL.md`

If a command cannot run, record why in `memories/MEMORY.md` and `HANDOFF.md`.

Validate structure when plan or task outputs change:

```bash
python scripts/validate_outputs.py
```

## Continuation

Terminus: **build slice complete** - task implemented, tests run, reviewed, QA'd,
security-checked, converged, and prod-gap updated. Run that whole chain in this
session; do not stop after writing code and list the rest for the user. If tasks
remain and no Stop Condition fired, continue to the next task.

Stop only on: a human-approval gate (deploy/spend/publish/irreversible), a
requirement question only the user can answer (resolve via `/spec-clarify` first
if it is spec-shaped), sensitive-data boundary, failing checks you cannot fix
without a product decision, or context exhaustion (`/session-start` first). Name
the condition and what you need. See `docs/CONTINUATION.md`.

<!-- merged from the /develop-product command -->

### Output (summary only, <= 15 lines) (invocation)

Return:

1. What was built + files changed (paths only)
2. Implementation plan summary (one line + link)
3. Tests/checks run (command + result)
4. Code review findings (must-fix only, by file:line)
5. Security/compliance status (changed only)
6. Feature converge status - only if converge ran
7. Production gap / deployment plan / compact / memory status - only steps that ran on trigger
8. Human-required blockers to ask user (if any)
9. Next task (`T-xxx`)

The release phase runs `security-compliance`, `loop deployment-plan` and
`loop release-check` itself - they are steps of `phases/release.md`, not
follow-up work. Do not end a run by listing them as next steps; either the
phase ran them and you report their results, or you stopped at a named Stop
Condition before reaching it.

Full detail lives in the files. See `docs/shared/concise-output.md`.

## Auto Update

Always update (touch-only, pointers - only files this run changed):

- `memories/MEMORY.md`
- `DOUBTS.md`
- `plan/main_plan.md` or relevant `plan/step_*.md` if product plan changed
- `CURRENT_STATE.md`
- `TASKS.yml`
- active feature `tasks.md` when present
- `HANDOFF.md`
- `DEPLOYMENT_PLAN.md` when the loop completes
- `.ai/SESSION_LOG.md`
