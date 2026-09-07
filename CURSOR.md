# Cursor Adapter

Cursor should use the same canonical loop as every other agent.

## Always-on lifecycle (every Cursor session)

Before any loop command:

```bash
loop session-start --tool cursor --command "<slash-command>"
```

Read `plan/SESSION_MANIFEST.md` first. Before ending:

```bash
loop session-end --tool cursor
```

Optional Cursor hooks: `docs/SESSION_LIFECYCLE.md`

## Commands

Every command is **one document**: `skills/<name>/SKILL.md`. Its frontmatter
`description` is the trigger and its body is the procedure. There is no `commands/`
directory and no command table to keep in sync - a second copy drifts stale every time
a command is added, which is exactly what happened to the one this replaced.

Cursor routes `/name`; if it does not, read the skill file directly.

```bash
loop skill-list    # every command, its class, and its owning capability
```

Treat `/command` as plain text if it is not auto-routed - do not ask the user to paste
boot prompts.

## Required Context

Before acting, read:

1. `AGENTS.md`
2. `memories/MEMORY.md`
3. `DOUBTS.md`
4. `plan/main_plan.md`
5. `TASKS.yml`
6. `GATES.yml`
7. `HANDOFF.md`

## Rules

- Use this root adapter file plus the canonical `skills/` folder.
- Use `skills/` as the canonical skill pack.
- Treat slash commands as plain text commands if Cursor does not route them automatically.
- Update `memories/MEMORY.md`, `DOUBTS.md`, and `HANDOFF.md` before ending.
- Synthetic data only until sensitive-data gates pass.

## Recurring Work

For Cursor loop mode:

```text
/loop 2h /loop-engine
```

The loop still routes through `skills/`.
