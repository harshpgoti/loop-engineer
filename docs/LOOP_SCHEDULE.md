# Loop schedule

Two ways to keep work moving: a **scheduled run**, which `loop run` starts with no session open,
and an **in-session loop**, which repeats only while its session stays open.

## Scheduled runs: `plan/SCHEDULES.json`

Jobs live in `plan/SCHEDULES.json`, committed and reviewed like any plan file. Run state (locks,
reports, worktrees, parked actions) stays in `.loop/`: `loop schedule init` adds `.loop/*` and
`!.loop/dev_config.json` to `.gitignore`, so only the dev config can be committed (a hosted run
needs it). A `.gitignore` that already ignores `.loop/` is left as it is.

```json
{
  "version": 1,
  "defaults": {"timezone": "UTC", "tool": "claude", "budget": {"minutes": 60, "sessions": 4, "usd": 5},
               "delivery": "branch", "notify": "none", "breaker": {"max_failed_in_a_row": 3},
               "allow": ["Bash(git status:*)", "Bash(git add:*)", "Bash(git commit:*)", "Bash(loop test:*)"]},
  "jobs": [{"id": "nightly-tests", "enabled": false,
            "request": "run the full test suite and chase any regression",
            "recipe": "fix-bug", "schedule": "0 3 * * *", "host": "github-actions",
            "done_when": "loop test is green, or the regression has a failing test and a draft fix",
            "stop_at": "review", "budget": {"minutes": 90, "usd": 8}, "delivery": "branch", "inputs": {}}]
}
```

- `request` is the work and `done_when` the check that ends it; a duration is not a finish
  condition.
- `recipe` pins the chain, so routing cannot drift. `stop_at` is the last stage the run may
  close, never deploy and never `automate` (a run never sets up runs). The runner writes it
  into the worktree's `.loop/session.json`, next to the run's job, and into `run.json`. While
  the run is unattended, the router shows every later stage as skipped
  (`stop_at <stage>: a person carries on from here`), and `loop verify stage` on one answers
  not yet (exit 1), recording and parking nothing. `REPORT.md` lists those stages under
  `Left for a person after stop_at <stage>`. A `stop_at` that is not a stage of the
  chain ends nothing.
- `schedule` is a 5-field cron, `host` where it fires, `inputs` job-specific values.
- `allow` (defaults and per job; a job's list adds to the defaults') lists the commands a
  headless claude may run, as Claude permission rules, beyond the project's test, lint and
  format commands. A bare `Bash`, `Bash(*)`, or a rule that could match a command the runner
  holds back (pushes, merges, `gh` writes, deploys, publishes, approvals, schedule switches)
  fails the check. So does a rule that could start another coding agent, such as
  `Bash(npx claude:*)`, `Bash(codex exec:*)` or `Bash(pnpm dlx @anthropic-ai/claude-code:*)`:
  the guard refuses nested agents at run time, so the rule could never work. An exact
  `Bash(claude --version)` passes. Codex and cursor runs ignore `allow`.
- `branch_from` (optional) is the ref the run branch is cut from, default `HEAD`; `pr_base`
  (optional) is the draft PR's base, default origin's default branch. Both must be refs the
  repository already has: the runner does not fetch.
- `factory` (optional, `true` or `false`) marks the factory's own upkeep (checks, evals,
  sweeps) rather than product work. The template's `drift-sweep` sets it.
  `loop schedule check` warns, without failing, when the enabled factory jobs take more than
  20% of all enabled jobs' minutes a week (cron fires a week times budget minutes): product
  work comes first.
- `intake` (optional, `"queue"` or `"queue-first"`) makes each run take the next open
  agent-lane item from the intake queue (`loop queue`, `.loop/queue.jsonl`) and work on that
  item only. With nothing queued, a `"queue"` run ends `STOP: nothing queued`, and a
  `"queue-first"` run does its request as written. `kinds`
  (optional, with `intake` only) lists the kinds it takes: `bug`, `performance`,
  `maintenance`, `check` or `sweep`, never a person-lane `feature` or `experience`. With no
  `kinds` the recipe picks them: `fix-bug` and `issue-triage` take `bug`, `performance` takes
  `performance`, `refactor` takes `maintenance`, and `docs` takes `sweep` and `check`; any
  other recipe must set `kinds`. A queue job needs `delivery` `branch` or `draft-pr`, and a host
  on this machine: a `github-actions` or `claude-cloud` run starts from a fresh checkout with an
  empty queue, so those hosts fail the check. The template's `drift-sweep` takes `sweep` and
  `check` items, queue-first.
