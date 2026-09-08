# Grok Build Adapter

Read `AGENTS.md` first - it carries the operating rules, the required reads, the session
lifecycle, and the skill routing for every tool. This file is only what differs in Grok
Build.

```bash
loop session-start --tool grok --command "<slash-command>"
loop session-end --tool grok
```

## What differs here

- Grok Build reads SKILL.md skills from `~/.grok/skills/` (global) and `.grok/skills/`
  (project), and surfaces user-invocable ones as `/<name>`. `loop skills install` writes
  the routers there like any other agent.
- It also auto-reads Claude Code skills, plugins, and `CLAUDE.md`, so `loop team-init`
  reaches it through that channel too. Use `loop skills install --host grok` for a
  Grok-only install.
- Closeout additionally appends to `.ai/SESSION_LOG.md`.
