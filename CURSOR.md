# Cursor Adapter

Read `AGENTS.md` first - it carries the operating rules, the required reads, the session
lifecycle, and the skill routing for every tool. This file is only what differs in Cursor.

```bash
loop session-start --tool cursor --command "<slash-command>"
loop session-end --tool cursor
```

## What differs here

- Cursor routes `/name`. If it does not, read `skills/<name>/SKILL.md` directly and
  execute it - never ask the user to paste a boot prompt.
- Cursor loop mode takes the command as an argument:

  ```text
  /loop 2h /loop-engine
  ```

  The loop still routes through `skills/`.
- Optional Cursor hooks: `docs/SESSION_LIFECYCLE.md`.
