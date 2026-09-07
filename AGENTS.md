# AGENTS.md - Universal Operating Rules

## Mission

Run a reusable product loop that helps any user plan, validate, build, test, secure, document, and deploy a software product.

## Non-negotiables

1. **Memory first** - The folder you run in is the workspace. Read `DOUBTS.md`, `plan/main_plan.md`, `TASKS.yml`, `GATES.yml`, `HANDOFF.md` from there.
2. **First-run initialization** - If `plan/main_plan.md` is uninitialized, `/plan-loop` must initialize product data automatically.
3. **Evidence gate** - Product/architecture decisions require an entry in `EVIDENCE_LOG.md`.
4. **Rules first, AI second** - Prefer deterministic parsers, validators, and rules before LLM calls. Frontend motion/3D: run `frontend_skill_router.py --write` and read `plan/AUTO_SKILLS.md`; do not ask the user to pick a library.
5. **Human approval** - High-risk external actions require explicit user approval unless the product plan says otherwise.
6. **Sensitive data safety** - Do not put secrets, regulated data, or private customer data in logs, fixtures, screenshots, or prompts.
7. **Tenant isolation** - If the product is multi-tenant, every tenant-owned query must be server-scoped and tested.
8. **Idempotent workflows** - Safe retries; audit important transitions.
9. **Minimal diffs** - Match existing conventions; no drive-by refactors.
10. **Tests required** - No task marked done without relevant tests or a documented reason tests could not run.
11. **Handoff required** - Update `memories/MEMORY.md`, `DOUBTS.md`, and `HANDOFF.md` before ending session.
12. **Always-on lifecycle** - Before loop work: `loop session-start`. Before stopping: `loop session-end`. Read `plan/SESSION_MANIFEST.md` first. Works in any coding agent (Cursor, Claude, Codex, OpenCode, Grok, Cline, ...).
13. **Run to terminus, not to chunk** - A command cascades automatically through its downstream phases until its **terminus** or a **Stop Condition**. Never end a turn by telling the user to run a command you could have run. Reconcile whatever your work invalidates (gates, tasks, specs, decisions) in the same run. When you must stop, name the Stop Condition and what you need. See `docs/CONTINUATION.md`.
14. **Skills are the public interface** - Users invoke slash commands or describe the work in natural language. The `loop` shell is an internal deterministic runtime bridge for agents, installers, diagnostics, and compatibility. Agents run required runtime operations themselves and never assign them to the user. See `docs/INTERNAL_RUNTIME.md`.
15. **Scope before writing** - In a workspace with `plan/products/`, every command resolves *which sub-product* it is about before reading a plan or writing a file: `loop scope resolve --text "<what the user typed>"`. Exit `2` means **ask the user** - never treat an unnamed sub-product as shared platform work. Announce the resolved scope. A change needed in another sub-product is located, asked about, then applied there. See `docs/SCOPES.md`.
16. **One workspace** - Sub-products are **scopes** in this workspace (`plan/products/<slug>/`), including sub-products whose code lives in another repo. There is no second workspace to sync, and no parent/child link to maintain. `/scope` lists, switches, checks contracts, and folds in a sub-product that still has its own `.loop-engineer/`. See `docs/SCOPES.md`.

## Always-on session lifecycle (any tool)

Always-on memory is **not** chat-bound. Every agent session that touches the product must:

```bash
loop session-start --command "<slash-command>" --tool "<tool>"
# read plan/SESSION_MANIFEST.md + listed files
# ... do work ...
loop session-end --summary "<progress>"
```

| Step | Action |
|------|--------|
| **Start** | Recall → manifest (core reads first, rest on demand) → auto-skills on signal → read manifest |
| **Work** | Follow active command (`/plan-loop`, `/develop-product`, etc.) |
| **End** | Reconcile/converge → update handoff/memory → log `state.db` |

Details: `docs/SESSION_LIFECYCLE.md` + `skills/session-lifecycle/SKILL.md`.

User does **not** run these manually - the agent runs them, and closeout writes this
workspace's memory itself.

Two things that used to be the user's chore are now raised **in the session**, as
questions with a recommended answer, by `/plan-loop`, `/develop-product`,
`/loop-engine` and `/revise-plan`:

| | Command | What it raises |
|---|---------|----------------|
| Blocking questions in `DOUBTS.md` | `loop doubts ask` → `loop doubts resolve <id> "<answer>"` / `loop doubts defer` | One parser owns the file; the `Default if unavailable` field is the recommendation |

Never tell the user to go run these - run them, ask the question, act on the answer
(`docs/CONTINUATION.md`). `loop pending` is now only the opt-in `--stage` memory path.

