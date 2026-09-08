# Cline Adapter

Read `AGENTS.md` first - it carries the operating rules, the required reads, the session
lifecycle, and the skill routing for every tool. This file is only what differs in
[Cline](https://cline.bot), across all three surfaces: the VS Code / JetBrains extension,
the CLI, and the SDK.

```bash
loop session-start --tool cline --command "<slash-command>"
loop session-end --tool cline
```

## Two namespaces

A Cline skill is not reachable at `/<name>`, so `loop skills` writes both:

| | Path | Reached by |
|---|------|-----------|
| Skills | `~/.cline/skills/loop-<name>/SKILL.md` | The model via `use_skill`, or the user picking `loop-<name>` from the `/` menu |
| Workflows | `~/Documents/Cline/Workflows/<name>.md` | The user typing `/<name>.md` - Cline's workflow invocation includes the extension |

Cline requires a skill's `name` frontmatter to equal its directory name; the routers write
`loop-<name>` in both. Skills load on demand - only name and description sit in context
until one triggers - so every router can be installed at no cost to the context window.

`loop skills install --project` writes `.cline/skills/loop-<name>/SKILL.md` and
`.clinerules/workflows/<name>.md`, both safe to commit. A workspace workflow shadows a
global one of the same name, so a repo can pin its own version of a command. Cline also
reads `.claude/skills/`, covering a project that already carries Claude Code routers.

```bash
ls ~/.cline/skills ~/Documents/Cline/Workflows
```

## What differs in the loop

- Use **Plan mode** for architecture and PRD work, **Act mode** for implementation.
- Cline reads `AGENTS.md` (including cross-tool `~/.agents/AGENTS.md`) and `.clinerules/`.
  Loop writes no rules file: rules are always-on context, and routing belongs in
  on-demand skills and workflows.
