---
name: loop-engine
description: Runs the all-in-one product loop. It chooses planning or development based on gates, tracks doubts, updates memory, and advances product development safely across tools. Use when the user types /loop-engine.
---

# Loop Engine

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/concise-output.md`
(budgets, single-source + pointers, conditional work). Stop/rollback: see
`docs/shared/stop-rollback.md`.

## Purpose

Self-drive the product loop from planning to development without manual context transfer. **Primary entry point** - must wire every built-in capability.

## Command

`/loop-engine`

## Read First

1. `plan/SESSION_MANIFEST.md` (after `loop session-start`)
2. `AGENTS.md`
3. `memories/SOUL.md`, `memories/USER.md`, `memories/MEMORY.md`
4. `DOUBTS.md`, `plan/main_plan.md`, `HANDOFF.md`
5. `skills/loop-engine/SKILL.md` (routing table)
6. `.loop/active-feature.json` and active feature folder when present
7. `plan/PLAN_SCALE.md`, `plan/ULTRAPLAN_STATUS.md` (when platform)
8. Manifest `## Recall`, `plan/AUTO_SKILLS.md`, `plan/AUTO_AGENT_SKILLS.md` (if present)
9. `TASKS.yml`, `GATES.yml`, `CURRENT_STATE.md`
10. `skills/tool-orchestrator/SKILL.md` (supporting tool/pattern selection - `docs/PROCESS.md` names this a key `/loop-engine` skill)

## Mandatory bookends

```bash
loop session-start --command /loop-engine --tool "<tool>"
loop session-end --command /loop-engine --summary "<progress>"
```

Both lifecycle bookends automatically sync the product tree. A sub-product assimilates
cross-scope contract findings into the plan before routing; a platform
product publishes refreshed generated context to its children. Mutating closeout converges
the active feature, so the user never chains `loop scope check` or `/feature-converge`.

## Routing (enter here, then **keep going** - do not stop at the branch boundary)

Pick the entry branch from state, then cascade through it and into the next until
the build slice is complete or a Stop Condition fires (`docs/CONTINUATION.md`).
Plan work flows into development automatically **when the gates pass** - crossing
that boundary is this command's job, not the user's.

