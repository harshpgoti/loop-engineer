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
- Human-owned blocker (sign-off, credential, stakeholder call). Record it with
  `loop doubts add` and `loop record handoff`; do not invent.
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

## Data-loss card

For data that neither git nor a recorded command can bring back: untracked or
ignored files, database rows, stashes, buckets, volumes, another tool's store.
Inspect the real target first, then show the card and wait:

```text
DATA LOSS - needs your yes
What:        <exactly what is deleted or overwritten>
Count, size: <files, rows or pages; bytes>
Location:    <paths, tables, buckets>
Why:         <the reason>
Recoverable: <remote backup | git history | soft delete | re-fetchable from X | NOT recoverable>
Lost:        <what goes, and what depends on it>
Instead:     <at least one alternative: archive, move, soft-delete>
```

- Only "yes" or "do it" counts as consent. "ok", "sure" or a question does
  not: answer the question and show the card again.
- A `--force`, `--yes` or `--confirm` flag confirms the agent, not the user.
  Consent covers what the card named: "clean up the repo" is not consent to
  delete database rows.
- No category is disposable by default. A cache or build output skips the card
  only when a recorded command rebuilds it.
- Budget numbers (minutes, sessions, USD) come from the run spec
  (`plan/SCHEDULES.json`), never from the agent's estimate.
- After the yes, delete in small steps, stop at the first failure, and log
  what went and how to recover it with `loop record evidence`.
- Unattended, nobody can say yes: never delete card-covered data. Park the
  step (`loop pending park --action other`) and skip it.

What enforces it, as built: the guard hook `scripts/hook_unattended_guard.py`
(rules in `scripts/_unattended_guard_rules.py`), wired by `loop hooks install`
and, for a scheduled claude run, by the runner's own settings file.

- **Attended**, it refuses only a force-push, a remote branch delete and a
  history rewrite. For a bulk delete or rewrite it prints one warning line and
  lets the command run: `rm -rf`, `rm` of more than 10 files, `sed -i` over
  more than 10 files, `git clean -fdx`, `git reset --hard`, `git branch -D`,
  `git stash clear` or `drop`, SQL `DROP`, `TRUNCATE` or a `DELETE` without
  `WHERE`, and bucket or volume deletes. The card is otherwise the agent's own
  rule.
- **Unattended**, it also refuses every push, `gh` writes, deploy and publish
  commands, `loop pending approve` and `reject`, `git config` writes, another
  coding agent's CLI, and edits to the leash files. It refuses data deletes:
  `aws s3 rm` or `rb`, `s3api delete-*`, `gsutil rm`, `gcloud storage rm`,
  `az storage ... delete`, `docker volume rm`, prunes, `docker compose down -v`,
  `kubectl delete`, and SQL `DROP`, `TRUNCATE` or `DELETE` without `WHERE` sent
  through a database client. It keeps writes inside the run's worktree (the OS
  temp folder aside): edits, output redirects, `tee`, file commands (`cp`, `mv`,
  `rm`, `sed -i`, `touch`, `mkdir`, `rsync`, `tar -C`, `unzip -d` and the like)
  and git, with no temp exception (`git -C`, `--work-tree`, `worktree add`,
  `clone`, `init`, `archive -o`). It refuses a write whose path comes from input
  (`xargs`), and a command it cannot read.
- **Not covered:** code the agent writes and then runs (a script, a test,
  `python -c`). It can write wherever the user can and use any sign-in the
  machine still holds. So the runner keeps sign-ins out of the agent's
  environment: no push token, ssh agent, askpass or git credential helper, and
  on GitHub Actions the checkout leaves no token in `.git/config` and the push
  token reaches only the runner's own push. On a local host the agent runs as
  the user, so an unencrypted ssh key, gh's stored login or the OS keyring
  stays usable: branch protection on every branch a run could reach is the
  backstop, and the card still holds.

Adapted from gbrain/skills/data-loss-gate/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
