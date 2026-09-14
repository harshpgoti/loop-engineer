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
- Hard enforcement: `loop hooks install --host cursor` wires the protect-tests, stop and
  trace hooks into `.cursor/hooks.json`. Cursor cannot block `stop`; the hook asks the
  agent to continue instead.
