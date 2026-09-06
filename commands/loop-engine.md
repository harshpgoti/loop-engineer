# /loop-engine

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
10. `commands/plan-loop.md` (when routing to planning)
11. `commands/develop-product.md` (when routing to development)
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
26. `skills/compact-loop/SKILL.md`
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
| Plan branch | Full `/plan-loop` cycle | `commands/plan-loop.md` |
| Plan branch | Assurance cohort | `/council` after grill, before PRD lock; `/dev-team` for constructive role-based feedback (PM/Arch/Dev/QA in parallel) |
| Plan branch | Architecture decisions | `/adr` when locking a non-trivial choice; the ADR becomes the citation source for subsequent plans and tasks |
| Plan branch | Feature spec | `feature new` → `spec-clarify` → `spec-checklist` → `task-compiler` |
| Develop branch | Full `/develop-product` cycle | `commands/develop-product.md` |
| Develop branch | Build + review | `implementation-planner`, `codebase-design`, `tdd`, `code-reviewer`, `qa-validation`, `security-compliance` |
| Anything broken | Diagnose, do not guess | `/diagnose-loop` |
| Develop branch | Drift + gaps | `feature converge`, `/prod-gap` |
| Either | Deployment | `/deployment-plan` |
| Either | Release (if in scope) | `cicd-release` |
| Long session | Compact | `/compact-loop` |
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
| `plan/main_plan.md` UNINITIALIZED or `G-INIT-01` blocked | Execute **`/plan-loop` flow** (`commands/plan-loop.md` steps 1-23) |
| Evidence / PRD / architecture gates blocked | **`/plan-loop` flow** + `product-council` |
| After user describes product idea | Auto: `plan/PLAN_BOOTSTRAP.md` via session-start `--text` or `loop plan-loop "<idea>"` |
| Scale is **platform** | Follow bootstrap → **`skills/plan-loop/phases/ultraplan.md`** on next step |
| Step plan missing for current module | **`/plan-loop` flow** (step file + ultraplan pack if platform) |
| No active feature folder | `loop feature new "<title>" --step plan/step_XX.md` |
| Open spec questions / ambiguous requirements | **`/spec-clarify`** |
| Spec not checklist-passed | **`/spec-checklist`** - do not compile tasks until ready |
| Plan branch complete but `loop plan-reconcile check` reports blockers | **Reconcile first** - fanout, update every listed file, retire dead items - then task-compiler; never carry plan contradictions into the develop branch |
| No `tasks.md` or `TASKS.yml` empty | **`task-compiler`** |
| Build gates pass, tasks ready | Execute **`/develop-product` flow** (`commands/develop-product.md`) |
| Requirements blocked mid-build | **`/spec-clarify`** then resume develop |
| Frontend design/motion/3D in task | Run `loop auto-skills --write`, then read verified `plan/AUTO_SKILLS.md` + matched skills |
| Product is or includes an agent | Run `loop auto-agent-skills --write`, then execute the selected capability chain through planning, build, eval, audit, and operations |
| After dev slice or before session-end on develop | **`loop feature converge`** + **`/prod-gap`** |
| P0/P1 technical blockers from prod-gap | Route back to **`/develop-product`** |
| Human-required blockers | `DOUBTS.md` + `HANDOFF.md` - ask user |
| Agent behaviour changed (prompt, model, tool, retrieval) or an eval regressed | **`/eval-loop`** - unit tests cannot see any of these |
| Launch blockers reported in the manifest | **`/release-check`** - read it during build, not at the end |
| Meaningful work unit complete | **`/deployment-plan`** |
| Long session / tool switch | **`/compact-loop`** |
| Every closeout | **`loop session-end`** (includes memory-review, which applies directly; converge on develop) |

## Execute planning branch

When routing to plan, follow **`commands/plan-loop.md`** in full:

```text
scale detect → grill → council
→ [convenient: step + feature spec] | [platform: PRODUCT_MAP → ultraplan/step → feature spec per step]
→ spec-clarify → spec-checklist → resolve-doubts → task-compiler
→ deployment-plan draft → validate_outputs → memory + handoff
```

The harness picks the phase - `plan/PLAN_BOOTSTRAP.md` carries a `PHASE:` line computed
from state. Read it and open that phase file; do not walk the diagram by hand.

## Execute development branch

When routing to develop, follow **`commands/develop-product.md`** in full:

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
- `COMPACT.md` is current after long sessions

## Continuation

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

## Output (summary only, <= 15 lines)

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
