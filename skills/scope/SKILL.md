---
name: scope
description: Sub-products planned and built inside one workspace as scopes under plan/products/, how a command decides which sub-product it is about, how one sub-product asks another for a change, and how to fold a federated sub-product workspace into the main one. Use when the user types /scope, names a sub-product in a command, asks to switch sub-products, or wants a sub-product's own .loop-engineer merged into the main product.
---

# Scopes

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

A platform is one product with several sub-products. The federated layout gave each
sub-product a workspace of its own, and everything that kept the two ends agreeing was a
bridge across that boundary - roughly 2,980 lines of it. Worse, the direction that
matters most had no channel at all: one sub-product needing something from another could
only be expressed as a *finding* that two plans disagreed.

A **scope** is that sub-product living inside the main product's single workspace:

```text
.loop-engineer/plan/products/auth/     plan, tasks, gates, doubts, features, steps
services/auth/                         its code
```

One workspace, so a portal task can be `blocked_by` an auth task, a contract has a real
provider and real consumers, and nothing needs syncing.

## Read First

- `skills/scope/SKILL.md`
- `plan/SESSION_MANIFEST.md` - the `## Scope` block says which sub-product this session is about
- `plan/products/<slug>/scope.json`
- `plan/contracts/` when the work crosses sub-products
- `docs/SCOPES.md` for the full model

## Which sub-product is this command about?

The user runs **every** command from the main product folder and names the sub-product in
the text:

```text
/plan-loop start working on auth product
/develop-product continue the portal checkout flow
```

So resolution happens inside the command. **You** run this - the user never types it,
and you never re-parse their text yourself:

```bash
loop scope resolve --text "<what the user typed>" --session "<session id>" --remember
```

| Exit | Meaning | What to do |
|---|---|---|
| `0` | resolved scope or explicitly selected shared platform | Print the `banner`, then work in `plan_dir` and `code_dir` |
| `2` | not resolved, or needs confirming | **Ask the user.** Do not proceed |

Order: explicit `--scope`, then the command text, then a `.loop-scope` pointer, then the
remembered scope. Three rules make it safe:

- **Ambiguous never resolves.** Two scopes matched is a question with both named.
- **Remembered is re-confirmed after a break** - a different session, or more than 12
  hours. Within one session it continues silently.
- **Nothing resolved asks**, listing the sub-products *and* shared platform work. Never
  treat "no scope named" as "shared work": that turns a forgotten word into edits to CI,
  schema, or the design system.
- **Shared platform phrases resolve.** `shared platform`, `platform work`, `root platform`,
  `root plan`, and `root tasks` are affirmative root selections, not missing scope names.

## Announce it

Before writing anything, say which scope is active and where its plan and code are:

```text
Scope: auth (plan/products/auth, code services/auth)
```

A remembered scope silently carrying into the wrong command is the one way this model
loses work.

## Code layout is the user's decision

`scope.json.code_dir` is **not** set by this skill. It is asked once, during that scope's
own `/plan-loop`, and recorded:

| `code_layout` | Meaning |
|---|---|
| `own-dir` | The scope owns a folder (`services/auth`). Strongest write isolation |
| `shared` | Several scopes build into one app tree. Write-scoping is weaker - say so |
| `external` | The code lives in another repo; the plan still lives here |

## When work in one scope needs a change in another

This is the case the federated design could not handle. Do not switch scope, and do not
queue a note. In the same run:

1. **Locate** the impact site deterministically - `loop scope impact <contract-id>` names
   the provider scope, its plan folder, the contract file, and every live consumer.
2. **Ask the user**, naming exactly what would change:

   > `portal` needs `tenant_id` on the session payload, provided by `auth`
   > (`plan/contracts/auth.session-v1.yml`). This requires a new contract version
   > `auth.session-v2`, one new task in `plan/products/auth/TASKS.yml`, and
   > `AUTH-TASK-011` reopened. Apply this?

3. **Apply on confirmation** - write the contract, tasks and plan in the other scope now.
4. **A no is also an answer.** Record the doubt against the asking scope with what it
   blocks, and leave its task blocked rather than building against a contract that will
   not exist.

The old rule was "authored state never crosses a workspace boundary". Here the protection
is the question, not the boundary.

## One layout for every sub-product

