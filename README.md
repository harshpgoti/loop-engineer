# Loop Engineering OS

**Loop engineering, not prompt engineering.** A durable, open-source operating system for planning and building products across Codex, Claude Code, Cursor, Grok Build, OpenCode, and any other coding agent.

The public interface is the skill layer: type `/plan-loop`, `/develop-product`,
`/loop-engine`, or describe what you want in your coding agent. The installed `loop`
executable is an internal deterministic runtime bridge used by those skills; normal users
do not operate the product through a terminal CLI. See
[`docs/INTERNAL_RUNTIME.md`](docs/INTERNAL_RUNTIME.md).

## Three master loops

| Loop | Skill / command | Purpose |
|------|-----------------|--------|
| **Step 1 - Planning** | `/plan-loop` or skill `skills/plan-loop` | Initialize product → brainstorm → fact-check → PRD → architecture → task breakdown |
| **Step 2 - Build** | `/develop-product` or skill `skills/develop-product` | Implement → review → QA → security/compliance → CI/CD → deploy |
| **All-in-one** | `/loop-engine` or skill `skills/loop-engine` | Route between planning, task compilation, development, QA, and release gates, or run a work chain from your words |

Everything else in this repo (AI-agent-development scaffolding, research search, feature specs, frontend animation, deployment, release checks, ...) is auto-detected and wired into these three - see [`docs/PROCESS.md`](docs/PROCESS.md) and the full command table in [`AGENTS.md`](AGENTS.md).

## How the master commands run

Each master command is a router. A deterministic script reads the workspace - plan state,
doubts, tasks, gates, the source tree, the verification ledger - and puts one phase line
on the page a session start prints. The command loads that phase's file, finishes it,
recomputes, and continues until its terminus or a named Stop Condition. Every run opens
with `loop session-start` and closes with `loop session-end`, which is what keeps memory
durable across tools.

### 1. `/plan-loop` - planning

| Phase | Runs when |
|---|---|
| grill | the plan is uninitialized, or pivoting |
| resolve-doubts | a blocking doubt can be answered now |
| council | an open decision records two or more options |
| ultraplan | platform scale with an incomplete step |
| spec-clarify / spec-checklist | the active feature spec is missing, open, or unchecked |
| task-compiler | the spec is ready: AC-numbered acceptance, files, size caps |

Terminus: tasks compiled and a go/no-go for build.

### 2. `/develop-product` - build and release

| Phase | Runs when |
|---|---|
| clarify | a blocking doubt can be answered now |
| scaffold | there is no source tree yet |
| implement | a task is active - plan the diff, `loop plan-check`, build, `loop test` |
| test | a QA task, or built but not verified for the current source |
| converge | verified - drift, caps, duplicates, independent review, `loop verify done` |
| evaluate | eval cases exist and the score is stale or regressed |
| release / deploy | every task done - prod-gap, security, CI/CD, then approved deployment |

Terminus: the build slice is complete, verified, reviewed and converged.

### 3. `/loop-engine` - all-in-one

Routes to the planning branch while plan gates are blocked, and carries straight on into
the build branch when they pass. Needs-a-decision blocks, unsatisfied contracts between
sub-products and blocking doubts are worked first.

Words that describe the work route to a **work chain** instead: its stages run in order,
each closed by recorded evidence, until the last offered stage is done or a Stop
Condition fires. A deploy stage always stops once for your approval, and goes to prod
only when you name it (`skills/loop-engine/chain.md`).

### 4. `/revise-plan` - correct an existing plan

Loads the full plan surface, routes each stated fact to the file that owns it, reopens any
gate the change invalidates, and records the revision - instead of re-running grill.

## What loads, and when