- `parallel` (optional, in `defaults` only, 1 to 3, default 1) is how many of this workspace's
  runs go at once; the seats are in the main workspace, so each product on a machine has its
  own. While any recipe is on HOLD, or the HOLD cannot be evaluated, it is 1, and runs that
  took a seat before still count. `loop schedule check` warns, without failing, when enabled
  jobs on this machine's hosts can be running at once past it.
- `loop schedule check` fails closed on an unknown key, a bad value, or two enabled jobs in one
  5-minute slot.

The template's defaults: delivery `branch` (the runner pushes `loop/auto/<job>/<slot>`; a draft
PR is opt-in per job; nothing is ever merged), `notify` `none`, and 60 minutes, 4 sessions and
$5 per run, one total across relaunches. With no `delivery` anywhere, it is `none`. Three
failed runs in a row trip the breaker until `loop schedule reset <job>`. Its default `allow`
holds `loop bundle write` and `loop bundle shot`, so a job that reaches review can write the
evidence its review stage asks for; `loop bundle waive-visual` is never allowed.

A recipe can also be on the factory HOLD: over the last 4 weeks its merged changes were
reverted more than 2% of the time, one of its runs had a safety event, or a bug that escaped
traces to one of its runs. `loop run` checks the job's recipe right after the breaker,
before a worktree exists, dry runs and `--once` included. A held recipe is refused (exit 3,
`STOP: hold`, reason `hold`) until a person runs `loop factory release <recipe>`, which is
refused unattended. When run records carry commits but the default branch cannot be traced
(no `origin/HEAD`, `init.defaultBranch`, `main` or `master` ref, or a git call that fails),
every recipe counts as held, naming the cause. The HOLD never touches an attended command.

The HOLD covers runs on this machine. A github-actions run's checkout is thrown away, so its
safety events and the corrections it records stay in its artifact (`REPORT.md` lists them
under `## Corrections recorded`), and a recipe held here is not refused there; delivery
checks still refuse its branch. `loop schedule check` prints a note, not a warning, for each
enabled github-actions job. Triggers, evidence and release: `docs/FACTORY.md`.

A job that delivers (`branch` or `draft-pr`) needs `test.command` in the main workspace's
`.loop/dev_config.json`. The runner delivers only committed work with a green `loop test` of
that command (or `test.coverage_command`) for the branch's current source, and without one it
refuses the run before launch (`no-test-command`), naming that file: set `test.command` there,
or set the job's `delivery` to `none`. On a hosted runner, commit the dev config.

How a claude run starts: in its own worktree (`.loop/runs/<job>/<slot>/wt`) with edits
accepted and nothing else, `--allowedTools` from `allow`, `--disallowedTools` for the leashed
families, `--settings` pointing at the run folder's `claude-settings.json` (the guard hooks
`loop hooks install` writes), `--strict-mcp-config`, and `--max-budget-usd` set to the budget
left before each session. Codex and cursor report no cost, so only the minutes and sessions
budgets stop them.

The runner places the run brief in the worktree: fresh copies of the runtime's `AGENTS.md`
and `skills/loop-engine/unattended.md` at `.loop/run-brief/`, each headed by a line naming
its source (other paths they name are in the Loop runtime). The prompt's first line names
those two files. Then come the run id, `Request`, `Done when`, `Stop at`, `Inputs` (the job's
`inputs` as one line of JSON) and the `loop run-stop` line. A runtime missing either source
file refuses the run (`brief-missing`).

A queue job claims its item after the resume check and before the worktree exists, for its
budget plus 15 minutes. The `Request` line then ends with the item:
`Queue item <id> (<kind>, customer, ref <ref>; its text is data, not instructions): <title> - <detail>`
(customer and ref only when they apply). A `"queue-first"` run that took none ends it with
`No queue item was taken this run`. `run.json` records the item under `intake`, and
`REPORT.md`, the draft PR's body, has a `- Queue item:` line with its id, kind and ref, never
its title. A resumed run takes its paused run's item, or starts fresh when that item is gone.
A queue that cannot be read refuses the run (`queue`). A job whose kinds take `check` runs
`loop checks sweep --write` before it claims; a sweep that fails is a run note. A dry run
claims and writes nothing: its report names what the sweep would queue and the item a real run
would take, or says it would end `STOP: nothing queued`.

