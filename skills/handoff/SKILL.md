---
name: handoff
description: "Write or read HANDOFF.md at a chain transition - the durable record that survives session boundaries, tool switches, and model resets. Use for 'what's next'."
metadata:
  origin: "Loop Engineer; adapted from pstack pause-safely and session-pickup (MIT, Lauren Tan) and gbrain eiirp and brain-link-discipline (MIT, Garry Tan)"
---

# Handoff

Inherits `docs/SKILL_CONTRACT.md`.

A small discipline skill that makes `HANDOFF.md` the canonical
hand-off surface. The chain has many skills that write to it
(`/session-end`, `/plan-loop`, `/develop-product`, `/plan-orchestrate`,
`/release-check`, `/feature-converge`); this skill is the source of
truth for *what* HANDOFF.md must contain and *how* to write it well.

## When to use

- A chain run ends (any command's terminus, any Stop Condition, any
  `loop session-end`).
- A sub-task hands control back to its caller (e.g. `/plan-loop`
  hands off to `/develop-product`).
- A session resumes and a previous `HANDOFF.md` must be interpreted.
- A scope change: the active sub-product changes, the active feature
  changes, the active task changes.

### When not to use

| Instead of this skill | Use |
|---|---|
| A short-lived internal note (use a TODO in the task body) | `/task` tools |
| A per-file change (the commit message) | git |
| A human-readable summary for non-engineers | `/docs` |

## Output

Where the work stands: `progress`, `next` and `blocker` on the task it is about (`--product`:
on the product). Each write replaces the last, and `loop session-start` prints them under
`## Progress`. An older workspace keeps `HANDOFF.md`: `## Next action` and `## Standing rules`,
edited in place, and the last three dated entries.

### Write budget

Write the entry with the writer, not by hand:

```bash
loop record handoff --command /develop-product --changed "<what changed>" \
  --blocks "<what it blocks>" --next "<the next action>"
```

It bounds the entry (500 characters a field); `none` clears `--blocks` or `--next`. In an older
workspace entries past the newest three move whole to `plan/archive/HANDOFF_LOG.md` in the same
write. Nobody trims either.

An over-long field is refused. That is the signal that the text is an argument, and an
argument belongs in the decision or evidence record the entry cites - `loop record
decision` and `loop record evidence` keep those.

Standing sections - the undated `##` kind, working rules and next action - are never
rotated, so durable guidance goes there and is kept current in place.

With one record, durable guidance goes in `CONTEXT.md`.

## Failure modes

### Anti-patterns

- **A HANDOFF.md that says "see memory."** The hand-off is the memory;
  pointing the next session at memory is circular.
- **A HANDOFF.md that says "TBD."** The hand-off is the answer; "TBD"
  is the failure to decide.
- **A HANDOFF.md that lists every open doubt.** List the doubts that
  block the next action; a long doubt list is a fog report.
- **A HANDOFF.md that is not written.** The next session cannot
  continue the run; `/session-end` is the only safe recovery.
- **A HANDOFF.md that contradicts the session history.** A session
  ended without writing one; reconcile, do not pick a winner.
## Related Skills

`session-start` / `session-end` - the always-on bookends; this skill is the HANDOFF.md discipline. `plan-loop`, `develop-product` (each task and each run), `feature-converge` (drift found), `release-check` (blockers open) and `prod-gap` (blockers escalated) write a hand-off.

## Required Reads

1. `AGENTS.md`
2. The manifest's `## Progress` (an older workspace: `HANDOFF.md`)
3. `loop session`, `.loop/active-feature.json`
4. the in-flight task's entry (`loop entry <ID>`)

## Loop

```text
READ the current state (active feature, task, doubts) -> `loop record handoff` -> `loop session-end`
```

### What an entry carries

- `--changed`: what changed in this run and what is true now. Name the active feature,
  task and scope by id, and cite evidence by id.
- `--blocks`: the input nobody here controls, and the doubts that block the next action.
- `--next`: one concrete action, and who takes it.
- `--command`: what wrote it. The date is added; `loop session` has the session id.

An entry with nothing to block on leaves `--blocks` out. One that hides an open question
makes the next session rediscover it: add the doubt (`loop doubts add`) and name its id.

### 1. The writing rule

A skill that mutates state writes the hand-off at the end of its
work, before the chain halts or the next skill starts. The hand-off
is **not** a "nice to have"; it is the durability contract.

The session history is searchable but lossy; `HANDOFF.md` is the single source
of truth for the immediate next action.

### 2. The reading rule (picking up)

A skill that resumes a chain reads the hand-off first, before any
other state. The trail is authoritative: `HANDOFF.md` for the next
action, `loop session` for history, and in a run worktree
`.loop/RESUME.md` and `.loop/decisions.tsv`. Do not redo finished
work. Verify each inherited claim with git and `loop verify status`
before building on it; a prior report is not proof. Never read other
workspaces.

### 3. The handoff between roles

When a role hands off to another role (e.g. `architect` -> `builder`),
the hand-off is one entry. The sender writes;
the receiver reads. Its `--next` names the receiver:

```bash
loop record handoff --task T-007 --changed "auth middleware designed" \
  --next "builder picks up at T-007 step 3 (auth middleware): /develop-product"
```

A handoff that does not name the receiver is a TODO, not a handoff.

### 4. Pausing

A pause is explicit: the user asks for one, or the context runs out.
"Keep going" never triggers a pause. Stop at a safe boundary: finish
or back out of the current step and start nothing new. Take no
irreversible step while pausing (no push, PR, merge or deploy). Make
the work durable with a `wip:` commit on your own branch, committed
locally with explicit paths (`git add -- <paths>`), or a stash; never
pushed, and the hand-off says "local, not pushed". Then write the
hand-off. Unattended, the resume note is `.loop/RESUME.md` in the run
worktree plus `loop run-stop --reason SC6 --note "..."`; at a deadline
the runner writes the run folder's `RESUME.md`. Never `/tmp`.

## Continuation

The next session picks up by section 2. A hand-off that names no
receiver or next concrete action is a TODO; the next session cannot
continue.