Root holds platform rows; each scope holds its own under `plan/products/<slug>/`. Keeping
one sub-product's tasks in its own `TASKS.yml` and another's in the root file is the drift
this checks for, and it is invisible without the check: a scope whose rows sit at the root
reports `0/0 done`, so the status you read describes a sub-product that is not the one on
disk. `loop scope check` reports it - `scope-rows-in-root`, `scope-file-stub`,
`gate-undeclared`, `scope-unknown`, `scope-unplanned`, `scope-file-missing`,
`scope-steps-in-root`, `gate-form-split`. See `docs/SCOPES.md` for what each one means.

Fixing one is a **move**, not a rewrite: a row that carries `scope: <slug>` is already read
as that scope's, so relocating it to `plan/products/<slug>/TASKS.yml` changes no count and
no id. Do that when the user asks to tidy the layout, one scope at a time, and say which
rows moved. Rows nothing claims (`scope-unplanned`) need the user to say where they belong -
never infer it from a title.

## Contracts

`plan/contracts/<id>.yml` - one provider, many consumers, checked by `loop scope check`:

| Finding | Means |
|---|---|
| `contract-unprovided` | A scope consumes something no scope provides |
| `contract-unimplemented` | A consumer task is in progress against a still-draft contract |
| `contract-breaking` | A frozen surface was edited without a new version id |
| `consumer-unnotified` | A consumer is still on a superseded version |

`status: declined` on a consumer is an **answer, not a gap** - deciding not to integrate
is a real decision, and saying so stops the checker guessing.

Run `loop scope lock` when a contract reaches `agreed`: it records the surface, which is
the only history `contract-breaking` needs.

## Dependency order

`loop scope list` orders sub-products so that what others depend on comes first, derived
from `PRODUCT_MAP`'s `Depends on`, `scope.json` `depends_on`, and provider/consumer links.
Recommend the next sub-product to plan or build from that order, so nobody starts on a
scope that will immediately block on a contract nobody has written.

A **cycle stops the run** and is printed. Two sub-products depending on each other is a
planning problem; breaking an arbitrary edge would hide it.

## Absorbing a federated sub-product

A sub-product that still has its own `.loop-engineer/`. The user asks for this in words -
"merge the auth sub-product into main", `/scope absorb ./auth-service` - and **you** run
the runtime below; do not hand them a command list:

```bash
loop scope discover                      # what could be absorbed, in dependency order
loop scope absorb ./auth-service --dry-run
loop scope absorb ./auth-service
```

What happens: the plan becomes `plan/products/<slug>/`; task, gate and doubt ids are
prefixed with the scope and every reference rewritten with them; decisions merge into the
shared `DECISIONS.md` tagged by scope; memory becomes `memories/scopes/<slug>.md`;
sessions fold into `state.db` carrying their scope; `PARENT_CONTEXT.md`, the watermark and
the finding log are dropped as generated.

Four refusals, all of them before the first write:

- the folder holds no workspace, or no map row binds it (pass `--map-id`)
- staged writes are still pending there
- `plan/products/<slug>/` already exists (pass `--merge`)
- **both plans decided the same topic differently** - the one thing that is never
  auto-merged. Resolve it in `DECISIONS.md`, or pass `--accept-conflicts` to keep both
  sides side by side

A dangling `blocked_by` is recorded as a doubt in the scope, never dropped.

Afterwards the child workspace is **renamed** to `.loop-engineer.absorbed-<date>/`. That
rename is load-bearing: leave the original path intact and every future session run in
that folder silently resolves to the dead workspace instead of the main one. It is also
the backup of what was absorbed - nothing reads it, so delete it once you have verified the absorb.

## Sub-products in another repo

A sub-product big enough for its own repository still has no workspace of its own. Set
`code_layout: "external"` and point `code_dir` at that checkout - the plan stays here, in
`plan/products/<slug>/`, like every other scope. Splitting the code is a size decision;
splitting the plan would cost cross-scope dependencies, which is the thing this design
exists to keep.

## Rules

- **The `loop` lines in this file are yours to run, never to print.** Report findings,
  not commands. If you catch yourself writing "run `loop scope check`", run it instead
  and report the result. Users only ever see slash commands.
- Resolve the scope, announce it, then act. Exit `2` means ask.
- Write inside the active scope. Crossing into another one requires the user's yes.
- Platform-level work (CI, schema, design system, shared infra) is a **listed choice**,
  never the fallback.
- Run the cross-scope check before handing off, and report what it found - an
  unprovided contract or a dangling blocker is a build that will fail later.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Work with the sub-products planned and built inside this one workspace: list them, switch between them, check how they depend on each other, and fold a sub-product that still has its own `.loop-engineer/` into this workspace.