| State | Delegate to |
|-------|-------------|
| A sub-product consumes a contract nobody provides | `skills/scope/SKILL.md` / the cross-scope check |
| Blocking doubts open | `skills/plan-loop/phases/resolve-doubts.md` / `loop doubts ask` |
| Uninitialized / init gates blocked | `skills/plan-loop/SKILL.md` full flow |
| Idea scope unknown | `loop plan-loop scale --write` |
| Scale **platform**, ultraplan incomplete | `skills/plan-loop/phases/ultraplan.md` / `loop plan-loop ultraplan next` |
| Missing step plan or feature spec | `skills/plan-loop/SKILL.md` (steps 14-16) |
| Spec needs clarify/checklist | `/spec-clarify` → `/spec-checklist` → `/resolve-doubts` → compile (run the chain, don't hand it back) |
| Missing tasks | `skills/plan-loop/phases/task-compiler.md` |
| Product is/includes an AI agent | `skills/agent-builder/SKILL.md` + the selectively loaded capability chain in `skills/agent-development/SKILL.md` (`loop auto-agent-skills --write` first) |
| Build gates pass | `skills/develop-product/SKILL.md` full flow |
| Blocked on requirements mid-build | `/spec-clarify` |
| After develop slice | `loop feature converge` + `skills/prod-gap/SKILL.md` |
| `BUILD PHASE: evaluate` - the score no longer describes the current agent, or a case regressed | `skills/eval-loop/SKILL.md` (`loop eval`). Computed from a behaviour fingerprint, not judged - code review does not see behaviour |
| Launch blockers reported in the manifest | `skills/release-check/SKILL.md` (`loop release-check`) - it says what remains, so read it during build rather than discovering it at the end |
| Meaningful work unit complete | `skills/deployment-plan/SKILL.md` (`loop deployment-plan`) |
| Release in scope | `skills/cicd-release/SKILL.md` |
| Long session | `plan/SESSION_MANIFEST.md` |
| Memory/handoff/gates/tasks look inconsistent mid-loop | `skills/sync-loop-state/SKILL.md` (`loop sync`), then resume |
| Scripts fail to import, workspace not detected, or setup looks broken | `skills/doctor/SKILL.md` (`loop doctor`) before continuing |

## Full cycle

```text
SESSION-START → MANIFEST → RECALL → AUTO-SKILLS → AUTO-AGENT-SKILLS
→ [PLAN: scale → map → ultraplan/step → feature → clarify → checklist → compile]
→ [DEVELOP: task → plan diff → build → review → QA → security]
→ CONVERGE → PROD-GAP → DEPLOYMENT-PLAN → COMPACT? → SESSION-END
```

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

## Decision Logic

0. Run `loop session-start`; read manifest and listed files.
1. If Step 1 gates blocked → execute `skills/plan-loop/SKILL.md` / `skills/plan-loop/SKILL.md`.
2. Run `loop plan-loop scale --write` when product idea may be platform-scale.
3. If scale is **platform** and ultraplan incomplete → `skills/plan-loop/phases/ultraplan.md` (one step per session).
4. If no active feature or spec incomplete → feature workflow (`feature-new`, `spec-clarify`, `spec-checklist`).
3. If tasks missing → `task-compiler`.
4. If build gates pass → execute `skills/develop-product/SKILL.md` / `skills/develop-product/SKILL.md`.
5. For a frontend build task, run `loop auto-skills --write` to install/update selected
   external layers for this use, then read `plan/AUTO_SKILLS.md`.
5a. Read `plan/AUTO_AGENT_SKILLS.md` when manifest lists agent-development skills (auto-detected at session-start) and execute `skills/agent-builder/SKILL.md`.
6. After develop work → `feature-converge` + `prod-gap`.
7. If sensitive-data gates blocked → synthetic data only.
8. Invoke review skills when required: `qa-validation`, `security-compliance`, `code-reviewer`, `cicd-release`.
9. Human-required blockers → `DOUBTS.md` + `HANDOFF.md`.
10. Long session → `session-start`.
10a. If `HANDOFF.md`/`TASKS.yml`/`GATES.yml`/`memories/MEMORY.md` look mutually inconsistent → `loop sync` (`skills/sync-loop-state/SKILL.md`) before trusting them further.
10b. If a script import fails or the workspace doesn't resolve as expected → `loop doctor` (`skills/doctor/SKILL.md`) before continuing.
11. Closeout → `loop session-end` (memory-review applies directly; converge on develop).

## Continuation

Terminus: **build slice complete** (task built, reviewed, QA'd, converged,
prod-gap checked) - or the planning terminus when build gates are still blocked.
Cascade automatically; stop only on a Stop Condition from `docs/CONTINUATION.md`
(user decision, human-approval gate, sensitive-data boundary, missing info,
context exhaustion → `/session-start` first). When you stop, name the condition and
what you need.

## Output (summary only, <= 15 lines)

- Branch ran (`plan` / `develop` / both) + why (gate + feature state)
- Work completed + files touched (paths only)
- Changed gates (`G-xxx`), open doubts (`DQ-xxx`), human blockers if any
- Prod-gap / deployment status only if those steps ran on trigger
- Next action

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Run the all-in-one product loop: Step 1 planning and Step 2 product development, with gates deciding when to move from planning to build.

**This is the primary entry point.** It must run every built-in capability - nothing is optional or skipped unless a gate blocks it.

## How To Interpret

If the user says `/loop-engine`, `/loop-engine <idea>`, `loop engine`, `all in one`, or describes a product idea, execute this file directly.

**User types only the idea.** Auto-bootstrap runs on session-start with `--text` (same as `/plan-loop`).

```bash
loop session-start --command /loop-engine --tool "<tool>" --text "<user product idea>"
```

Read `plan/PLAN_BOOTSTRAP.md` first when present.

## Required Reads

Read command/skill files from the tool app. Product-state files live in the folder you run in - that folder is the workspace.

1. `plan/SESSION_MANIFEST.md` (after session-start - **read first**)
2. `AGENTS.md`
3. `memories/SOUL.md`
4. `memories/USER.md`
5. `memories/MEMORY.md`
6. `CONTEXT.md`
7. `DOUBTS.md`
8. `skills/loop-engine/SKILL.md`
9. `skills/session-lifecycle/SKILL.md`
10. `skills/plan-loop/SKILL.md` (when routing to planning)
11. `skills/develop-product/SKILL.md` (when routing to development)
12. `skills/feature-workflow/SKILL.md`
13. `skills/plan-loop/phases/spec-clarify.md`
14. `skills/plan-loop/phases/spec-checklist.md`
15. `skills/feature-converge/SKILL.md`
16. `skills/plan-loop/phases/task-compiler.md`
17. `skills/plan-loop/phases/council.md`
18. `skills/plan-loop/phases/grill.md`
19. `skills/implementation-planner/SKILL.md`
20. `skills/code-reviewer/SKILL.md`
21. `skills/qa-validation/SKILL.md`
22. `skills/security-compliance/SKILL.md`
23. `skills/prod-gap/SKILL.md`
24. `skills/deployment-plan/SKILL.md`
25. `skills/cicd-release/SKILL.md`
26. `plan/SESSION_MANIFEST.md`
27. `skills/memory-review/SKILL.md`
28. `skills/frontend-animation/SKILL.md` (when manifest lists auto-skills)
29. `plan/main_plan.md`
30. `plan/` and `plan/step_*.md`
31. `.loop/active-feature.json` and active feature folder when present
32. Manifest `## Recall` (past sessions, inline)
33. `plan/AUTO_SKILLS.md` (if present)
34. `plan/AUTO_AGENT_SKILLS.md` and `skills/agent-development/SKILL.md` (when agent signals match)
35. `CURRENT_STATE.md`
36. `TASKS.yml`
37. `GATES.yml`
38. `EVIDENCE_LOG.md`
39. `DECISIONS.md`
40. `HANDOFF.md`

Product-state files must come from the product workspace, not from the reusable `loop-engineer/` repo.

## Full cycle (every feature wired)

```text
SESSION-START
  → SESSION_MANIFEST (manifest carries inline recall)
  → AUTO-SKILLS (frontend router, if signals match)
  → ROUTE (plan branch | develop branch)
  → FEATURE SPEC (new → clarify → checklist → feature-plan → tasks)
  → TASK-COMPILER (tasks.md ↔ TASKS.yml)
  → BUILD (implementation-planner → code → review → QA → security)
  → FEATURE-CONVERGE + PROD-GAP + DEPLOYMENT-PLAN
  → MEMORY-REVIEW + COMPACT (if long)
SESSION-END
```

## Cycle checklist (all features - primary entry)

| Step | Feature | When |
|------|---------|------|
| Start | Session lifecycle | `loop session-start --command /loop-engine` |
| Hierarchy | Sync + assimilate | Automatic at lifecycle; accepted parent findings become local plan/spec/tasks before routing |
| Bootstrap | Manifest + inline recall | `SESSION_MANIFEST.md` (`## Recall`) |
| Bootstrap | Auto frontend skills | `AUTO_SKILLS.md` when motion/3D signals |
| Bootstrap | Auto agent capabilities | `AUTO_AGENT_SKILLS.md` -> `skills/agent-development/SKILL.md` when agent signals match |
| Route | Pick branch | See routing table below |
| Plan branch | Scale + ultraplan | `loop plan-loop scale`, `ultraplan`, `PRODUCT_MAP.md` |
| Plan branch | Full `/plan-loop` cycle | `skills/plan-loop/SKILL.md` |
| Plan branch | Assurance cohort | `/council` after grill, before PRD lock; `/dev-team` for constructive role-based feedback (PM/Arch/Dev/QA in parallel) |
| Plan branch | Architecture decisions | `/adr` when locking a non-trivial choice; the ADR becomes the citation source for subsequent plans and tasks |
| Plan branch | Feature spec | `feature new` → `spec-clarify` → `spec-checklist` → `task-compiler` |
| Develop branch | Full `/develop-product` cycle | `skills/develop-product/SKILL.md` |
| Develop branch | Build + review | `implementation-planner`, `codebase-design`, `tdd`, `code-reviewer`, `qa-validation`, `security-compliance` |
| Anything broken | Diagnose, do not guess | `/diagnose-loop` |
| Develop branch | Drift + gaps | `feature converge`, `/prod-gap` |
| Either | Deployment | `/deployment-plan` |
| Either | Release (if in scope) | `cicd-release` |
| Long session | Compact | `/session-start` |
| End | Memory review | via `loop session-end` (applies directly) |
| End | Session lifecycle | `loop session-end --command /loop-engine` |

The lifecycle runs feature convergence at closeout. This is an internal stage
of this command, not a follow-up command for the user.

## Always-on lifecycle (mandatory bookends)

```bash
loop session-start --command /loop-engine --tool "<tool>"
# ... work ...
loop session-end --command /loop-engine --summary "<progress>"
```

Read `plan/SESSION_MANIFEST.md` before all other reads. Do not skip session-end.

## Routing logic

After session-start, pick the **entry** branch from state - then **keep executing
through it and into the next**, including plan → develop when the gates allow.
Stop only on a Stop Condition (`docs/CONTINUATION.md`); never end a turn telling
the user to run the next branch yourself.

| Condition | Action |
|-----------|--------|
| A sub-product needs something another one does not yet provide | **Settle the contract first** - `loop scope check` names it; write or agree `plan/contracts/<id>.yml`. See `skills/scope/SKILL.md` |
| Blocking doubts open | **`loop doubts ask`** - answer or defer each with its recorded default as the recommendation, then continue routing |
| `plan/main_plan.md` UNINITIALIZED or `G-INIT-01` blocked | Execute **`/plan-loop` flow** (`skills/plan-loop/SKILL.md` steps 1-23) |
| Evidence / PRD / architecture gates blocked | **`/plan-loop` flow** + `product-council` |
| After user describes product idea | Auto: `plan/PLAN_BOOTSTRAP.md` via session-start `--text` or `loop plan-loop "<idea>"` |
| Scale is **platform** | Follow bootstrap → **`skills/plan-loop/phases/ultraplan.md`** on next step |
| Step plan missing for current module | **`/plan-loop` flow** (step file + ultraplan pack if platform) |
| No active feature folder | `loop feature new "<title>" --step plan/step_XX.md` |
| Open spec questions / ambiguous requirements | **`/spec-clarify`** |
| Spec not checklist-passed | **`/spec-checklist`** - do not compile tasks until ready |
| Plan branch complete but `loop plan-reconcile check` reports blockers | **Reconcile first** - fanout, update every listed file, retire dead items - then task-compiler; never carry plan contradictions into the develop branch |
| No `tasks.md` or `TASKS.yml` empty | **`task-compiler`** |
| Build gates pass, tasks ready | Execute **`/develop-product` flow** (`skills/develop-product/SKILL.md`) |
| Requirements blocked mid-build | **`/spec-clarify`** then resume develop |
| Frontend design/motion/3D in task | Run `loop auto-skills --write`, then read verified `plan/AUTO_SKILLS.md` + matched skills |
| Product is or includes an agent | Run `loop auto-agent-skills --write`, then execute the selected capability chain through planning, build, eval, audit, and operations |
| After dev slice or before session-end on develop | **`loop feature converge`** + **`/prod-gap`** |
| P0/P1 technical blockers from prod-gap | Route back to **`/develop-product`** |
| Human-required blockers | `DOUBTS.md` + `HANDOFF.md` - ask user |
| Agent behaviour changed (prompt, model, tool, retrieval) or an eval regressed | **`/eval-loop`** - unit tests cannot see any of these |
| Launch blockers reported in the manifest | **`/release-check`** - read it during build, not at the end |
| Meaningful work unit complete | **`/deployment-plan`** |
| Long session / tool switch | **`/session-start`** |
| Every closeout | **`loop session-end`** (includes memory-review, which applies directly; converge on develop) |

## Execute planning branch

When routing to plan, follow **`skills/plan-loop/SKILL.md`** in full:

```text
scale detect → grill → council
→ [convenient: step + feature spec] | [platform: PRODUCT_MAP → ultraplan/step → feature spec per step]
→ spec-clarify → spec-checklist → resolve-doubts → task-compiler
→ deployment-plan draft → validate_outputs → memory + handoff
```

The harness picks the phase - `plan/PLAN_BOOTSTRAP.md` carries a `PHASE:` line computed
from state. Read it and open that phase file; do not walk the diagram by hand.

## Execute development branch

When routing to develop, follow **`skills/develop-product/SKILL.md`** in full:

```text
select task (active feature tasks.md + TASKS.yml)
→ (scaffold, when the product has no source tree yet)
→ implementation-planner → build → test → (diagnose-loop if red) → code-reviewer
→ qa-validation → update tasks.md + TASKS.yml → feature-converge
→ (eval-loop, when the product has cases)
→ release phase: security-compliance → deployment-plan → prod-gap → release-check
→ memory + handoff
```

The release phase **runs** security, deployment-plan, prod-gap and release-check - they
are steps of `skills/develop-product/phases/release.md`, not follow-up work. Never end a
run by listing them as next steps.

## Product completion definition

The product is not "done" until:

- PRD and ADRs exist
- Active feature spec checklist passed and `tasks.md` synced with `TASKS.yml`
- Backend/API works
- DB migrations work
- Frontend workbench works (auto-skills applied when motion/3D)
- Agent loops are schema-validated
- Tests and evals pass
- Security scans pass or have documented waivers
- Product-specific risk/compliance packet exists
- CI/CD deploys to staging (`cicd-release` when in scope)
- Rollback and smoke tests are documented
- `memories/MEMORY.md` and `HANDOFF.md` are current
- `converge-report.md` shows no critical drift
- `plan/PROD-GAP.md` has no unresolved P0 launch blockers
- `DEPLOYMENT_PLAN.md` is current
- `plan/SESSION_MANIFEST.md` is current after long sessions

<!-- merged from the /loop-engine command -->

### Continuation (invocation)

**Terminus: the build slice is complete** - task built, reviewed, QA'd, converged,
evaluated where the product has cases, and taken through the release phase. When build
gates are still blocked, the terminus is the planning one instead: tasks compiled and a
go/no-go given.

Cascade through both branches in one turn, plan into develop when the gates allow. The
routing table above is a router, not a menu to read out.

**Stop Conditions** (`docs/CONTINUATION.md`) - name the one that fired and what you need:

- A blocking question whose answer changes product direction and only the user can settle
- An action needing approval, or a blocker that is human-owned
- A failing eval case that needs a product decision rather than a fix

<!-- merged from the /loop-engine command -->

### Output (summary only, <= 15 lines) (invocation)

Return:

1. Which branch ran (`plan`, `develop`, or both) + why (gate + feature state)
2. Work completed + files touched (paths only)
3. Active feature status (changed only; converge only if develop ran)
4. Auto-skills applied (if any)
5. Changed gates (`G-xxx`) + open doubts (`DQ-xxx`)
6. Production gap / deployment plan status - only steps that ran on trigger
7. Human-required blockers (if any)
8. Next action: `/loop-engine`, `/plan-loop`, or `/develop-product`

Full detail lives in the files. See `docs/shared/concise-output.md`.

## Loop

1. READ `plan/SESSION_MANIFEST.md`
2. ROUTE per the routing table (plan branch | develop branch | both)
3. RUN the chosen branch's commands end-to-end
4. EMIT the next-action at terminus
