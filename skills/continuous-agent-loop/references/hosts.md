# Hosts for scheduled runs

Every host calls the same entry point, `loop run <job>`, which takes the lock, checks the kill
switch and the breaker, and delivers the result. `loop schedule render --host <host> <job>`
prints one host's setup for one job and installs nothing: a person installs it, or merges the PR
that adds a workflow. The examples below use the `nightly-tests` job at 03:00 UTC.

## Ready-made jobs

The ten jobs in `templates/SCHEDULES.example.json` ship off. Start with `morning-brief`, then
`nightly-tests`, then `nightly-triage` after a week of clean runs. `nightly-triage` runs the
issue-triage recipe (`skills/issue-triage/SKILL.md`), at most 5 items a run, reading issues
through its `gh` allow rules. With `defaults.parallel` at 1, the jobs on this machine's hosts
are spaced apart so no two budgets overlap; `loop schedule check` warns when an edit makes
enabled jobs overlap past the limit, since the later run would end `STOP: busy`.

## Which host

- **Shared repo: GitHub Actions.** Its guards live on the server.
- **Local-only repo: the OS scheduler** (cron, systemd, launchd, Windows Task Scheduler).
- Cloud tasks and Codex schedules wait until the open questions at the end are answered.
- A scheduled-tasks MCP server, or any scheduler not listed here, is an opt-in trigger only:
  render does not print it, so the user sets it up by hand to run `loop run <job>` and nothing
  else. The prompt, budget and permissions stay in `plan/SCHEDULES.json`.

| Host | Fires by | Survives a closed laptop | Catches up a missed run |
|---|---|---|---|
| `github-actions` | `on: schedule` | Yes | No; it may run late |
| `cron` | A crontab line | No | No |
| `systemd` | A user timer | No | Yes, `Persistent=true` |
| `launchd` | A LaunchAgent | No | Yes, on wake |
| `windows` | Task Scheduler | No | Yes, `-StartWhenAvailable` |
| `claude-loop` | `/loop` in an open session | No | No |
| `claude-cloud` | A cloud scheduled task | Yes | Unverified |
| `codex` | Manual setup | Depends on the scheduler | Unverified |

Render prints times in UTC. When the job's `timezone` observes daylight saving, the converted
time shifts by an hour after each clock change, and render warns: render again after the change,
or set the timezone to `UTC`. The OS hosts read the machine's clock, so shift the times when that
clock is not UTC.

## github-actions

- `on: schedule` plus `workflow_dispatch`. Cron is read in UTC, fires at most every 5 minutes,
  runs only on the default branch, and may start late under load. Public repos pause schedules
  after 60 days without activity.
- `concurrency: {group: loop-<id>, cancel-in-progress: false}`; `timeout-minutes` is the job's
  budget minutes plus 10.
- Minimal `permissions:`: `contents: write` only for `branch` or `draft-pr` delivery,
  `pull-requests: write` only for `draft-pr`. No `environment:` key, so deploy secrets held in
  protected environments stay out of reach.
- Checkout sets `persist-credentials: false`, so no token sits in `.git/config` for the agent
  to read. The run step passes `LOOP_RUN_GIT_TOKEN: ${{ github.token }}`, which only the
  runner's own push reads, and `GH_TOKEN` for the runner's draft PR; the agent's environment
  carries neither.
- A job whose agent reads GitHub (the `issue-triage` recipe, a `Bash(gh ...)` allow rule, or a
  `fix-bug` job about a pull request) also gets `LOOP_RUN_AGENT_GH_TOKEN` from the repository
  secret `LOOP_AGENT_GH_TOKEN`, which the runner hands the agent as `GH_TOKEN`. Create it as a
  fine-grained, read-only token: issues and pull requests read.
- `LOOP_AUTOMATION` comes from the repository variable of that name: set it to `off` and every
  run is refused. A hosted runner cannot keep `.loop/AUTOMATION_OFF` between runs.
- The breaker count, `.loop/runs/<job>/state.json`, is restored and saved with
  `actions/cache`, so the breaker still trips on fresh checkouts.
- A job that delivers needs `test.command` in `.loop/dev_config.json`, so commit that file
  (`loop schedule init` leaves it out of the `.loop/*` ignore line).
- `.loop/runs/` is uploaded as an artifact on every run, pass or fail.
- The runtime install step is a marked placeholder: replace it with the pinned install from
  `docs/DISTRIBUTION.md`.

## cron

```text
0 3 * * * cd /path/to/product && mkdir -p .loop/runs/nightly-tests && /path/to/loop run nightly-tests --host cron >> .loop/runs/nightly-tests/cron.log 2>&1
```

Cron starts with a thinner environment than your shell, so the line uses absolute paths and keeps
stderr and the exit code in the log. Plain cron skips a run the machine slept through.

## systemd

