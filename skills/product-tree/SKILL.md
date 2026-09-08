---
name: product-tree
description: Shows the sub-product scopes in one product workspace, their plan/build state, dependency order, and unsatisfied contracts. Use for /product-tree or questions about how sub-products fit together.
---

# Product Tree

Inherits `docs/SKILL_CONTRACT.md`.

Show the platform and every sub-product from the unified workspace. A sub-product's plan
lives under `plan/products/<slug>/`; only its code may live in another directory or repo.
There is no parent/child plan synchronization or second `.loop-engineer/` workspace.

## Run

Use `loop scope list` for dependency order and scope state, then `loop scope check` for
contract integrity. Use `loop scope show <slug>` when one scope needs detail. The shell
commands are internal runtime operations; run them for the user.

## What to report

- platform root;
- each scope's map id, plan folder, code folder, status, and immediate task/gate;
- dependency order and any cycles;
- contracts provided and consumed;
- contract findings: unprovided, unimplemented, breaking, or consumer-unnotified;
- the next actionable scope or shared-platform task.

## Rules

- Resolve scope before any write.
- Never infer a missing scope selection as shared-platform work.
- Cross-scope interfaces live in `plan/contracts/`; do not infer them from prose.
- A scope's deep product pack is its folder. Its internal steps and features live under
  that folder's `steps/` and `features/`.
- `loop scope absorb` is the one-way migration path for a legacy sub-product that still
  has its own `.loop-engineer/`; it is not a second supported steady-state layout.

- **Read-only.** Reporting is this command's product; changes belong to `/scope` or `/revise-plan`.
- Sub-products are scopes discovered under `plan/products/` and bound by `scope.json.map_id`.
- A legacy product folder with its own `.loop-engineer/` is only an absorb candidate;
  do not report it as a second live plan workspace.
## Closeout

Report the scope table, dependency order, contract findings, and one next action.

## Required Reads

Read command/skill files from the tool app (`~/.loop-engineer/app/` or your clone). Read product-state files in the folder you run in.

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md`
3. `plan/products/*/scope.json`
4. `plan/PRODUCT_MAP.md`
5. `plan/main_plan.md`
6. `DECISIONS.md`
7. `DOUBTS.md`

8. `plan/SESSION_MANIFEST.md`
9. `plan/PRODUCT_MAP.md`
10. `plan/products/*/scope.json`
11. `plan/contracts/*`
12. Root and scope-local `TASKS.yml`, `GATES.yml`, and `DOUBTS.md`
## Loop

```text
SESSION-START -> RESOLVE SCOPE -> LIST DEPENDENCIES -> CHECK CONTRACTS -> RECOMMEND NEXT COMMAND
```

## Script

```bash
loop scope list                     # sub-products, in dependency order
loop scope check                    # contracts, dangling refs, cycles
loop workspace tree                 # this workspace and the scopes it holds
```

## Continuation

**Read-only - deliberately does not cascade.** Reporting the tree and naming the next
command *is* this command's product - it is read-only by design, so it reports rather
than resolves. When a contract or binding needs resolving, hand off to
`/scope` (to fix a contract or binding) or `/plan-loop` (to correct the master plan). See the
read-only exemption in `docs/CONTINUATION.md`.

## Output

Return:

1. Platform root and selected scope, if any
2. Scope table: map row, plan/code folder, status, gate, task, and open doubts
3. Dependency order and cycles
4. Contract findings and their affected providers/consumers
5. Next recommended command