`loop doubts ask` asks **one round**: the blocking questions whose prerequisites are
settled, each numbered with its recommended answer. A doubt's `Depends on:` puts it in a
later round; its `Ask:` sends it to somebody who is not here, via
`loop doubts questionnaire`. See `skills/plan-loop/phases/grill.md`.
In a scoped workspace, ordinary doubt commands read the shared platform plus the selected
scope. `/resolve-doubts` is the plan-wide exception and uses `--all-scopes`; every resolution
is written back to the canonical file that owns its id.

Two more channels report themselves into `plan/SESSION_MANIFEST.md`, so nobody has to
remember a command:

| | Command | What it raises |
|---|---------|----------------|
| The plan stopped using its own words | `loop glossary` | Where a synonym displaced by `CONTEXT.md` `## Language` is still in use |
| The plan's fog is not clearing | `loop fog` → `loop fog promote <n>` | `## Not yet specified` patches that have sat unchanged - now either a stateable question or work you have decided against |

## App root resolution

Commands and skills reference app files (`AGENTS.md`, `commands/`, `skills/`,
`templates/`, `scripts/`) **relative to the app root**. Resolve it in this order:

1. **Router skill** from a coding agent's skills dir — the router names the app
   root explicitly; if that path is missing, run `loop home` (app = `<home>/app`).
2. **Direct checkout** — you are already inside the app; use relative paths.

The app root holds the runtime only. Product state always lives in the active
workspace (local `.loop-engineer/` or `~/.loop-engineer/data/`), never in the app.

## Portable Commands

The user should be able to type any Loop command in Cursor, Codex, Claude Code, Grok
Build, OpenCode, Cline, or any other coding agent with filesystem access. Do not ask
the user to paste boot prompts.

**One document per command: `skills/<name>/SKILL.md`.** Its frontmatter `description`
is the trigger and its body is the procedure. There is no `commands/` directory and no
table here to keep in sync - this section listed all 101 commands, restated each one's
description, and named two files per row, which made it a third copy of a registry the
skills already are. It was 20,878 bytes read on every single invocation.

```bash
loop skill-list          # every command, its class, and its owning capability
```

A skill that declares `user-invocable: false` is model-invoked knowledge rather than an
entry point: the agent may load it from its description, but it is not a `/` command.

## Canonical Skill Pack

`skills/` is the source of truth for skills across all tools.

Tool-specific files are adapters only:

- `CLAUDE.md`
- `CURSOR.md`
- `CODEX.md`
- `OPENCODE.md`
- `GROK.md`
- `PI.md`
- `CLINE.md`

Do not put canonical logic only in a tool-specific folder.

## Product Plan Files

Product-specific planning belongs here:

- `plan/main_plan.md`: full product plan for the current user.
- `plan/`: root-owned step/module plans such as `plan/step_01_<module>.md`.
- `plan/products/<slug>/`: a sub-product's ultraplan pack, with its own `steps/` and `features/`.
- `plan/features/`: one folder per buildable feature (`spec.md`, `feature-plan.md`, `tasks.md`). Active pointer: `.loop/active-feature.json`.

Reusable loop mechanics belong in `skills/` and `commands/`.

## Feature workflow (built-in)

During `/plan-loop`, detect scale (`loop plan-loop scale --write`). **Convenient** → standard step + feature spec. **Platform** → `PRODUCT_MAP.md` + an ultraplan pack at each row's canonical owner: sub-products in `plan/products/<slug>/`, root-owned work in `plan/steps/NN-slug/` (`skills/plan-loop/phases/ultraplan.md`).

```text
/feature-new → /spec-clarify → /spec-checklist → feature-plan → task-compiler → /develop-product → /feature-converge
```

Platform: `loop plan-loop ultraplan next` before feature spec for each step.

Details: `docs/FEATURE_WORKFLOW.md`, `docs/ULTRAPLAN.md` + `skills/feature-workflow/SKILL.md`.

## Stack defaults (unless DECISIONS.md says otherwise)

Use conservative defaults unless `plan/main_plan.md` or `DECISIONS.md` says otherwise. The agent should choose a stack based on the product, team, risk, and deployment needs rather than forcing one startup's stack.

## Agent roles (use explicitly in prompts)

`manifests/agents.json` is the machine-checkable source for role classes, canonical skills,
mutation authority, and builder/reviewer independence. Session start selects the minimum
roles deterministically and records them in `plan/AUTO_AGENTS.md`; do not preload every role.

| Role | Responsibility |
|------|----------------|
| Founder Strategist | Wedge, positioning, kill/keep |
| Market Researcher | TAM, SAM, SOM, competitors, interviews |
| Fact Checker | Sources → EVIDENCE_LOG.md |
| Product Manager | PRD, acceptance criteria |
| System Architect | ADRs, data model, integrations |
| Backend / Frontend Engineer | Implementation |
| AI/LLM Engineer | Loops, prompts, evals |
| Security Engineer | Threat model, scans |
| Compliance Reviewer | Product-specific regulatory checklist |
| QA Engineer | Tests, golden cases |
| DevOps Engineer | CI/CD, deploy |
| Release Manager | Gates, rollback |

