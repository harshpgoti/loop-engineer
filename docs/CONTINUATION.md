# Continuation Contract

**A loop command runs to its terminus, not to the end of its own chunk - and it stops
honestly when the work cannot go further.**

Loop Engineer is a loop engine rather than a set of scripts the user chains by hand.
If a command finishes its slice and replies *"now run `/spec-checklist`"* for work it
could have done itself, fix the command. Continuing is the default. Faking progress to
keep continuing is never acceptable.

## The four rules

### 1. Run to terminus

Every command declares a **terminus**: the furthest state it owns. The agent cascades
through intermediate phases until it reaches the terminus or a Stop Condition.

> **Never end a turn by instructing the user to run a command you could have run.**

The next phase is the next thing to execute, not a suggestion to relay.
`scripts/plan_phase.py` and `scripts/build_phase.py` recompute the phase from state, so
after finishing a phase, recompute and continue.

### 2. Reconcile side effects in the same run

If what you did invalidates something else, fix it now:

| You changed | Also reconcile |
|---|---|
| A spec / requirement | `spec.md`, `clarifications.md`, and the tasks derived from it |
| Anything behind a passed gate | `loop write status <gate> blocked --note "<why>"`, and add the rework tasks |
| Scope of a built feature | `loop write task` for the rework + flag drift for `/feature-converge` |
| A durable decision | `loop record decision`, plus `loop doubts resolve` for the doubt it answers |
| Anything at all | `loop record handoff` and `loop record memory` at closeout |

If a consequence cannot be executed now (needs the build, needs the user), **record it
as a task or doubt** - that still counts as reconciling. Silently leaving stale state
does not.

### 3. Progress is what the checks say, not what the narrative says

Under pressure to finish, coding agents exploit the evaluation instead of doing the
task - the first exploit arrived by round 4 under pressure versus round 20 without,
and explicit anti-exploit wording cut exploitation from 100% to 8% (arXiv:2604.20200).
So, in every command:

- A red test is a finding, not an obstacle. Fix the code or file the doubt.
- Never edit an existing test, special-case an input, hardcode an expected output, or
  suppress an error to reach green.
- When the request itself changes the behaviour a test checks, update that test in the
  same change and list it in the report (test, old and new assertion, why). That needs
  no separate approval (`AGENTS.md` #10).
- A task is done when `loop verify done <task>` accepts it - a green run for the
  current source, or a waiver that states why tests could not run. Not when it looks done.
- A skipped suite is reported as skipped, never as passing.

### 4. Stop only on a Stop Condition - and say why

Legitimate reasons to stop before the terminus. Only `loop run` makes a run unattended,
never chat phrases; there, follow the last column and `skills/loop-engine/unattended.md`,
recording each stop with `loop run-stop`.

| Stop Condition | Unattended |
|---|---|
| 1. **User decision required** - a real choice the plan and code cannot settle (strategic pivot, irreversible scope call, vendor lock-in) | `loop doubts add`, park the item, go on |
| 2. **Human-approval gate** - `GATES.yml` requires approval, or the action is high-risk, external or irreversible (deploy, spend, send, publish, delete) | Park the action, stop that line |
| 3. **Sensitive-data boundary** - regulated data before `G-SENSITIVE-DATA` passes | Stop the whole run |
| 4. **Missing information** that cannot be safely defaulted or found | As 1: fail closed, never guess |
| 5. **A check stays red** after a real attempt, and the fix needs a product decision or missing knowledge | Stop with findings; after 2 re-opens, record what each round tried |
| 6. **Context exhaustion** - run `/session-start` first, then continue | Wip commit on the run branch, `.loop/RESUME.md`; relaunched while budget lasts |

When you stop, report **which condition fired, what you tried, and what you need**.
Stopping at a named blocker is a success; a green result built on a weakened check is a
failure.

## Termini

| Command | Cascades through | Terminus |
|---|---|---|
| `/plan-loop` | grill → resolve-doubts → (council when contested) → (ultraplan) → spec-clarify → spec-checklist → task-compiler | Tasks compiled + go/no-go for build |
| `/spec-clarify` | → spec-checklist → resolve-doubts → task-compiler | Same as above |
| `/spec-checklist` | → resolve-doubts → task-compiler | Same as above |
| `/resolve-doubts` | → task-compiler (on GO) | Same as above |
| `/ultraplan-loop` | one step's pack → feature spec → clarify → checklist → resolve-doubts → task-compiler | Step fully planned, tasks compiled + go/no-go for build |
| `/develop-product` | **doubts asked** → task → diff → `loop test` → review → converge → `loop verify done` → release | Task verified and done, gates evaluated, drift checked |
| `/loop-engine` | plan terminus **→ crosses into build when gates pass**. With a `## Chain` block: the chain's stages in order, each closed by its evidence (`loop skills chain`) | Build slice complete. With a chain: its last offered stage done, or a named Stop Condition - deploy always stops once, at Stop Condition 2 |
| `/revise-plan` | edit → reconcile gates/tasks | Plan consistent, rework tasks created |
| `/feature-new` | → spec-clarify → … | Planning terminus |
| `/setup-loop-engine` | setup → wire agents | Workspace ready |

**Read-only commands do not cascade** (`/ask-loop`, `/status`, `/doctor`, `/prod-gap`,
`/release-check`): they report and hand off by design. They still state the
recommended next command.

## Applying it in a command file

Every mutating command carries both sections:

```markdown
## Continuation

Terminus: <furthest state this command owns>.
After this work, continue automatically to <next>; recompute the phase and keep going
until terminus or a Stop Condition.

## Failure modes

- <condition> - report what is needed and why
```

## Anti-patterns

- ❌ "Planning is complete. Now run `/spec-checklist`." → ✅ run it, then report both.
- ❌ Ending after one phase because the phase file said `Next phase: X`.
- ❌ Changing a requirement and leaving a task that describes the old one.
- ❌ Marking a gate passed, or a task done, while its criteria are unmet.
- ❌ Editing the test, or catching the exception, so the loop can continue.
- ❌ Cascading past a human-approval gate because "the loop should continue".
