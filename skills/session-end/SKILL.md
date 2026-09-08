---
name: session-end
description: "Always-on memory closeout - run **before stopping** in any tool. Invoke when the user types /session-end or asks for this workflow."
---

# session-end

Inherits `docs/SKILL_CONTRACT.md`.
Always-on memory closeout - run **before stopping** in any tool.

## Required Reads

1. `AGENTS.md`

2. `skills/session-lifecycle/SKILL.md`
3. `state.db` closeout entry (the last "Session ended" row carries summary + review)
4. the active feature pointer and the in-flight task

### Wired into

Every `/plan-loop`, `/develop-product`, `/loop-engine` closeout - always run this last.

## Loop

1. RUN `memory-review` (default applies directly to this workspace's memory;
   `--stage` only when the user explicitly asks for approval-gated writes)
2. RUN `session-start` if the session was long or the context is heavy
3. APPEND a one-line entry to `state.db` summarising the session
4. UPDATE `HANDOFF.md` with the next concrete action

### Agent (mandatory)

After updating `HANDOFF.md`, `DOUBTS.md`, and `memories/MEMORY.md`:

```bash
loop session-end --command "<active-command>" --summary "<one-line progress>"
```

### Default behavior

Memory curation **writes** this workspace's `memories/MEMORY.md` directly. The loop
maintains its own memory; the user is never left with a queue to drain.

Stage for approval instead (only when the user asks):

```bash
loop session-end --stage
```

## Output

1. `state.db` row appended (summary + memory-review line)
2. `HANDOFF.md` updated
3. Memory applied directly (or staged with `--stage`)
4. Next command

## Continuation

A session that ended in a Stop Condition is resumed by `/session-start`. A session that ended cleanly is a natural place to start a new chain run.
