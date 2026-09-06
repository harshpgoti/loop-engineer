# Always-on Session Lifecycle

Cross-tool persistent memory that works in **any agent tool**, not only Cursor.

Users invoke Loop through slash commands or natural language. The `loop` shell calls
shown below are internal runtime operations performed by the coding agent; they are
documented here for maintainers and harness integrations, not as user steps. See
`docs/INTERNAL_RUNTIME.md`.

## Principle

Memory lives in the **workspace folder** (the folder you run in), not in chat history. Every tool reads and writes the same files.

## Two commands (agents run these - not users)

| Phase | CLI | Slash |
|-------|-----|-------|
| Start | `loop session-start` | `/session-start` |
| End | `loop session-end` | `/session-end` |

## Session start

```bash
loop session-start --command /develop-product --tool cursor
```

Produces:

| File | Purpose |
|------|---------|
| `plan/SESSION_MANIFEST.md` | **Read first** - core reads + on-demand triggers, `## Recall`, `## Last session` |
| `plan/AUTO_SKILLS.md` | Frontend motion skills (on match only) |
| `.loop/session.json` | Session metadata (fingerprints, last summary/review) |

`state.db` carries recall hits and closeout summaries - no session files beyond
the manifest.

## Session end

```bash
loop session-end --summary "Completed TASK-005; next: deploy staging"
```

Produces:

| File | Purpose |
|------|---------|
| `state.db` | Closeout row (summary + memory-review line) |
| `.loop/pending/**` | Writes awaiting a human decision - **not** this workspace's own memory |

Closeout writes this workspace's `memories/MEMORY.md` itself. The queue holds
only agent-authored skill files a human must judge. A normal single-product
loop never fills it.

```bash
loop pending list             # what is actually waiting
loop pending dedupe           # collapse identical proposals from older versions
loop pending approve <id>     # decide one at a time
```

## Tool integration

| Tool | How |
|------|-----|
| **Cursor** | Same CLI; optional: Cursor hook on session start (see below) |
| **Claude Code** | Read `CLAUDE.md`; commands route to `commands/session-start.md` + `session-end.md` |
| **Codex / OpenCode / Grok / Pi** | Read `CODEX.md`, `OPENCODE.md`, `GROK.md`, `PI.md` |
| **Any other coding agent** | Read `AGENTS.md`; run the same `loop session-start` / `session-end` CLI |

### Optional Cursor hook (local)

Add to `.cursor/hooks.json` in your product repo (not required - agents can run CLI manually):

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [{ "command": "loop session-start --tool cursor" }],
    "stop": [{ "command": "loop session-end --tool cursor" }]
  }
}
```

Adjust paths if `loop` is not on PATH (use full path to `~/.loop-engineer/bin/loop`).

## When to run

| Situation | Start | End |
|-----------|-------|-----|
| `/plan-loop`, `/develop-product`, `/loop-engine` | Yes | Yes |
| Switching Cursor → Claude Code mid-product | Yes (refreshes manifest) | End previous tool first |
| Quick question in product repo | Start if touching plan/code | End if you changed state files |

## Bootstrap read order

After `session-start`, read files in order from `plan/SESSION_MANIFEST.md`:

```text
SESSION_MANIFEST (core 7) → SOUL → USER → MEMORY → CONTEXT → main_plan → HANDOFF
```

On demand per the manifest's triggers: DOUBTS, TASKS/GATES or BUILD_CONTEXT,
feature spec/plan/tasks, AUTO_*. `loop recall` writes `plan/SESSION_RECALL.md`
explicitly; `loop memory review` writes `plan/MEMORY_REVIEW.md` explicitly.

Verify: `loop bootstrap`

## Related

- `docs/DATA_LAYOUT.md` - where memory files live
- `skills/session-lifecycle/SKILL.md`
- `skills/memory-review/SKILL.md`