## How To Interpret

If the user says `/scope`, `scopes`, `list sub products`, `switch to <sub-product>`, `work on <sub-product>`, `merge the sub product into the main workspace`, `absorb <folder>`, `move the sub product plan into main`, or asks which sub-product is active, execute this file directly.

## Required Reads

Read command/skill files from the tool app (`~/.loop-engineer/app/` or your clone). Read and write product-state files in the folder you run in.

1. `AGENTS.md`
2. `skills/scope/SKILL.md`
3. `plan/SESSION_MANIFEST.md` (the `## Scope` block)
4. `plan/PRODUCT_MAP.md`
5. `plan/products/<slug>/scope.json` for the scope in question
6. `plan/contracts/` when the question is about one sub-product needing something from another

## Loop

```text
SESSION-START -> RESOLVE SCOPE -> ACT (list | switch | check | absorb) -> REPORT -> NEXT COMMAND
```

## What the user types

They type `/scope`, or say it in words. Everything after the command name is theirs to
phrase - resolve it, do not make them learn a syntax:

```text
/scope                                    -> list sub-products, say which is active
/scope work on the payer forms product    -> switch to it
/scope work on shared platform            -> select root plan/tasks explicitly
/scope absorb the auth-service folder     -> fold its workspace into this one
/scope what breaks if auth changes?       -> contract impact
"merge my sub-products into the main workspace"
"which sub-product am I on?"
```

## Scripts

Internal runtime the **agent** runs (`docs/INTERNAL_RUNTIME.md`). Never print these as
steps for the user, and never ask them to run one:

```bash
loop scope list                       # every sub-product, in dependency order
loop scope show auth                  # one scope: plan dir, code dir, contracts, tasks
loop scope use auth                   # remember it for later commands
loop scope clear                      # forget it, so the next command asks
loop scope new auth --name "Auth and Identity" --code-dir services/auth --map-id 01
loop scope rename auth identity       # folder and every reference, together
loop scope check                      # contract, dependency, gate and cycle findings
loop scope impact auth.session-v1     # who a change to this contract affects

loop scope discover                   # sub-product workspaces that could be absorbed
loop scope absorb ./auth-service --dry-run
loop scope absorb ./auth-service
loop scope absorb --all               # dependency order; stops at the first refusal
```

<!-- merged from the /scope command -->

### Rules (invocation)

- **Never show the user a `loop` command.** The shell bridge is yours (`docs/INTERNAL_RUNTIME.md`).
  Run it, then report *what it found*. "Run `loop scope check`" is never an acceptable
  answer - run it and say what it said. The only commands a user should ever see are
  slash commands like `/scope` and `/develop-product`.
- **Shared platform is explicit.** Phrases such as `shared platform`, `platform work`,
  or `root plan` resolve to root plan/tasks; they are never a fallback.
- **Never guess which sub-product.** `loop scope resolve` exits `2` when it cannot answer;
  that is an instruction to ask the user, not a soft failure. A forgotten word must never
  become edits to shared CI, database schema, or design-system code.
- **Announce the scope.** Every run states the active scope and where its plan and code
  live, before writing anything.
- **A change needed in another sub-product is a question first.** Locate the impact site,
  ask, then apply it there in the same run. See `skills/scope/SKILL.md`.
- **Absorb refuses rather than half-migrates.** Unbound folder, staged writes, an existing
  scope folder, or a decision conflict all stop the run before the first write.
- **The archived workspace is a backup.** `.loop-engineer.absorbed-<date>/` is what the
  absorb replaced. Nothing reads it; delete it once the absorb is verified.

## Continuation

Cascades. After `absorb`, run `loop scope check` in the same run and report what it
found. After `new`, continue into planning that scope in the same run.

**Stop Condition - a decision conflict.** When absorb reports that both plans decided the
same topic differently, stop and ask. Nothing else in this command needs the user, and
resolving it requires knowing which plan is wrong (`docs/CONTINUATION.md`).

`list`, `show`, `check` and `impact` are read-only: they report rather than resolve.

## Output

Return:

1. The active scope, its plan folder and its code folder - or the question, when none resolved
2. What changed (scope created, absorbed, renamed), file by file
3. Cross-scope findings: unprovided contracts, dangling blockers, duplicate gates, cycles
4. For an absorb: every rewritten id, every dropped generated file, and where the archive is
5. Next recommended **slash** command - never a `loop ...` line