Every skill stays; not every skill sits in every session. A skill description in front
of the model on every run is paid for on every run, and a large menu is itself a failure
mode - gains from skills halve past three per task, and self-generated or heavyweight
skills made tasks worse ([SkillsBench](https://arxiv.org/abs/2602.12670)).

| Tier | What it is | How it loads |
|---|---|---|
| **Core** (39) | Entry points and the skills most runs need | Listed in every harness with its description |
| **Library** (93) | Everything else, none removed | A phase file names it; the session manifest matches its signals against your words and the active task; or `loop skills find "<need>"` |

`manifests/skill_triggers.json` holds the split and the signals. Each harness gets the
cheapest install it supports: Claude Code hides library descriptions and keeps `/name`
typable (`disable-model-invocation`), slash-command harnesses keep every command with a
one-line description, and natural-language-only harnesses get core routers only.

## Quick start (any agent)

### One-liner install (GitHub)

**Windows:**

```powershell
irm https://raw.githubusercontent.com/harshpgoti/loop-engineer/main/install.ps1 | iex
```

**macOS / Linux:**

```bash
curl -fsSL https://raw.githubusercontent.com/harshpgoti/loop-engineer/main/install.sh | bash
```

Then open your agent in `%USERPROFILE%\.loop-engineer\app` (Windows) or `~/.loop-engineer/app` (macOS/Linux) and run `/plan-loop`.

Full install options: [`docs/INSTALL.md`](docs/INSTALL.md).

### Or install as a plugin (no install script)

**Claude Code** (or `/plugin install loop-engineer --marketplace harshpgoti/loop-engineer` inside a session):

```bash
claude plugin install loop-engineer --marketplace harshpgoti/loop-engineer
```

**Codex:** `codex plugin marketplace add harshpgoti/loop-engineer`, then `codex plugin add loop-engineer@loop-engineer`.

**Cursor and Grok Build:** import `https://github.com/harshpgoti/loop-engineer` as a plugin marketplace. The Grok CLI picks up the Claude Code plugin by itself.

**claude.ai (chat, Projects, Cowork):** Customize > Plugins > Add > Add marketplace, enter `harshpgoti/loop-engineer`, turn on Sync automatically, then install `loop-engineer`. This puts it on your account, so Claude Code gets it too wherever you sign in. A command-line install stays on one computer and never reaches chat or Projects.

Details and what the plugin adds: [`docs/DISTRIBUTION.md`](docs/DISTRIBUTION.md#plugins-claude-code-codex-cursor-and-grok-build).

### Manual central-tool setup

```text
Main/
├── loop-engineer/
└── product/
```

Open the agent in `loop-engineer/`, then register the product workspace once:

```text
/setup-loop-engine
```

Use:

```text
/setup-loop-engine
/plan-loop
/develop-product
/loop-engine
```

Agents should interpret these commands by reading `skills/`. On first run, `/plan-loop` initializes the user's product data automatically into `plan/main_plan.md`, `plan/`, `memories/MEMORY.md` and `TASKS.yml` - all inside the workspace data root, never inside the tool repo.

In central-tool setup, those product files are written to the registered product workspace, not into `loop-engineer/`.

Tools that do not auto-read repository instructions use `AGENTS.md` directly.

For install/copy instructions, see [`docs/INSTALL.md`](docs/INSTALL.md).
For central-tool vs embedded setup, see [`docs/DATA_LAYOUT.md`](docs/DATA_LAYOUT.md).
For data layout and auto-detection, see [`docs/DATA_LAYOUT.md`](docs/DATA_LAYOUT.md).

## Memory layer

Loop keeps planning documents in `plan/`. A routine skill in a fresh workspace
creates `memories/MEMORY.md`. Setup adds the main plan and the record,
`TASKS.yml`. Preferences, context and extra reports appear only when supplied
or needed. The page a session start prints lists what to read for this task.

The first invocation after an upgrade checks for unused starter templates and
older generated reports. See [session cleanup and recovery](docs/SESSION_LIFECYCLE.md#cleanup-and-recovery).

| File | Purpose |
|------|---------|
| `CONTEXT.md` | Standing constraints, conventions, and `## Language` - the product's own words |
| `TASKS.yml` | The record: the backlog and the stop/go gates, and on each task how far it is, what blocks it, and the decisions, open questions and source-backed findings made on the way, one line each |
| `TASKS_ARCHIVE.yml` | What is finished, a few lines each |
| `plan/main_plan.md`, `plan/main_plan/` | The product plan, and its strategy sections read on demand |
| `plan/` | Per-step product plans |
| `memories/MEMORY.md` | Human-mind progress: what happened, what is happening, what is next |
| `memories/USER.md`, `memories/SOUL.md` | Optional user preferences, and agent voice for this product |

A session starts from `CONTEXT.md` and the page `loop session-start` prints: where the work
stands, what blocks it and what needs a decision. Entries are read by id and written by
command, and finished ones move to `TASKS_ARCHIVE.yml` by code at every start, so no agent ever
reads a long file to shrink it ([`docs/DATA_LAYOUT.md`](docs/DATA_LAYOUT.md)). A workspace made
before this layout keeps its separate files (`HANDOFF.md`, `DECISIONS.md`, `DOUBTS.md`, ...)
and works as before, until its owner converts it with `loop migrate workspace`.

## Always-on session lifecycle

Every agent session that touches the product runs the internal lifecycle, in any tool:

```bash
loop session-start --command "<slash-command>" --tool "<tool>"
# read the page it prints
# ... do the work ...
loop session-end --summary "<progress>"
```

These are internal runtime calls shown for maintainers; the user does not run them. This is
what makes memory durable across chat sessions and tool switches - see
[`docs/SESSION_LIFECYCLE.md`](docs/SESSION_LIFECYCLE.md). The agent runs it, not the user.

## Done means verified

A task is not done because an agent said so. `loop test` records every run with a
fingerprint of the source it ran against, and `loop verify done <task>` is the only way a
task closes: it needs a green run for the current source, or a written reason tests could
not run. The build router sends built-but-unverified work back to `test`, `/commit` runs
`loop check` (credential values, unscoped tenant queries, diffs over the task's cap,
untested source), and where hooks are installed an existing test cannot be edited to get
green. A red test is a finding; stopping with a named blocker is a successful outcome.

## Questions get asked, not queued

Three things used to sit in a file waiting for someone to remember them. All three are now
raised in the session, with a recommended answer, by `/plan-loop`, `/develop-product`,
`/loop-engine` and `/revise-plan`.

**Doubts are asked in rounds.** A doubt can declare what it waits on:

```markdown
### DQ-009: Which PMS do we integrate first?
- **Status:** open
- **Blocking:** yes
- **Depends on:** DQ-005
- **Default if unavailable:** Whichever the design partner already runs.
```

Without that line this gets asked in the same breath as DQ-005, and the only honest answer is
"ask me again once I have a partner". With it, the round holds DQ-009 back and says what it is
waiting on. Answering **or deferring** DQ-005 advances the frontier - going with the default is
a decision. A prerequisite written only in prose gets caught by `loop doubts lint`.

**Questions that are not yours to answer leave the critical path.** Mark one
`- **Ask:** the clearinghouse rep` and `loop doubts questionnaire` writes their questions out as
a document to send, with the assumption we proceed on if nobody replies.

**A parent product's disagreements** are derived fresh every session from both plans and asked
the same way, never queued. See [`docs/SCOPES.md`](docs/SCOPES.md).

## What the plan knows it does not know

A plan has three kinds of unknown, and each has somewhere to live:

| | Where | |
|---|---|---|
| A question you can state | A doubt (`DOUBTS.md`) | Asked in rounds, with a recommendation |
| A decision you can see coming but cannot yet phrase | `plan/main_plan.md` → `## Not yet specified` | Timed; chased once it stops clearing |
| Work you have ruled out | `plan/main_plan.md` → `## Out of scope` | Never graduates - stops it being re-suggested |

The test for the middle one is whether you can **state** it precisely now, not whether you can
answer it. Fog is meant to clear, so it is timed from when the patch first appeared: after 28
days the session manifest says so, and the active planning command either promotes it to a
real question or records it as work deliberately ruled out.

## The product's own words

`CONTEXT.md` gets a `## Language` section: one opinionated name per concept, and the synonyms
it displaces.

```markdown
**Denial**
A claim the payer adjudicated and refused to pay.
_Avoid_: rejection, decline
```

The internal glossary validator counts where a displaced synonym is still used across the plan, most-entrenched
first, and surfaces it in the session manifest. It **reports and never rewrites** - when two
words turn out to name different things the answer is two definitions, not a rename, and that
call is yours.

## Use in your coding agent

In order of a real product journey - every command works the same in Cursor, Claude Code, Codex, OpenCode, Grok Build, or any other coding agent with filesystem access.

### 0. Set up once

```text
/setup-loop-engine            # registers this workspace and seeds starter files
/migrate-import               # imports memory/skills from another tool when needed
```

### 1. Plan - `/plan-loop`

```text
/plan-loop
/plan-loop an AI receptionist for dental clinics that answers calls and books appointments
```

Initializes the product on first run (asks name, target user, problem, first step, deployment targets), then: grill → product council → fact-check → PRD → architecture → feature spec → task compiler. Auto-detects platform-vs-convenient scale and routes `/ultraplan-loop` when needed.

Grilling happens in **rounds**. Each round is the set of questions whose prerequisites are
already settled, numbered, every one carrying a recommended answer. Questions that depend on
an answer you have not given yet wait for the next round instead of being asked early - see
[Questions get asked, not queued](#questions-get-asked-not-queued).

### 2. Build - `/develop-product` (alias: `/develop-product`)

```text
/develop-product
```

Builds from the approved plan, one task at a time: implementation plan → smallest safe diff → tests → code review → QA → security/compliance → docs → prod-gap. Frontend motion/3D and AI-agent work auto-route to the right built-in skills.

Code review runs on two axes reported separately - **Spec** (does it do what the task asked?)
and **Standards** (is it built the way this repo builds things?) - because a change can pass
either while failing the other. A red test whose cause is not obvious routes to
`/diagnose-loop`.

### 3. All-in-one - `/loop-engine`

```text
/loop-engine
/loop-engine a marketplace for local tutors with escrow payments
/loop-engine build the login feature and ship it   # implement -> test -> review -> security -> deploy-prep -> deploy
/loop-engine fix: checkout returns 500             # diagnose -> test -> review -> security
/loop-engine security review before launch         # security -> deploy-prep
/loop-engine develop -> QE -> security -> deploy preparation -> if env available then ask for deployment as well
```

The primary entry point: routes between planning and development based on gates - give it an idea and keep re-running it.

Describe the work and it routes your words to a **work chain**: ordered stages, each loading
at most three skills and closed only by recorded evidence - a green `loop test`, a review
verdict, a clean `loop release-check` - never by the agent saying so. Arrows with two or
more stages, or "then" with three or more, run the stages as typed; otherwise your words
pick a recipe. Test and review always follow a code stage, ahead of any deploy typed after
it, and deploy-prep always comes before deploy. Deploy is offered when
`DEPLOYMENT_PLAN.md` names a provider and an environment, or when you say ship it ("don't
deploy" skips it); either way it stops once for your approval, and prod only when you name
it. "continue" resumes the chain in a later session but never counts as that approval.
Words that match nothing get a menu: answer with a recipe name. A schedule phrase ("every
night", "while I sleep", "overnight,") sets up a scheduled job only beside something Loop
runs, such as tests, evals, triage, checks, CI, PRs, reviewing code or the plan's next
tasks ("overnight, build the next three tasks"). The job then wins over doing that work
now: "every night review the code" sets up a job, unless the schedule is negated ("don't
schedule it, just review the code every night" reviews now). Otherwise the rest of the
request picks the chain ("while I sleep, refactor the parser" refactors), and a bare
"every night" gets the menu. With a named skill, as in "every morning /blast-radius", the
skill runs now and the route adds `also matched: automation`, so the agent asks which you
meant. "don't stop until the tests pass" runs fix-bug until they pass. Asking what a change
could break ("what could this change break") reviews it with blast-radius loaded; a plain
"what could this break?" is answered as a question. The stage comments above assume a
folder with code; in an empty folder a chain that builds gets a plan stage first. Ask to see the route first and the agent shows it with
`loop skills chain --text "<your words>"`, a dry run.

### Ask, revise, unblock

```text
/ask-loop             # answer a question about the plan or the build from full context - read-only, cites sources
/revise-plan          # correct or extend an existing plan; routes the edit to the right file
/plan-reconcile       # reconcile a reform across every file it touches; retire dead planning
/resolve-doubts       # clear every open blocker plan-wide, then give a go/no-go for development
/diagnose-loop        # something is broken: build a loop that goes red on it, then hypothesise
/eval-loop            # score the product's golden cases, catch regressions, let the failures pick the next task
```

`/diagnose-loop` refuses to theorise before it can name one command it has already run that
drives the real code path and asserts the symptom. `/eval-loop` also runs itself after any
change to agent behaviour - a prompt, a model, a tool definition - which unit tests cannot see.

### Product & planning helpers

```text
/agent-builder        # design/scaffold an AI agent as the product - auto-activates in /plan-loop + /develop-product
/research-search      # search arXiv / Research Square / SSRN
/market-research      # TAM/SAM/SOM, competitors, interviews, positioning, kill criterion
/competitive-platform-analysis  # structured competitive analysis (direct / indirect / substitute)
/grill                # the structured interview (66 questions, 11 categories) behind /plan-loop
/feature-new          # create and activate a numbered feature spec
/spec-clarify         # structured clarification on the active feature spec
/spec-checklist       # spec quality gate before feature-plan
/feature-converge     # post-build drift check vs spec/tasks
/feature-workflow     # full per-feature pipeline: spec -> clarify -> checklist -> feature-plan -> tasks
/ultraplan-loop            # deep per-step planning for platform-scale products
/frontend-animation   # route to built-in GSAP / Motion.dev / 3D skills
/dynamic-workflow     # design a task-local harness (Objective, Inputs, Loop, Eval, Handoff, Human_gate)
```

### Decisions & critique

```text
/council              # four-voice council (Architect / Skeptic / Pragmatist / Critic) for ambiguous decisions
/council-multi-model  # external-model critique on a council decision, with provider labels and consent
/dev-team             # preset four-persona parallel review (PM / Architect / Developer / QA)
/adr                  # capture an architectural decision as a durable ADR
/decision-ledger      # append a revisit to the recursive decision ledger
/recursive-decision-ledger  # record prior winner, fresh evidence, search space, and outcome
```

### Onboarding an existing codebase

```text
/codebase-onboarding   # 4-phase recon -> architecture -> conventions -> ONBOARDING.md
/inherit-legacy-style  # codify a hand-written legacy codebase's style into .ai-style-rules.md
```

### Design & build review

```text
/api-design        # REST/HTTP conventions: resources, status codes, error envelopes, versioning
/error-handling    # map internal exceptions to the public error envelope; typed errors
/contract-first    # canonical cross-boundary contracts (OpenAPI / AsyncAPI / JSON Schema)
/loop-design-check # 5-failure-mode review of a closed loop's design
/latency-critical-systems  # p99 budget, hot path, profile before/after, CI regression test
/safeguard         # prompt-defense baseline for skills/agents that handle user input
/gateguard         # enforce a release gate as a machine-verifiable Stop hook
/strategic-compact # suggest /compact at phase boundaries, not token thresholds
```

### Code quality (build-time)

```text
/code-simplifier         # read-then-edit refactor that preserves behavior
/comment-analyzer        # verify comment accuracy/staleness (Inaccurate / Stale / Incomplete / Low-value)
/performance-optimizer   # algorithmic complexity + Web Vitals + bundle analysis, profiled
/refactor-cleaner        # dead-code hunter (knip / depcheck / ts-prune); SAFE / CAREFUL / RISKY
/type-design-analyzer    # score type design (Encapsulation / Invariant / Usefulness / Enforcement)
/pr-test-analyzer        # test quality not count; Critical / Important / Nice-to-have gaps
/harness-optimizer       # eval-driven harness tuning via pass@k / pass^k
/agent-eval              # head-to-head agent comparison on a YAML task suite in isolated worktrees
```

### Specialized release reviews

```text
/qa-validation           # unit, integration, E2E, golden, schema, tenant-isolation checks
/security-compliance     # secrets, sensitive data, tenant isolation, audit logs, prompt injection, IDOR
/data-engineering        # data models, migrations, pipelines, quality, lineage, retention
/ml-engineering          # dataset versioning, training, evaluation, registry, inference, rollback
/operations              # observability, SLOs, incident response, backups, capacity, recovery
/living-docs-governance  # detect docs/code drift; deterministic checks; drift report + tasks
/network-architect       # subnets, firewall rules, DNS, load balancers, VPN, ingress design
/network-troubleshooter  # read-only OSI-layer diagnosis with evidence-based root cause
/network-config-reviewer # audit running network device config (SSH, SNMP, AAA, Telnet, HTTP)
```

### Dev tooling (uses .loop/dev_config.json)

```text
/lint      # run the project's linter
/test      # run the project's test suite
/format    # format the project
/commit    # commit only the paths you name (--path), with a conventional-commits message
```

### Docs, retrieval & orchestration

```text
/docs               # create/update product docs (plans, PRDs, ADRs, runbooks, release notes)
/handoff           # read the hand-off, or record one, at any chain transition
/learn-curator     # promote eligible observations to staged records (runs at /session-end)
/revise-skill      # revise an existing skill's SKILL.md safely: checklist, audit, tests, minimal diff
/iterative-retrieval       # three-round retrieval loop; each round refines the query
/plan-orchestrate         # coordinate a multi-plan DAG run; emit ORCHESTRATION_LOG.md
/parallel-execution-optimizer  # decide sequential vs parallel for a multi-step task; emit a plan
/dashboard-builder        # self-contained HTML dashboard from a YAML spec (no JS frameworks, no CDN)
```

### Big product split into sub-products

A product too big for one folder gets a main folder with the master plan and sub-product
folders that plan and build on their own - each with its own `.loop-engineer/`:

```text
main-product/
├── .loop-engineer/            THE workspace - master plan + every sub-product's plan
│   └── plan/products/auth/    one sub-product: prd, steps, features, TASKS, GATES, DOUBTS
├── services/auth/             its code (or another repo entirely - scope.json says where)
└── apps/portal/
```

Sub-products under the main folder are found automatically. For one in another repo, tell
the agent “link ../billing as a sub-product” while using `/product-tree`. Working inside a sub-product still uses that
sub-product's workspace - the difference is that the main plan can now see them, and says
when a sub-product's plan contradicts it (conflicting cloud, datastore, or decision;
unmapped sub-product; missing contract). Corrections are **staged** into the sub-product
for approval, never written into it. Single-product workspaces are unaffected.

```text
/product-tree         # roles, roll-up, and where a sub-product's plan contradicts the master plan
```

A row typed `sub-product` in `plan/PRODUCT_MAP.md` is a statement that the work will live
from the row title (which is what `map_id` binds on), seeds the workspace, hands over the
row's step plan so it does not re-plan from nothing, and links both ends. It reports the
main-product tasks carrying the gate the row declares - and does not move them, because
the new workspace compiles its own.

### One workspace instead of many

The layout above gives every sub-product its own workspace, and everything that keeps the
two ends agreeing is a bridge across that boundary. A sub-product needing something from
*another* sub-product has no channel at all - it can only be reported as two plans
disagreeing.

The alternative is one workspace, with each sub-product as a **scope**:

```text
main-product/
├── .loop-engineer/plan/products/auth/     plan, tasks, gates, doubts - all of it here
├── .loop-engineer/plan/contracts/         what auth provides, and who consumes it
├── services/auth/                         its code
└── apps/portal/
```

Everything is run from the main folder, naming the sub-product in the command:

```text
/plan-loop start working on auth product
/develop-product continue the portal checkout flow
/scope                              # which sub-products exist, and which one is active
/scope check auth and portal            # contracts, blockers, cycles across sub-products
/scope absorb the auth-service folder   # fold its own workspace into this one
```

Or just say it: "work on the portal checkout flow", "merge the auth sub-product into the
main workspace".

A portal task can now be `blocked_by` an auth task, and a contract has one provider and
real consumers - so nothing needs syncing. Sub-products in **another repo** stay
federated, exactly as above. `/scope absorb` migrates an existing one and
`/scope eject` reverses it.

Details: [`docs/SCOPES.md`](docs/SCOPES.md)

Details of the federated model: [`docs/SCOPES.md`](docs/SCOPES.md)

### Deploying, and knowing what you created

`/develop-product` reaches deployment on its own once the release gate passes and the
plan names a real cloud - or say **"lets deploy this"** to go there now.

```text
/deploy                      # deploy the chosen environment to the chosen cloud
/deploy to staging
what did we create in AWS?   # the inventory, per environment
what can I delete?           # dev resources that have outlived their reason
```

Two things make it safe to repeat. It **reads the provider's current official docs**
before running any command rather than deploying from memory, and it **records every
resource the moment it is created** - what it serves, which sub-product, which
environment, and the command that removes it:

```text
| ID    | Env | Provider | Service | Resource       | Purpose               | Scope  |
| R-001 | dev | aws      | ECS     | denial-api-dev | denial engine API     | denial |
| R-002 | dev | aws      | RDS     | denial-db-dev  | application database  | denial |
```

That is what makes a temporary environment findable later. `dev` rows are treated as
disposable and are the ones offered for teardown; `prod` and `staging` never are.
Creating and deleting both stop and ask first - one question listing everything, with
costs, not a prompt per resource.

Details: [`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md)

### Operations & maintenance

```text
/status               # snapshot: workspace, gate, task, blockers, next command
/doctor               # health-check runtime + workspace
/prod-gap             # launch-gap analysis into plan/PROD-GAP.md
/sync-loop-state      # reconcile MEMORY / HANDOFF / TASKS / GATES drift
/deployment-plan      # write or refresh DEPLOYMENT_PLAN.md
/release-check        # pre-production readiness check
/session-start         # durable context summary before long runs or tool switches
/migrate-import       # import another tool's data after setup; add --scan to classify arbitrary files by content
/upgrade-loop-engineer  # update tool files without touching product data
/config-gc            # walk the workspace for env vars / flags / config entries no longer referenced
/automation-audit-ops # audit every automation (CI, hooks, scripts, schedules) for stale, unowned, or risky ones
/continuous-agent-loop  # run one chain unattended to a done predicate, or set up a scheduled job (loop schedule, loop run)
/codehealth-mcp       # code-health snapshot: lint debt, coverage, churn, dep freshness, doc coverage
```

### Maintaining the chain itself

```text
/self-audit       # walk the LE app's own state: policy consistency, reachability, budgets
/roles           # list every role: class, model tier, skills, hand-off targets, independence
/skill-list      # list every skill: class, owning capability, activation paths
/agent-sort      # classify skills/commands/agents as DAILY vs LIBRARY with evidence tables
/skill-scout     # before creating a skill, search local + adjacent ecosystems; vet externals
/hookify-rules   # turn a one-off hook event into a reusable rule; verify before adoption
/chain-bench     # inventory of the chain's size - not a quality score
/bench-history   # record and diff chain benchmarks over time; trend deltas vs prior snapshot
/chain-catalog   # render the full chain surface as a single Markdown catalog page
/harness-catalog # consolidate per-coding-agent harness JSON into one discoverable view
/onboard         # print/open the Loop Engineer contributor onboarding guide
/conversation-analyzer  # mine session transcripts for corrections, repeated mistakes, injection attempts
```

### Verification, checks and evals (agents run these, not you)

```text
loop test                      # run the configured tests and record the result against the current source
loop tests impacted            # the tests that cover the files you changed
loop verify done <task>        # close a task, citing the green run (or --waiver "<why>")
loop plan-check --plan <file>  # what an implementation plan names that the spec never does
loop check                     # executable constraints on the working tree, accepted checks included
loop correct "<what>" --class <slug>  # record a correction; a class seen twice prompts a check
loop checks prove <id> --revert <sha> --fresh <patch> # prove a check in plan/CHECKS.json on the commit that held the mistake
loop checks propose <id>       # park it for a person: loop pending approve <act> accepts it
loop checks sweep --write      # queue each accepted check's oldest baseline site for the drift-sweep job
loop features check            # validate plan/FEATURE_MAP.md, the features as a user reaches them
loop bundle write              # the evidence bundle the fresh review reads first; loop bundle shot adds screenshots
loop eval skill gate           # no hard rule leaves a skill without a covering case (CI runs it)
loop eval routing              # Loop's golden routing phrases, scored per recipe
loop queue list                # the intake queue: agent lane and person lane; only you close or drop an item
loop explore --url <url>       # seeded walks over the feature map against staging; each failure queues a bug
loop mutation                  # mutation score for the task's tests, when a mutator is configured
loop skills find "<need>"      # the skill for a need, core or library
loop hooks install             # hard enforcement hooks where the format is verified (Claude Code, Cursor)
loop providers --tool <tool>   # whether review and council run on a second provider
loop probe                     # which context-file lines agents actually use, from the trace
```

### Session lifecycle (agents run these, not you)

```text
/session-start        # recall, manifest, auto-skills; normally automatic
/session-end          # memory review and state history; normally automatic
/session-recall       # recall only (normally inside session-start)
/memory-review        # memory curation only (normally inside session-end)
```

Full, current list: `loop skills list`. Find one for a need: `loop skills find "<need>"`.

For recurring Cursor work inside an open session:

```text
/loop 2h /loop-engine
```

For runs with no session open (nightly tests, issue triage, a morning brief), use
`/continuous-agent-loop`: jobs live in `plan/SCHEDULES.json`, every run enters through
`loop run <job>` under a budget, a breaker and a guard hook, and anything irreversible is
parked for your approval (`loop pending list`). Details: [`docs/LOOP_SCHEDULE.md`](docs/LOOP_SCHEDULE.md).

What those runs did to the product, and how Loop gets stricter each time you correct it:
`loop factory report` counts merged changes, reverts within 14 days, escaped bugs and cost per
merged change, and a recipe whose changes get reverted, that tampers with its leash or that
lets a bug escape goes on HOLD until you release it. A mistake seen twice becomes a check you
accept once. Scheduled jobs can take their work from one intake queue (`loop queue`), customer
bugs first, and only you close or drop an item. Review reads an evidence bundle first, and a UI
change needs a screenshot or your waiver. CI fails a skill edit that drops a hard rule no
passing case covers, and `loop explore` walks a staging release through your own harness. Details:
[`docs/FACTORY.md`](docs/FACTORY.md).

## Cross-Tool Adapters

| Tool | Entry |
|------|-------|
| Cursor | `CURSOR.md`, `AGENTS.md` |
| Claude Code | `CLAUDE.md`, `AGENTS.md` |
| Codex | `CODEX.md`, `AGENTS.md` |
| OpenCode | `OPENCODE.md`, `AGENTS.md` |
| Grok Build | `GROK.md`, `AGENTS.md` |
| Any other agent | `AGENTS.md` (portable interpretation) |

Canonical skills are in `skills/`; adapter files must stay thin.

## First-Run Behavior

When someone downloads this repo and runs `/plan-loop`, the agent must:

1. Detect whether `plan/main_plan.md` is still uninitialized.
2. Ask for product name, target user, problem, constraints, and first product step.
3. Ask for deployment targets during planning: cloud provider, single vs multi-cloud, LLM provider/model, and related infrastructure choices.
4. If the user is unavailable, record each question with `loop doubts add`.
5. Create or update `plan/step_01_<slug>.md`.
6. Write tasks and gates with `loop write`, then `loop record handoff` and `loop record memory`.

No product-specific data should be committed to this template repo.

Agents may use:

```bash
python scripts/init_product.py --name "<product>" --first-step "<step>" --target-user "<user>" --problem "<problem>"
```

To validate the template before publishing:

```bash
python scripts/validate_template.py
```

## Full playbook

See [`docs/PROCESS.md`](docs/PROCESS.md) for architecture, CI gates, and the product loop.

See [`docs/PROCESS.md`](docs/PROCESS.md) for the `/plan-loop`, `/develop-product`, and `/loop-engine` process architecture.

## How code gets built

Four reference skills the build loop loads when they apply. None of them needs a command -
the phase that needs one reads it.

| Skill | When it loads | What it settles |
|-------|---------------|-----------------|
| [`codebase-design`](skills/codebase-design/SKILL.md) | Placing a seam or shaping an interface | Shared words: module, interface, depth, seam, adapter, leverage, locality |
| [`tdd`](skills/tdd/SKILL.md) | Writing or reviewing tests | Which seam to test at, and the three ways a test ends up proving nothing |
| [`code-reviewer`](skills/code-reviewer/SKILL.md) | After code edits | Spec and Standards as separate axes, plus a twelve-smell baseline |
| [`diagnose-loop`](skills/diagnose-loop/SKILL.md) | A bug the diff does not explain | A feedback loop that goes red before any theory is allowed |

Six more skills the work chain loads by stage or by the words of the request: app-driver is
core, the other five are library. None is a slash command of its own; to run one directly,
write its name with a leading slash inside a
`/loop-engine` request and the chain runs it as a named chain, then test and review. The
exception is fact-check, which has its own direct route: it runs only the fact-check stage.

| Skill | When it loads | What it settles |
|-------|---------------|-----------------|
| [`issue-triage`](skills/issue-triage/SKILL.md) | "triage this bug report", or "triage and fix" (the `issue-triage` recipe, also the `nightly-triage` job) | A verdict per report, deduped against the tracker; a ticket drafted only for a clear new bug. It never deploys: on "ship it" the `- Request:` line says to run `/deploy` after |
| [`blast-radius`](skills/blast-radius/SKILL.md) | Review, when the request asks what a change could break | What depends on the change beyond its diff, proved by running real code |
| [`fact-check`](skills/fact-check/SKILL.md) | "fact check the deck", or "verify the claims" during research | Each factual claim graded against primary sources, passed or blocked |
| [`arena`](skills/arena/SKILL.md) | "prototype both", "best of n" at a design fork; asks consent first | Variants judged on a rubric written before any is built |
| [`app-driver`](skills/app-driver/SKILL.md) | Core: listed in every harness. The test stage, review's screenshots (`loop bundle shot`) and `loop explore` use its harness | A proven harness that drives user journeys and captures evidence |
| [`reframe`](skills/reframe/SKILL.md) | Research or a question, on "what is this called", "expert terms" or "sharpen this prompt" | The field's expert terms, neighbouring fields and a sharper prompt, with verified links |

The bar `tdd` adds to "tests required" is mostly about the **tautological test** - where the
expected value is computed the way the code computes it, so the test passes by construction and
can never disagree with the code:

```python
expected = sum(i.price for i in items)      # recomputes the implementation
assert calculate_total(items) == expected   # proves nothing

assert calculate_total([{"price": 10}, {"price": 5}]) == 15   # an independent fact
```

## Quality Checks

Every check below is deterministic, and each one exists because something drifted without
anyone noticing: an unreachable command, an orphaned skill, a README five commits stale.

```bash
python scripts/validate_template.py
python scripts/validate_outputs.py --workspace <your-product-workspace>
python scripts/doctor.py
python scripts/detect_workspace.py
python scripts/migrate_workspace.py --list
python scripts/skill_triggers.py check        # every skill has a tier; descriptions fit 25 words
```

## Operations Commands

See **Operations & maintenance** in Command Usage above. After upgrading the runtime, look at what a workspace migration would change, then apply it:

```bash
python scripts/migrate_workspace.py --workspace ../product            # changes nothing
python scripts/migrate_workspace.py --workspace ../product --apply
```

## Long Context / Tool Switching

Use:

```text
/session-start
```

This prints the session page again, from the record, so Codex, Claude Code, Cursor, OpenCode, Grok Build, or any other agent can continue without relying on chat history.

## Upgrading The Tool

Use:

```text
/upgrade-loop-engineer
```

See [`docs/UPGRADE.md`](docs/UPGRADE.md). The upgrade flow preserves product-state files like `plan/main_plan.md`, `plan/`, `memories/MEMORY.md`, `TASKS.yml`, `EVIDENCE_LOG.md`, and `HANDOFF.md`.

Rubrics:

- `evals/plan_quality_rubric.md`
- `evals/development_quality_rubric.md`
