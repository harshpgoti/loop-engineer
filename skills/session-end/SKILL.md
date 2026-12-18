---
name: session-end
description: "Always-on memory closeout: run before stopping in any tool to update memory, handoff and closeout records."
metadata:
  origin: "Loop Engineer; adapted from gbrain eiirp and brain-link-discipline (MIT, Garry Tan) and pstack pause-safely (MIT, Lauren Tan)"
---

# session-end

Inherits `docs/SKILL_CONTRACT.md`.
Always-on memory closeout - run **before stopping** in any tool. `skills/session-start/SKILL.md`
is the opening bookend.

## Required Reads

1. `AGENTS.md`
2. The last closeout (`loop session`): its `session.ended` event carries summary, review and actions
3. the active feature pointer and the in-flight task

### Wired into

Every `/plan-loop`, `/develop-product`, `/loop-engine` closeout - always run this last.

## Loop

1. RUN `memory-review` (default applies directly to this workspace's memory;
   `--stage` only when the user explicitly asks for approval-gated writes)
2. RUN `session-start` if the session was long or the context is heavy
3. RECORD a one-line summary (`loop session-end --summary`) in the session history
4. RECORD the hand-off with the next concrete action (`skills/handoff/SKILL.md`)

### Agent (mandatory)

Record first, then close, in one call:

```bash
loop record handoff --command "<active-command>" --changed "<what changed>" --blocks "<what waits, on whom>" --next "<next action>"
loop record memory --note "<what a later session must know>"   # only when there is something
loop doubts add "<title>" "<question>" --default "<answer>"    # each question left open
loop session-end --command "<active-command>" --summary "<one-line progress>"
```

In an unattended run (started by `loop run`) the agent never pushes. Before it stops it
records why with `loop run-stop --reason <terminus|SC1..SC6> --note "<one line>"`; any
delivery is the runner's.

### Default behavior

Memory curation **writes** this workspace's `memories/MEMORY.md` directly. The loop
maintains its own memory; the user is never left with a queue to drain.

Stage for approval instead (only when the user asks):

```bash
loop session-end --stage
```

### What session-end does

1. Keeps the state files small by code: what is finished moves whole to `plan/archive/`,
   here or at the next start. No agent compacts, trims or summarises a state file
   (`docs/SKILL_CONTRACT.md` -> Ledgers).
2. Curates memory (dedupe, trim, closeout proposals)
3. Mines the session transcript for corrections, repeated mistakes, and injection attempts (`skills/conversation-analyzer/SKILL.md`), promoting eligible observations to staged records (`skills/learn-curator/SKILL.md`) when `.loop/learning/` has candidates
4. Records the memory-review line (usage vs limits) in the `session.ended` event + session metadata - no review file
5. **Writes** `memories/MEMORY.md` for this workspace - no approval step

   It backs up and writes the file only when its content changes.
6. Runs `feature converge` for mutating planning/development commands when an active feature exists
7. Rebuilds the reference graph only when the session changed source files (fingerprint-gated)
8. Records the closeout summary in a `session.ended` event (`.loop/events.jsonl`, searchable with `loop session -q`) + session metadata - the next manifest renders it as `## Last session`
9. Writes `ended_at` before that event, so a failed write never holds the Stop hook (the events log and session log keep bounded tails)

Nothing is left for the user to run. `.loop/pending/` collects only
agent-authored skill files waiting for a human decision - a single-product
loop never fills it.

### What HANDOFF.md has to carry

The next agent starts cold. `HANDOFF.md` is the only thing that survives the gap, so it is
written for someone with no memory of this session and no way to ask you a question.

**Reference, never restate.** Anything already captured elsewhere - a spec, a decision, a
task's acceptance criteria, a commit, a diff - gets named by its path, not copied. A copy goes
stale the moment the original moves, and a handoff full of stale copies is worse than a short
one. Say what changed and where it lives.

**Link what informed a decision.** A finding that shaped a decision is recorded with
`loop record evidence` and cited by its id in the hand-off or the decision, never left only in
the chat. Paths are repo-relative and resolve (`git ls-files --full-name <file>` derives one;
never guess a path). A commit or branch that was not pushed is marked "local, not pushed".

Four things, in this order:

1. **Continue here** - the state the next agent inherits, in a few sentences. What is done,
   what is verified, and what must not be repeated.
2. **The immediate next action** - one thing, specific enough to start on. Not a menu.
3. **What is waiting on an input you do not control** - the task, and the exact input that
   unblocks it. This is what stops the next session re-attempting work that cannot succeed.
4. **Load these** - the command to run, and the skills that apply to this particular work.
   The next agent cannot infer that a red test means `skills/diagnose-loop/SKILL.md`, or that
   a seam decision means `skills/codebase-design/SKILL.md`. Name them.

**Redact.** `AGENTS.md` #6 applies here too: no credentials, no regulated data, no customer
identifiers - not in a path, a sample payload, or a quoted error.

## Output

1. `session.ended` event appended (summary, memory-review line, actions)
2. `HANDOFF.md` rewritten: next action, standing rules, last three entries
3. Memory applied directly (or staged with `--stage`)
4. Next command

## Continuation

A session that ended in a Stop Condition is resumed by `/session-start`. A session that ended cleanly is a natural place to start a new chain run.

## See also

- `docs/SESSION_LIFECYCLE.md`
- `skills/session-start/SKILL.md`
- `skills/memory-review/SKILL.md`

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