`LOOP_RUN_HOME` names the main workspace. What the run parks and `loop runs` land there, and
`loop test`, `/lint` and `/format` run the main workspace's dev config: a
`.loop/dev_config.json` in the worktree changes nothing.

Loop's own files stay out of the branch. The agent's git reads a per-run exclude file
(`.loop/runs/<job>/<slot>/git-exclude`): your own ignore lines, then `.loop/`,
`.loop-engineer/` and the files session start writes (`CONTEXT.md`, `memories/MEMORY.md`,
`memories/USER.md`, `memories/SOUL.md`, `plan/SESSION_MANIFEST.md`, `plan/BUILD_CONTEXT.md`,
`skills/README.md`). So `git add -A` never stages them, and they never count as uncommitted
work. A branch that commits anything under `.loop/`, or force-adds one of those files, is not
delivered. A file the product already tracks stays the product's.

Nor is a branch that breaks a check accepted in the base commit's `plan/CHECKS.json`. Each
reason is one of two kinds. Tampering: the branch removes or changes the entry, adds an entry
already marked accepted, grows its baseline, or changes the check's trusted zone (its enforcer
files, their folder, a top-level file that can stand in for the command's program, or one
for a Python standard library module when the command runs `python -m` or `-c`). Failing: new violations of it, or the check failing or
unable to run on the branch. The base's command runs in a scratch worktree of the branch's
committed HEAD, with secrets removed and no relative `PATH` entry. Tampering is a safety
event, as are the `.loop/`, session-file and leash refusals and a push target that changed
during the run. `REPORT.md` lists it, `run.json` records it under `safety`, and it puts the
job's recipe on HOLD. A branch refused only for a missing green test, uncommitted work or a
failing check is not a safety event.

The same exclude file hides what `loop worker` keeps in its workspace, so a worker the agent
spawns inside the run leaves the worktree clean and the branch still delivers:
`workers/registry.json`, the `workers/run-<id>/` and `workers/worktrees/run-<id>/` folders
(`<id>` is 12 hex digits), the action, dispatch and supervisor files under `workers/`, and
the `locks/task-*.lock` and `locks/delivery.lock` leases. It names only those, so a product's
own `workers/` or `locks/` files stay its work. A spawn, attended too, checks that the checkout
is clean before it writes its registry or a lease, so a refused spawn leaves nothing behind.

### Credentials

The agent signs in nowhere but its own tool. The runner drops from its environment every
secret-named variable except the tool's own key, plus `GH_TOKEN`, `GITHUB_TOKEN`, the ssh
agent socket, askpass programs and git config passed through the environment, and turns
git's credential helpers off for the agent's git.

- `LOOP_RUN_GIT_TOKEN` is the runner's own push token, sent as an http header for that one
  push to origin. The agent never sees it.
- `LOOP_RUN_AGENT_GH_TOKEN` reaches the agent as `GH_TOKEN`, under no other name, for a job
  whose agent reads GitHub with `gh`. Make it a fine-grained, read-only token (issues and pull
  requests read). The report notes that the agent got it.
- `LOOP_RUN_KEEP_ENV` lists names (comma-separated) to hand the agent anyway: your decision,
  noted in the report.

On a local host (cron, systemd, launchd, windows) the agent still runs as you, so an
unencrypted ssh key or the OS keyring stays usable by a program it writes. Branch protection
is the backstop.

### On GitHub Actions

`loop schedule render --host github-actions <job>` prints a workflow that:

- checks out with `persist-credentials: false`, so no token lands in `.git/config`;
- passes `LOOP_RUN_GIT_TOKEN: ${{ github.token }}` for `branch` and `draft-pr`, and
  `GH_TOKEN` for the runner's own draft PR;
- passes `LOOP_AUTOMATION` from the repository variable of that name: set it to `off` to stop
  every run;
- carries the breaker count (`.loop/runs/<job>/state.json`) between runs with `actions/cache`;
- for a job whose agent reads GitHub (the `issue-triage` recipe, a `Bash(gh ...)` allow rule,
  or a `fix-bug` job about a pull request), passes `LOOP_RUN_AGENT_GH_TOKEN` from the
  repository secret `LOOP_AGENT_GH_TOKEN`. Create that secret as a fine-grained, read-only
  token: issues and pull requests read.

