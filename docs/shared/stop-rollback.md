# Stop Conditions and Rollback (shared)

Single copy. Skills reference this file instead of pasting the ~50-line block
into every `SKILL.md` (which bloats harness context on every run).

## When to stop (a step)

- Three failed attempts at the same step: the hypothesis is wrong, not the
  execution. Stop, record, escalate as a doubt.
- A change introduces more errors than it resolves: revert, record the mode.
- A gate the plan said must pass fails: stop and resolve.
- The task's `acceptance` criteria become unreachable: re-plan, don't retry.
- Cost/token drift outside budget: stop and report.

## When to escalate to the user

- High-risk external action (publish, deploy, spend, destructive, privileged)
  without plan-granted approval (`AGENTS.md` #5). Prepare, name risk, wait.
- Human-owned blocker (sign-off, credential, stakeholder call). Record in
  `DOUBTS.md` + `HANDOFF.md`; do not invent.
- Goal-direction change. Halt; user re-plans.

## Rollback path

- Single task: `git revert <task-sha>` (or `git restore` staged-only) +
  re-run active feature `converge-report`.
- Multi-task: revert the feature commit range from `.loop/active-feature.json`,
  then `feature-converge`.
- State-only: `git restore <path>` + `git clean -fd <path>` for recorded paths.
- Data-only: inverse migration, tenant-scoped, verified against change record.
- Deploy: promote prior artifact via `cicd-release/SKILL.md` procedure.

A rollback that takes more than one step is a planning problem. Stop and
re-plan; do not chain partial rollbacks.
