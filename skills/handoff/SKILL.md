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

A single `HANDOFF.md` with the canonical seven fields. `loop session-end` writes it;
`loop session-start` reads it. A hand-off missing any field is incomplete, and
`/self-audit` flags it.

### Write budget

Write the entry with the writer, not by hand:

```bash
loop record handoff --command /develop-product   --changed "<what changed>" --blocks "<what it blocks>" --next "<the next action>"
```

It bounds the entry (500 characters a field) **and** the ledger: older entries past the
newest three are pushed to `plan/archive/HANDOFF_LOG.md` during the same write, in
full, so the closeout rotation finds nothing to do.

An over-long field is refused. That is the signal that the text is an argument, and an
argument belongs in the decision or evidence record the entry cites - `loop record
decision` and `loop record evidence` keep those.

Standing sections - the undated `##` kind, working rules and next action - are never
rotated, so durable guidance goes there and is kept current in place.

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
2. `HANDOFF.md` (the active workspace)
3. `loop session`, `.loop/active-feature.json`
4. the in-flight `TASKS.yml` task

## Loop

```text
READ the current state (active feature, task, doubts) -> WRITE HANDOFF.md with the 7 fields -> RUN `loop session-end`
```

### The 7-Field Format

Every `HANDOFF.md` has the same seven fields. The order is fixed. Empty
fields are recorded as "—"; the absence of a field is the bug.

````markdown
# HANDOFF

**Date:** <ISO 8601 with timezone>
**Last command:** <the command that wrote this>
**Active feature:** <feature id, or "—">
**Active task:** <task id, or "—">
**Sub-product / scope:** <slug, or "—">
**Session id:** <`started_at` from `.loop/session.json`>

## State
<one paragraph: what changed in this run; what is true now>

## Open questions
- <doubt ids and one-line descriptions>

## Next concrete action
1. <the exact command, task, or manual action>
2. <fallback if the first is blocked>
````

A hand-off with all seven fields filled is complete. One with "open questions"
empty means the run left no thread for the next session, which will rediscover
the question instead.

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
the hand-off is a single `HANDOFF.md` update. The sender writes;
the receiver reads. The hand-off names the receiver:

```markdown
## Next concrete action
1. The `builder` role picks up at T-007 step 3 (auth middleware).
2. The `builder` runs `/develop-product` on T-007.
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