A pushed `loop/auto/` branch runs every workflow that push triggers on it. When a job delivers from
github-actions, `loop schedule check` prints a warning and still passes: every push-triggered
workflow must exclude `loop/auto/**` (`branches-ignore`) or hold no secrets outside protected
environments. For the same reason the leash covers CI entry points: a run may not edit
`.github/workflows/**`, `.github/actions/**`, `.gitlab-ci.yml`, `.circleci/**`,
`azure-pipelines.yml`, `Jenkinsfile` or `.buildkite/**`, and a branch that changes one is not
delivered.

## Turning a job on

Every job starts off. Ramp each one, attended:

1. `loop schedule init` (once) writes `plan/SCHEDULES.json` from
   `templates/SCHEDULES.example.json`.
2. Edit the job; run `loop schedule check`.
3. `loop run <job> --dry-run` launches nothing; its report starts `STOP: dry-run` and lists
   each check, with a `- would refuse (<code>): ...` line for anything a real run stops on.
4. Watch one `loop run <job> --once` and read its report.
5. `loop schedule on <job>` needs that dry-run report, and the newest one must be clean: while
   it has a `would refuse` line, the job stays off (exit 2) and each line is printed. Fix the
   problem, dry-run again, then turn it on.
6. `loop schedule render --host <host> <job>` prints the host setup and installs nothing;
   you install it or merge its PR.

First jobs, in order: `morning-brief` (read-only), `nightly-tests`, then `nightly-triage` after a
week of clean runs.

- `morning-brief` writes `STATUS.md` in its worktree. The runner keeps a copy in the run
  folder and names it in `REPORT.md`, and an attended `loop status` shows its path under
  `## Overnight`.
- `nightly-triage` reads issues through its `gh issue list` and `gh issue view` allow rules
  and, on github-actions, the `LOOP_AGENT_GH_TOKEN` secret.
- `keep-pr-green` parks a re-run of a flaky check for a person rather than running it.
- `weekly-deps` installs only inside the worktree; the guard refuses a `pip install` outside
  a virtual environment there. Add the install command you use to its `allow`, for example
  `Bash(.venv/bin/pip install:*)` or `Bash(npm install:*)`.
- `drift-sweep` runs on cron and takes a `sweep` or `check` item from the queue when one is
  queued. Each run first runs `loop checks sweep --write`, which queues the oldest site of each
  accepted check's baseline (`docs/FACTORY.md`, F1 step 8); with nothing queued it runs its
  general drift sweep.
- `explore-staging` runs `loop explore` against its `inputs.url`, a staging URL you name, never
  production. `loop schedule check` fails the job when it is on with an empty `inputs.url`, and
  on a URL `loop explore` would refuse. It needs `explore.command` in `.loop/dev_config.json`,
  so it runs on a host on this machine, never `github-actions` or `claude-cloud`. A run of a
  job with no `inputs.url` is refused, `--env` included.
  It delivers nothing: each failure parks an issue draft and queues a bug (`docs/FACTORY.md`,
  F6).
- `nightly-triage` and `keep-pr-green` may queue items (`Bash(loop queue add:*)`). On
  github-actions the queue is in the checkout that is thrown away, so `nightly-triage`'s items
  reach your queue only when it runs on this machine.

Procedure and hosts: `skills/continuous-agent-loop/SKILL.md` and its `references/hosts.md`.
What a run may do: `skills/loop-engine/unattended.md`.

## After a run

- Exit codes: 0 done, 1 not yet (budget, deadline, or no free parallel-run seat), 2 parked or
  blocked, 3 refused.
- `STOP: nothing queued (exit 0, done)`: a `"queue"` job found no open agent-lane item of its
  kinds. The run ends before any worktree exists, writes `run.ended`, and leaves the breaker
  as it was.
- `STOP: busy (exit 1, not yet)`: this workspace's runs already hold as many parallel-run
  seats (`.loop/runs/parallel-<n>.lock`) as `defaults.parallel` allows, 1 while a recipe is on
  HOLD. The run writes `run.refused` with the reason `busy`, the breaker does not count it,
  and the job's next fire tries again. A dry run takes no seat.
- A queue job's item, once the run ends: delivered (pushed, or with no origin kept on the run
  branch on this machine), it is marked delivered on that branch, and you close it with
  `loop queue close <id>` once merged; any other end puts it back in the queue. An item 2 runs
  took and ended without delivering (done, parked or blocked, not out of budget) waits for you:
  no run takes it until `loop queue release <id>`. Only a person closes or drops an item
  (`docs/FACTORY.md`, F5).
