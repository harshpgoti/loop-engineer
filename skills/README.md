# Skills

This folder is the canonical, tool-neutral skill pack.

Adapters for Cursor, Claude Code, Codex, OpenCode, Grok Build, and every other coding agent must point here. Do not make any tool-specific folder the source of truth.

## Skill Index

| Skill | Use |
|-------|-----|
| `setup-loop-engine` | First-time setup: register product workspace and seed missing state files |
| `plan` | Product planning, evidence, grilling, PRD, ADRs, task planning |
| `develop-product` | Product engineering: frontend, backend, DB, agents, QA, security, compliance, CI/CD |
| `loop-engine` | All-in-one loop: chooses planning or development based on gates |
| `prod-gap` | Analyze technical and non-technical product gaps into `plan/PROD-GAP.md` |
| `status` | Quick workspace/product/gate/task snapshot, printed (`STATUS.md` in an older workspace) |
| `doctor` | Health-check runtime and workspace, printed (`DOCTOR.md` in an older workspace) |
| `sync-loop-state` | Reconcile drift across memory, handoff, tasks and gates |
| `release-check` | Pre-production release readiness check, printed (`RELEASE_CHECK.md` in an older workspace) |
| `deployment-plan` | Cloud/LLM/deployment plan into `DEPLOYMENT_PLAN.md` |
| `session-end` | Always-on closeout: memory, handoff and session record (any tool) |
| `session-recall` | Past session search (included in session-start) |
| `memory-review` | Memory curation (included in session-end) |
| `session-start` | Always-on bootstrap: recall and the session manifest (any tool) |
| `frontend-animation` | Core frontend design/motion/3D skill with auto-routed Motion, GSAP, and Three.js/R3F references. The router detects the project DESIGN.md (a project-local visual language file) when one is present. |
| `feature-workflow` | Feature spec folders under `plan/features/` |
| `spec-clarify` | Structured clarification on active feature |
| `spec-checklist` | Spec quality gate before feature-plan |
| `feature-converge` | Post-build drift check vs spec/tasks |
| `ultraplan` | Platform-scale deep planning per sub-product/agent |
| `migrate-import` | Import external workspace memory/skills into product paths |
| `upgrade-loop-engineer` | Safely update tool files while preserving product-state files |
| `agent-builder` | Design/scaffold an AI agent (or agentic/dynamic workflow) as the product itself |
| `agent-development` | Selective architecture, harness, orchestration, eval, recovery, operations, and memory chain for agent products |
| `research-search` | Search arXiv, Research Square, and SSRN to ground claims in evidence |
| `product-council` | Senior role review across strategy, PM, CTO, engineering, design, QA, security, release |
| `product-grill` | Ask hard product questions and track doubts |
| `task-compiler` | Convert plans into tasks, gates, acceptance criteria, and test plans |
| `implementation-planner` | Plan the smallest safe engineering diff before coding |
| `code-reviewer` | Review changes for correctness, tests, maintainability, and risk |
| `qa-validation` | Tests, evals, golden cases, post-development validation |
| `security-compliance` | Product-specific security, privacy, sensitive-data, and compliance reviews |
| `docs` | PRDs, ADRs, runbooks, API docs, handoffs |
| `cicd-release` | CI/CD, staging, rollback, deployment readiness |
| `tool-orchestrator` | Use supporting tools and external references inside the loop |
| `continuous-agent-loop` | Run one chain unattended to a done predicate under a budget, or set up a schedule (`loop schedule`, `loop run`) |
| `issue-triage` | Library: triage a bug or user report; the `triage` route and the `issue-triage` recipe load it |
| `blast-radius` | Library: what a change could break beyond its diff; the review stage loads it on signal |
| `fact-check` | Library: verify each factual claim against primary sources; the `fact-check` route loads it |
| `arena` | Library: settle a design fork by trying variants; plan-stage specialist, needs consent |
| `app-driver` | Core: a proven harness that drives the running app through user journeys; review's screenshots (`loop bundle shot`) and `loop explore` use it |
| `reframe` | Library: a plain description into the field's expert terms and a sharper prompt |

These six (app-driver is core, the other five library) are model-invoked
(`user-invocable: false`), so none is a slash command: the work chain loads them by stage
or signal, and writing one's name with a leading slash inside a `/loop-engine` request runs
it as a named chain, then test and review.
fact-check is the exception: it has its own direct route and runs only the fact-check
stage.

### Agent-development capability pack

`agent-development` routes these complete, on-demand skills; they are not loaded as one
large prompt. The generated `plan/AUTO_AGENT_SKILLS.md` names the exact entrypoints to read.

- Architecture and harness: `agent-architecture-audit`, `agent-harness-construction`,
  `agentic-engineering`, `agentic-os`, `dynamic-workflow-mode`, `agent-payment-x402`
- Orchestration: `autonomous-agent-harness`, `continuous-agent-loop`,
  `dev-team`, `ralphinho-rfc-pipeline`, `team-agent-orchestration`, `team-builder`
- Evaluation and recovery: `agent-eval`, `agent-introspection-debugging`,
  `agent-self-evaluation`, `eval-harness`, `gan-style-harness`, `santa-method`
- Decisions and budgeting: `agent-sort`, `context-budget`, `council`,
  `council-multi-model`, `recursive-decision-ledger`, `strategic-compact`,
  `token-budget-advisor`
- Operations, learning, and memory: `continuous-learning`, `continuous-learning-v2`,
  `enterprise-agent-ops`, `unified-memory`

## Portable Command Mapping

| Command | Skill |
|---------|-------|
| `/setup-loop-engine` | `skills/setup-loop-engine/SKILL.md` |
| `/plan-loop` | `skills/plan-loop/SKILL.md` |
| `/develop-product` | `skills/develop-product/SKILL.md` |
| `/loop-engine` | `skills/loop-engine/SKILL.md` |
| `/prod-gap` | `skills/prod-gap/SKILL.md` |
| `/status` | `skills/status/SKILL.md` |
| `/doctor` | `skills/doctor/SKILL.md` |
| `/sync-loop-state` | `skills/sync-loop-state/SKILL.md` |
| `/release-check` | `skills/release-check/SKILL.md` |
| `/deployment-plan` | `skills/deployment-plan/SKILL.md` |
| `/session-start` | the session manifest, printed |
| `/frontend-animation` | `skills/frontend-animation/SKILL.md` |
| `/feature-new` | `skills/feature-workflow/SKILL.md` |
| `/spec-clarify` | `skills/plan-loop/phases/spec-clarify.md` |
| `/spec-checklist` | `skills/plan-loop/phases/spec-checklist.md` |
| `/feature-converge` | `skills/feature-converge/SKILL.md` |
| `/ultraplan-loop` | `skills/plan-loop/phases/ultraplan.md` |
| `/migrate-import` | `skills/migrate-import/SKILL.md` |
| `/upgrade-loop-engineer` | `skills/upgrade-loop-engineer/SKILL.md` |
| `/agent-builder` | `skills/agent-builder/SKILL.md` |
| `/research-search` | `skills/research-search/SKILL.md` |
| `/continuous-agent-loop` | `skills/continuous-agent-loop/SKILL.md` |

## Adapter Rule

Every tool-specific adapter should be thin:

1. Read `AGENTS.md`.
2. Read the matching file in `skills/`.
3. Execute the command.
4. Record with `loop record handoff`, `loop record memory` and `loop doubts add`.

## Product-Specific Files

This skill pack is reusable. Product specifics live in:

- `plan/main_plan.md`
- `plan/`
- `EVIDENCE_LOG.md`
- `DECISIONS.md`
- `TASKS.yml`