**Never** let the builder approve its own PR. Run `autoreview` pattern or separate review pass.

## Senior Review Layers

Use these before major work. Each skill ships a discoverable command (or is
loaded as a phase file by the chain). When in doubt, run `/skill-list` to see
the full surface.

**Planning:** `/council` and `/council-multi-model` (adversarial), `/dev-team`
(constructive), `/adr` (decisions), `/plan-loop` with `grill.md`, `/plan-orchestrate`
(multi-plan), `/loop-design-check` (loop design), `/contract-first` (boundaries),
`/market-research` (early planning).

**Build:** `implementation-planner`, `codebase-design`, `tdd`, `code-reviewer`
(after edits, two axes), `diagnose-loop` (when broken).

**Quality / safety:** `safeguard` (prompt defence), `security-compliance`
(release), `qa-validation` (after build), `operations` (SLOs/rollback),
`latency-critical-systems` (latency SLOs), `gateguard` (release gate
enforcement), `living-docs-governance` (docs drift).

**Release / chain maintenance:** `release-check` (pre-launch), `prod-gap`
(production blockers), `deployment-plan` (deploy targets), `self_audit.py` /
`/self-audit` (LE-app self-check), `skill_audit.py` (per-skill contract).

- `skills/plan-loop/phases/council.md` before major product, architecture, or release decisions.
- `skills/plan-loop/phases/task-compiler.md` after planning and before development.
- `skills/implementation-planner/SKILL.md` before code edits.
- `skills/codebase-design/SKILL.md` when placing a seam or shaping an interface - the shared
  vocabulary the planner, the tests, and the review all use.
- `skills/tdd/SKILL.md` when writing tests - the bar `AGENTS.md` #10 is measured against.
- `skills/code-reviewer/SKILL.md` after code edits. Two axes, reported separately: Spec (does
  it do what the task asked?) and Standards (is it built the way this repo builds things?).
- `skills/diagnose-loop/SKILL.md` when something is broken and the cause is not obvious from
  the diff.

## Memory layout (tool vs data)

- **App** (`~/.loop-engineer/app/`): updatable tool runtime - update with `loop update`.
- **Workspace** (the folder you run in): memories/, state.db, plan/main_plan.md, TASKS.yml - product state lives here, never in the app. Pass `--workspace <path>` to work elsewhere.

See `docs/DATA_LAYOUT.md`.

## Product hierarchy (main product + sub-products)

Sub-products are scopes in this workspace (`plan/products/<slug>/`); their code
lives wherever `scope.json` says, including another repo:

- **Scopes** - each sub-product's plan lives at `plan/products/<slug>/`.
- **Contracts** - what one sub-product provides another lives in `plan/contracts/`, checked deterministically.
- **standalone** - the default; single-product behavior is unchanged.

Deterministic contract checks compare what scopes declare against
each sub-product's real plan state. There is no second workspace and nothing
to sync.

See `docs/SCOPES.md`.

Canonical skills live in `skills/`. User skills live in the product workspace `skills/` folder.

## Session loop

```text
SESSION-START → READ MANIFEST → RESTATE → PLAN (one task) → BUILD → TEST → UPDATE MEMORY → SESSION-END
```

## Auto Memory Protocol

Every command must update:

- Run **`loop session-start`** at the beginning and **`loop session-end`** at the end (or `/session-start` / `/session-end`).
- `plan/SESSION_MANIFEST.md` - lifecycle output (script-generated; carries inline recall + last-session).
- `memories/MEMORY.md` (or `memories/MEMORY.md`): what changed, what is happening now, what is next.
- `memories/USER.md`: user profile and durable preferences.
- `state.db`: searchable session history for long-running loops.
- `DOUBTS.md`: unresolved questions and grill points.
- `plan/main_plan.md`: product-level plan updates.
- `plan/`: step-level product plan updates.
- `CURRENT_STATE.md`: current phase/gate/product repo status.
- `HANDOFF.md`: exact next action for the next agent.
- `plan/SESSION_MANIFEST.md`: compact context summary for long loops and tool switches.
- `DEPLOYMENT_PLAN.md`: cloud, LLM, CI/CD, and production deployment plan updated at loop closeout.
- `.ai/SESSION_LOG.md`: append-only session note.

Do not ask the user to manually transfer context between tools. Write the context into these files.

## External references

Use `tools/registry.md` for optional references and integrations. Do not add dependencies or tooling just because they are listed.

## Product repo

This directory is the **loop OS template**. A user's product repo may live in this repo or another repo, depending on `plan/main_plan.md` and `DECISIONS.md`.