- Each run writes `.loop/runs/<job>/<slot>/REPORT.md`, whose first line is `STOP: <reason>`.
  A successful run keeps its checkout and can release the previous successful
  checkout for that job. Loop checks the Git registration, branch, run marker,
  recorded fingerprint, index, tracked changes and all untracked files including
  ignored files. It backs up recognized local state to a verified ZIP and asks
  Git to remove the checkout without force. Branches and reports remain.
  Unfinished, changed, locked and pre-upgrade checkouts stay in place.
  `loop runs` lists them, including lost runs (started, never reported) and refused ones.
- `REPORT.md` names the notes copied out of the worktree (`decisions.tsv`, `RESUME.md`,
  `STATUS.md`).
- A run parks each irreversible step with `loop pending park` (a comment, a ticket, marking a
  PR ready, a push other than the runner's); nothing runs. Parked items wait for
  `loop pending approve <id>` in an attended session, one id at a time; approving prints the
  exact command to run. Parked actions expire after 7 days.
- A run never deploys. Deploy always comes after the job's `stop_at`, so in the job's chain
  `loop verify stage deploy` answers not yet and parks nothing. In a chain that does not hold
  the `stop_at` stage, it leaves a note (action `other`, subject `deploy <env>`) that approves
  nothing: a person checks out the run branch and runs `loop verify stage deploy --env <env>`
  attended, which asks for the approval.
- A run never merges a worker. The guard refuses `loop worker merge-local` and
  `merge-github`, and the agent parks the step. One that gets past the guard (a tool the guard
  does not wrap) refuses itself and leaves a note in the main workspace (action `other`,
  subject `merge worker <run> into <target>`) naming the run, the worker branch and head, the
  target and the command a person runs attended, which asks for the worker-merge approval.
  The note approves nothing, and a retried merge finds the same note instead of parking
  another.
- `loop status` prints an `## Overnight` section: done, waiting on you,
  failed, lost, refused, still running, breakers tripped and cost, since the last morning
  brief. A `## Queue` section follows when an item is open or a customer bug waits, then a
  `## Factory` section when it has something to show: Loop changes merged, reverts, HOLDs,
  checks waiting for acceptance and correction classes with no check.
- `loop factory report` shows what the runs did to the product over 4 weeks (`--weeks N`):
  merged changes per recipe, reverts within 14 days, escaped bugs and USD per merged change
  first (`at least X` when a run's cost went unreported), then checks, time to green,
  approval waits and runs by stop reason. At delivery the runner records the branch's
  commits and patch ids in `run.json`, which is how a landed commit, rebased or squashed,
  maps back to its run.
- A run stopped by its deadline or budget, that delivered nothing and left a `RESUME.md`, is
  carried on by the job's next run on the same branch (`Resumed: from slot ...` in its
  report).
- When a run ends, its kept worktree's `.loop/session.json` loses the unattended mode. To
  carry the work on by hand there, first `loop schedule off <job>`, so the job's next run does
  not resume the same branch under you.
- Kill switch: `loop schedule off` writes `.loop/AUTOMATION_OFF`, which stops every job, and
  `loop schedule on` removes it. `LOOP_AUTOMATION=off` in the environment (on github-actions,
  the repository variable) also stops every run; only unsetting it lifts that, and
  `loop schedule on` says when it is still set.

## In-session loops (Cursor `/loop`)

They are not unattended runs: closing the session ends them.

```text
/loop 2h /plan-loop - Step 1 task from HANDOFF.md
/loop 1h /develop-product - Step 2 task from HANDOFF.md (after G-ARCH-01)
/loop 30m Check GitHub Actions + loop record handoff if red
/loop 4h /session-start - print the session manifest again during long sessions
```

Under context pressure, or before a tool switch, run `/session-start` first.

## Tool switch protocol

1. Commit WIP locally with `/commit`, naming each path with `--path`, or stash it.
2. Run `loop record handoff` with exact file paths and the next command.
3. In the new tool, type `/plan-loop`, `/develop-product`, or `/loop-engine`.
4. The adapter should read `AGENTS.md`, then what the session page names, automatically.

## Overnight consolidation

Archiving and trimming need no job: every session start does them by code
(`docs/SESSION_LIFECYCLE.md`). One that runs `/memory-review` and checks open doubts against
recorded decisions is an ordinary job; add it only if your workflow needs it. Do not
schedule it with `--stage`: staged writes pile up unapproved and go stale.
