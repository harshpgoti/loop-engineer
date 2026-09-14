---
name: scope
description: "List, switch and check dependencies between sub-products held under plan/products/, or fold a separate sub-product workspace in."
---

# Scopes

Inherits `docs/SKILL_CONTRACT.md`.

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

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md` (the `## Scope` block)
3. `plan/PRODUCT_MAP.md`
4. `plan/products/<slug>/scope.json` for the scope in question
5. `plan/contracts/` when the question is about one sub-product needing something from another

- `plan/SESSION_MANIFEST.md` - the `## Scope` block says which sub-product this session is about
- `plan/products/<slug>/scope.json`
- `plan/contracts/` when the work crosses sub-products
- `docs/SCOPES.md` for the full model
## Loop

```text
SESSION-START -> RESOLVE SCOPE -> ACT (list | switch | check | absorb) -> REPORT -> NEXT COMMAND
```

### Rules

Detail: `skills/scope/references/details.md` - section "Rules".

### Script

Detail: `skills/scope/references/details.md` - section "Script".

### What the user types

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

### Which sub-product is this command about?

Detail: `skills/scope/references/details.md` - section "Which sub-product is this command about?".

### Announce it

Before writing anything, say which scope is active and where its plan and code are:

```text
Scope: auth (plan/products/auth, code services/auth)
```

A remembered scope silently carrying into the wrong command is the one way this model
loses work.

### Code layout is the user's decision

`scope.json.code_dir` is **not** set by this skill. It is asked once, during that scope's
own `/plan-loop`, and recorded:

| `code_layout` | Meaning |
|---|---|
| `own-dir` | The scope owns a folder (`services/auth`). Strongest write isolation |
| `shared` | Several scopes build into one app tree. Write-scoping is weaker - say so |
| `external` | The code lives in another repo; the plan still lives here |

### When work in one scope needs a change in another

Detail: `skills/scope/references/details.md` - section "When work in one scope needs a change in another".

### One layout for every sub-product

Detail: `skills/scope/references/details.md` - section "One layout for every sub-product".

### Contracts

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

### Dependency order

`loop scope list` orders sub-products so that what others depend on comes first, derived
from `PRODUCT_MAP`'s `Depends on`, `scope.json` `depends_on`, and provider/consumer links.
Recommend the next sub-product to plan or build from that order, so nobody starts on a
scope that will immediately block on a contract nobody has written.

A **cycle stops the run** and is printed. Two sub-products depending on each other is a
planning problem; breaking an arbitrary edge would hide it.

### Absorbing a federated sub-product

Detail: `skills/scope/references/details.md` - section "Absorbing a federated sub-product".

### Sub-products in another repo

A sub-product big enough for its own repository still has no workspace of its own. Set
`code_layout: "external"` and point `code_dir` at that checkout - the plan stays here, in
`plan/products/<slug>/`, like every other scope. Splitting the code is a size decision;
splitting the plan would cost cross-scope dependencies, which is the thing this design
exists to keep.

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
