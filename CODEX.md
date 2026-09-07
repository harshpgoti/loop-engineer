# Codex Adapter

Codex should use the same canonical loop as every other agent.

## Always-on lifecycle

Run at every Codex session that touches the product:

```bash
loop session-start --tool codex --command "<slash-command>"
loop session-end --tool codex
```

Read `plan/SESSION_MANIFEST.md` first. See `docs/SESSION_LIFECYCLE.md`.

## Commands

Every command is **one document**: `skills/<name>/SKILL.md`. Its frontmatter
`description` is the trigger and its body is the procedure. There is no `commands/`
directory and no command table to keep in sync - a second copy drifts stale every time
a command is added, which is exactly what happened to the one this replaced.

Codex invokes by skill name or natural language.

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

- Do not ask the user to paste boot prompts.
- Use `skills/` as the canonical skill source.
- Update `memories/MEMORY.md`, `DOUBTS.md`, and `HANDOFF.md` before ending.
- Synthetic data only until sensitive-data gates pass.