```ini
# ~/.config/systemd/user/loop-nightly-tests.service
[Service]
Type=oneshot
WorkingDirectory=/path/to/product
ExecStart="/path/to/loop" run nightly-tests --host systemd
TimeoutStartSec=100min

# ~/.config/systemd/user/loop-nightly-tests.timer
[Timer]
OnCalendar=*-*-* 03:00:00 UTC
Persistent=true

[Install]
WantedBy=timers.target
```

Enable with `systemctl --user daemon-reload && systemctl --user enable --now loop-nightly-tests.timer`.
`Persistent=true` runs a slot the machine slept through at the next boot or wake.

## launchd

```xml
<!-- ~/Library/LaunchAgents/loop.nightly-tests.plist -->
<plist version="1.0">
<dict>
  <key>Label</key><string>loop.nightly-tests</string>
  <key>ProgramArguments</key>
  <array><string>/path/to/loop</string><string>run</string><string>nightly-tests</string><string>--host</string><string>launchd</string></array>
  <key>WorkingDirectory</key><string>/path/to/product</string>
  <key>StartCalendarInterval</key>
  <array><dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>0</integer></dict></array>
  <key>StandardOutPath</key><string>/path/to/product/.loop/runs/nightly-tests/launchd.log</string>
</dict>
</plist>
```

Load with `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/loop.nightly-tests.plist`.
launchd runs a slot the Mac slept through when it wakes.

## windows

```powershell
$action = New-ScheduledTaskAction -Execute 'C:\path\to\loop.cmd' -Argument 'run nightly-tests --host windows' -WorkingDirectory 'D:\path\to\product'
$triggers = @((New-ScheduledTaskTrigger -Daily -At '03:00'))
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 100)
Register-ScheduledTask -TaskPath '\Loop\' -TaskName 'loop-nightly-tests' -Action $action -Trigger $triggers -Settings $settings
```

`-StartWhenAvailable` runs a missed slot, `IgnoreNew` never starts a second copy, and the time
limit stops a hung run. Task Scheduler has only daily and weekly triggers, so a schedule that
limits the day of the month or the month needs another host.

## claude-loop

Render prints a `/loop <interval> Run loop run <job> --host claude-loop ...` line to type into an
open Claude Code session. It repeats only while that session stays open, on an interval rather
than the cron's clock times: right for "keep my PR green while I am at the desk", wrong for
overnight work.

## claude-cloud

Render prints a "manual setup, unverified" note: ask `/schedule` for a task named `loop-<job>` on
the UTC cron, with the prompt "Run `loop run <job> --host claude-cloud` and follow what it
prints." Prove the cloud setup can install the pinned runtime with a `--dry-run` first; without
`loop` there, a run can only report.

## codex

Render prints a "manual setup, unverified" note and the bare `loop run <job> --host codex` line.
The verified route is an OS or Actions schedule with `"tool": "codex"` in the job: the runner
calls `codex exec --sandbox workspace-write`, which has no network by default, so the runner
delivers. Treat Codex as having no hooks: the sandbox is its guard. A job's `allow` list reaches claude
only; codex and cursor runs ignore it. claude gets `--max-budget-usd` with the budget left before
each session; codex and cursor report no cost, so only the minutes and sessions budgets stop them.

## cursor is a tool, not a host

`"tool": "cursor"` makes the runner start `cursor-agent -p`; one of the hosts above fires it.
Cursor `/loop` repeats only inside an open session (`docs/LOOP_SCHEDULE.md`).

pm2 is not a render host: the old agentic-os pm2 template is dropped. Use cron, systemd or
launchd instead.

## Server-side backstops

No command matcher stops every shell trick, so the last guards sit on the server:

- branch protection on the default branch, and on every other branch a run could reach: on a
  local host the agent runs as you, and code it writes can still use an unencrypted ssh key,
  gh's stored login or the OS keyring;
- deploy secrets only in protected environments, which no rendered workflow names;
- every workflow triggered by push excludes `loop/auto/**` (`branches-ignore`) or holds no
  secret outside a protected environment: a pushed run branch runs it. `loop schedule check`
  warns about this for every job that delivers from github-actions;
- never schedule a run on a repo without branch protection.

The runner pushes only `loop/auto/` branches and has no merge code path. The leash keeps CI
entry points out of a run's reach: a branch that changes `.github/workflows/**`,
`.github/actions/**`, `.gitlab-ci.yml`, `.circleci/**`, `azure-pipelines.yml`, `Jenkinsfile`
or `.buildkite/**` is not delivered.

## Open questions (unverified)

- Claude cloud tasks: can the runtime be installed there, do repo hooks run, what are the
  branch-push limits and the shortest interval?
- Claude Code `/loop`: do recurring ticks expire after some days?
- Codex: does `workspace-write` still default to no network on the pinned codex-cli
  (`harnesses/worker_versions.json`), is there a native schedule, does it run our hooks?
- Cursor: can Automations fire on a time trigger, and what are the `cursor-agent` print-mode flags?
- GitHub Actions: the exact step that installs the pinned runtime, and whether
  `openai/codex-action` works as expected.

Adapted from gbrain/skills/cron-scheduler/SKILL.md and gbrain/docs/guides/cron-schedule.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
