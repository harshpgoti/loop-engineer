---
name: status
description: "Summarise the current workspace, gates, tasks, human blockers and the next recommended command into STATUS.md."
metadata:
  origin: "Loop Engineer; adapted from gbrain briefing and daily-task-prep (MIT, Garry Tan) and pstack ketchup and 07-overnight (MIT, Lauren Tan)"
---

# Status

Inherits `docs/SKILL_CONTRACT.md`.

Provide a fast operational snapshot without running a full planning or development loop.

## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. `memories/MEMORY.md`
3. `DOUBTS.md`
4. `plan/main_plan.md`
5. `TASKS.yml`
6. `GATES.yml`
7. `CURRENT_STATE.md`
8. `HANDOFF.md`
9. `plan/PROD-GAP.md`
10. The `## Overnight` section `loop status` renders, when scheduled runs exist
11. The `## Factory` section `loop status` renders, when it has something to show
12. The `## Queue` section `loop status` renders, when the queue has open items

## Loop

```text
READ STATE + RUNS SINCE THE LAST BRIEF -> SUMMARIZE -> WRITE STATUS.md -> UPDATE HANDOFF IF NEEDED
```

### Optional script

Use `scripts/status.py` (`loop status` runs it) for a structured draft, then refine if
needed. It rewrites `STATUS.md`, including the Overnight section.

```bash
python scripts/status.py
```

Custom workspace:

```bash
python scripts/status.py --workspace ../product
```

Workspace detection helper:

```bash
python scripts/detect_workspace.py
```

### Must Include

- current workspace
- product name and phase
- active gate
- active task
- open human blockers
- next recommended command
- the Overnight section, when the workspace has scheduled runs
- the Factory section, when `loop status` renders one
- the Queue section, when `loop status` renders one

## Overnight

`loop status` renders `## Overnight` itself, before Human Blockers, whenever the workspace
has had a scheduled run; with none, the section is absent. Read it; never hand-write it. Inside
a run's worktree the script reads the main workspace (`LOOP_RUN_HOME`), so the morning brief
sees last night's runs.

It covers the runs since the start of the last `morning-brief` run, or the last 24 hours, with
dry runs left out: Done, Waiting on you (each parked action still proposed, with its
`loop pending approve <id>` line), Failed, Lost (started, never reported), Still running,
Breaker tripped, and Cost in USD. Then refine, without changing a count:

1. **Add the detail behind each line.** For a failure, the `STOP:` line of its `REPORT.md` and
   the report path (`loop runs`). For a tripped breaker, `loop schedule reset <job>` for the
   user to run after review. Open doubts from `loop doubts list`.
2. **Make each waiting item decision-ready**, so `STATUS.md` alone is enough to decide it: the
   call, a recommended pick, what it changes for users, the evidence, the risk, and what waiting
   costs when that is more than a delay.
3. **Stamp each source** fresh or STALE with its age. STALE: older than what it reports on (an
   enabled job with no run since its last scheduled fire, a `HANDOFF.md` older than the newest
   commit).
4. **End with Skipped or degraded**: every source you could not read, and why. A job on another
   host (GitHub Actions) keeps its run folder in that host's artifacts, so the section cannot
   count it; unread, it goes here.

Never cut items to hit a word count, and never invent a number. Never run a mutating sync to
look fresh: name the command the user can run instead. The scheduled `morning-brief` job follows
the same rules and asks nothing.

## Queue

`loop status` renders `## Queue` after Overnight, and leaves it out when nothing is open and no
customer bug waits. Read it; never hand-write it. Customer bugs waiting come first, by id and
ref: only the user closes one, with `loop queue close <id>` naming its delivered or merged
branch, or `--why`. Then the agent lane (open, claimed, delivered) and the person lane (open).
`loop queue list` has the titles and branches.

## Factory

`loop status` renders `## Factory` after Overnight and before Human Blockers, and leaves it
out when it has nothing to show. Read it; never hand-write it. Product changes come first:
Loop changes merged in the last 7 days per recipe, reverts made in the last 7 days, recipes on
HOLD with their `loop factory release <recipe>` line, checks waiting for acceptance with their
`loop pending approve <id>` line, and correction classes seen twice with no check. It reads
`.loop/factory/HOLD.json` and never evaluates the HOLD. Then refine, without changing a count:

1. **A HOLD:** its reasons and evidence from `.loop/factory/HOLD.json`. While it stands, `loop run`
   refuses that recipe's jobs on this machine (exit 3). Releasing is the user's call, attended:
   name `loop factory release <recipe>`, never run it. "Every recipe counts as held" means the
   evidence could not be read: name the cause the line gives; a release cannot lift it.
2. **A check waiting:** its rule and command from `plan/CHECKS.json`, its proof and the existing
   sites its baseline excepts from `loop pending list`, and what approving it blocks from then on.
3. **A class with no check:** point at `skills/hookify-rules/enforcement-ladder.md`.

`loop factory report` has the full numbers, but it evaluates the HOLD and can write one, so a
snapshot names it instead of running it. What each line means: `docs/FACTORY.md`.

## Continuation

**Read-only - deliberately does not cascade.** Reporting state and recommending the
next command *is* this command's product, not a continuation failure. See the
read-only exemption in `docs/CONTINUATION.md`.

## Output

Return:

1. `STATUS.md` path
2. Current workspace and product
3. Active gate and task
4. Open human blockers
5. Next recommended command
6. Overnight: done, waiting on you, failed, lost, breaker tripped, cost, and what was skipped
7. Factory: merged, reverted, held, checks waiting for acceptance, classes with no check
8. Queue: customer bugs waiting, then each lane's counts

### Write

- `STATUS.md`
- optional note in `.ai/SESSION_LOG.md`

### Closeout

Tell the user the next command, any human blockers, and the Overnight and Factory items waiting
on them.

`/status` is a fixed snapshot, not a Q&A. If the user wants detail - "why did we decide X?",
"how does Y work?", "what's built vs pending?" - point them at `/ask-loop`
(`skills/ask-loop/SKILL.md`), which answers from full plan and build context.

If open doubts (`DOUBTS.md`) or blocked pre-development gates remain, point the user at
`/resolve-doubts` (`skills/plan-loop/phases/resolve-doubts.md`) to clear them interactively
before starting development.
