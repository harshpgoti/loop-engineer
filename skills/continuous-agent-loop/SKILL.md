---
name: continuous-agent-loop
description: "Run one chain unattended to a checkable done predicate under a budget, or set up a schedule that fires it safely."
metadata:
  origin: "Loop Engineer; adapted from pstack autonomous-run, show-me-your-work and the overnight guide (MIT, Lauren Tan) and gbrain cron-scheduler, cron-via-minions and test-before-bulk (MIT, Garry Tan)"
user-invocable: true
---

# Continuous Agent Loop

Inherits `docs/SKILL_CONTRACT.md`.

The one owner of loops and schedules; other skills point here. It does two jobs: drive one
chain to a checkable predicate under a budget, and set up a schedule that fires such a run
safely. Every scheduled run enters through `loop run <job>`, and the run itself follows
`skills/loop-engine/unattended.md`.

## Required Reads

1. `AGENTS.md` and `docs/CONTINUATION.md`
2. `docs/shared/keep-or-revert-loop.md` - the contract for every iteration
3. `skills/loop-engine/unattended.md` - what a run may do when nobody is there
4. For a schedule: `plan/SCHEDULES.json` (or `templates/SCHEDULES.example.json`) and
   `skills/continuous-agent-loop/references/hosts.md`

## Loop

### The bounded predicate loop

Before iteration 1, write the exit predicate, an attempt floor, and a budget the user approved
(iterations, wall clock, USD). A duration is not a finish condition. Earn trust first: run the
loop once while the user watches, and only then leave it alone.

Each iteration:

1. Make the smallest change the evidence justifies.
2. Run `loop test`, plus the measure the predicate names.
3. Kept: commit locally through `/commit` with explicit paths (`--path`); in a scheduled
   run, `git add -- <paths>` then `git commit -- <paths>`. Not kept: discard it
   (`git restore -- <paths>`).
4. Append one row to `.loop/decisions.tsv`.

Discoveries become tasks or doubts (`loop doubts add`), never side PRs. When retries keep
failing for one root cause, write the shared premise down and test it before the next retry.
Plateaus, verdicts and the log columns: `docs/shared/keep-or-revert-loop.md`.

### Set up a schedule

All of this runs attended. Turning on a schedule is enabling background execution, which needs
the user's approval (`docs/shared/loop-engineer-integration.md`).

1. `loop schedule init` writes `plan/SCHEDULES.json` from `templates/SCHEDULES.example.json`,
   every job off, and adds `.loop/*` and `!.loop/dev_config.json` to `.gitignore`, so run
   state, locks and parked actions never reach a commit. It refuses to overwrite.
2. Edit one job: `request` (one line; the runner wraps it in a thin prompt that points at the
   run brief it places in the worktree, `.loop/run-brief/`), `done_when` (a check, not a
   duration), `recipe`, `schedule` (5-field cron), `host`, `stop_at` (never deploy or
   automate), `budget`, `delivery` (`none`, `branch` or `draft-pr`; one that delivers needs
   `test.command` in `.loop/dev_config.json`). `notify` stays `none`, so quiet hours never
   apply. Optional: `branch_from`, the ref the run branch is cut from (default `HEAD`), and
   `pr_base`, the draft PR's base (default origin's default branch).
   `allow` lists the commands a headless claude may run beyond the project's test, lint and
   format commands, as Claude permission rules (`Bash(git status:*)`); a job's list adds to
   the defaults'. A rule that opens the whole shell, could match a command the runner
   holds back, or could start another coding agent fails the check.
3. `loop schedule check`: validation fails closed on any problem, including two enabled jobs
   in one 5-minute slot. It warns, without failing, when a job pushes from github-actions.
4. `loop run <job> --dry-run`: launches nothing; its report starts `STOP: dry-run`.
5. One supervised `loop run <job> --once` while the user watches. Read its `REPORT.md`.
6. `loop schedule on <job>`: attended only. It refuses until the newest dry-run report has
   no `would refuse` line.
7. `loop schedule render --host <host> <job>` prints the host setup and installs nothing. The
   user installs it, or merges the PR that adds the workflow.

A run works in its own worktree, `.loop/runs/<job>/<slot>/wt`, with edits accepted and
nothing else: its own guard settings, no MCP server, and no sign-in but its tool's key.
`LOOP_RUN_HOME` points back at the main workspace: what a run parks, `loop runs`, and the dev
config that its `loop test` reads all live there. Flags, credentials, the github-actions secrets and
what never leaves the machine: `docs/LOOP_SCHEDULE.md`.

Each run is keyed by its job and 5-minute slot, so a second fire of the same slot is refused,
and its report lands in `.loop/runs/<job>/<slot>/REPORT.md`, naming the `decisions.tsv`,
`RESUME.md` and `STATUS.md` it copied out of the worktree. A run stopped by its deadline or budget, with a
RESUME.md and nothing delivered, is carried on by the job's next run on the same branch.
Parked steps wait in `loop pending list`; `loop pending approve <id>`, one id at a time and
attended, prints the command to run. `loop status` gathers all of it under `## Overnight`.
`loop schedule off` is the kill switch for every job; `loop runs` lists the
history, lost runs included.

Ready-made jobs: the nine in `templates/SCHEDULES.example.json`. Start with `morning-brief`,
then `nightly-tests`, then `nightly-triage` after a week of clean runs. `nightly-triage` runs
the issue-triage recipe (`skills/issue-triage/SKILL.md`), at most 5 items a run, reading
issues through its `gh` allow rules. Which host to use, what catches up a missed run, and
each host's guards: `references/hosts.md`.

## Output

- A loop: the predicate at start and end, iterations run, kept and discarded changes, the
  `.loop/decisions.tsv` path, and the verdict.
- A setup: the job id, the `loop schedule check` result, the dry-run and supervised
  `REPORT.md` paths, the render command for the host, and what the user still installs or
  approves.

## Failure modes

Stop conditions: the predicate is met; the budget is spent (report NOT VERIFIED); a second
plateau after one change of approach (park it as a dead end, with what was tried); or a Stop
Condition from `docs/CONTINUATION.md`, which an unattended run handles as
`skills/loop-engine/unattended.md` says. Churn without the measure moving, or cost drifting
toward the cap, is a stop, never a reason to widen scope. Never relax the predicate.

Rollback and recovery: each iteration is a local commit or a discard, and the agent never
pushes, so `git restore` or dropping the run branch undoes the loop. For a bad schedule, run
`loop schedule off` (or set `LOOP_AUTOMATION=off`, which only unsetting lifts), fix the spec,
then `loop schedule check`.
After 3 failed runs in a row the breaker holds the job until `loop schedule reset <job>`, and a
factory HOLD its recipe on this machine until `loop factory release <recipe>` (`docs/FACTORY.md`); read the
failed reports first. A run that never reported shows as lost in `loop runs`: read its
worktree and report before rerunning it. See `docs/shared/stop-rollback.md`.
