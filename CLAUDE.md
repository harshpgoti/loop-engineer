# Claude Code Adapter

Read `AGENTS.md` first - it carries the operating rules, the required reads, the session
lifecycle, and the skill routing for every tool. This file is only what differs in Claude
Code.

```bash
loop session-start --tool claude --command "<slash-command>"
loop session-end --tool claude
```

## What differs here

- Claude Code unifies skills and slash commands, so `/name` resolves directly to
  `skills/<name>/SKILL.md`. No separate command namespace to install into.
- Use **Plan mode** for architecture and PRD work, **Agent mode** for implementation.
- Review closeout runs `skills/code-reviewer/SKILL.md`; document findings before handoff.
- Hard enforcement: `loop hooks install` wires the protect-tests, stop and trace hooks into
  `.claude/settings.json`. Library-tier skills install with their descriptions hidden
  (`disable-model-invocation`) and stay typable as `/name`.
