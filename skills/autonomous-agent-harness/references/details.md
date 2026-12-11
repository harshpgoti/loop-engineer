# autonomous-agent-harness - details

Moved verbatim from `skills/autonomous-agent-harness/SKILL.md` to keep the skill body under 1,000 words.
Read the section a pointer names when the work reaches it.

## When to use

### Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                    agent harness Runtime                        │
│                                                              │
│  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌─────────────┐ │
│  │  Crons   │  │ Dispatch │  │ Memory   │  │ Computer    │ │
│  │ Schedule │  │ Remote   │  │ Store    │  │ Use         │ │
│  │ Tasks    │  │ Agents   │  │          │  │             │ │
│  └────┬─────┘  └────┬─────┘  └────┬─────┘  └──────┬──────┘ │
│       │              │             │                │        │
│       ▼              ▼             ▼                ▼        │
│  ┌──────────────────────────────────────────────────────┐    │
│  │              Loop Engineer Skill + Agent Layer                  │    │
│  │                                                      │    │
│  │  skills/     agents/     commands/     hooks/        │    │
│  └──────────────────────────────────────────────────────┘    │
│       │              │             │                │        │
│       ▼              ▼             ▼                ▼        │
│  ┌──────────────────────────────────────────────────────┐    │
│  │              MCP Server Layer                        │    │
│  │                                                      │    │
│  │  memory    github    exa    supabase    browser-use  │    │
│  └──────────────────────────────────────────────────────┘    │
└──────────────────────────────────────────────────────────────┘
```
<!-- architecture -->

## Core Components

### 1. Persistent Memory

Use agent harness's built-in memory system enhanced with MCP memory server for structured data.

**Built-in memory** (`<agent-config-root>/projects/*/memory/`):
- User preferences, feedback, project context
- Stored as markdown files with frontmatter
- Automatically loaded at session start

**MCP memory server** (structured knowledge graph):
- Entities, relations, observations
- Queryable graph structure
- Cross-session persistence

**Memory patterns:**

```
# Short-term: current session context
Use TodoWrite for in-session task tracking

# Medium-term: project memory files
Write to <agent-config-root>/projects/*/memory/ for cross-session recall

# Long-term: MCP knowledge graph
Use mcp__memory__create_entities for permanent structured data
Use mcp__memory__create_relations for relationship mapping
Use mcp__memory__add_observations for new facts about known entities
```
<!-- 1-persistent-memory -->

### 2. Scheduled Operations (Crons)

Recurring operations are jobs in `plan/SCHEDULES.json`, owned by
`skills/continuous-agent-loop/SKILL.md`. Never create them by hand with a cron line or a
scheduled-task tool.

```bash
loop schedule init                      # the spec, every job disabled; ignores .loop/* except dev_config.json
loop schedule check                     # fails closed on a bad key, budget or stop_at
loop run daily-pr-review --dry-run      # what a run would do; nothing starts
loop schedule render --host <host> daily-pr-review   # prints the host entry; installs nothing
```

The host only fires `loop run <job>`. The OS scheduler, GitHub Actions, a Claude cloud task,
or a scheduled-tasks MCP server when the user opts into one: each is a trigger, never the
place the prompt, budget or permissions live. A scheduled-tasks MCP server is not a render
host, so its entry is set up by hand with the same one-line command.

**Useful schedule patterns** (UTC unless the job sets `timezone`):

| Pattern | Schedule | Use Case |
|---------|----------|----------|
| Daily standup | `0 9 * * 1-5` | Review PRs, issues, deploy status |
| Weekly review | `0 10 * * 1` | Code quality metrics, test coverage |
| Hourly monitor | `0 * * * *` | Production health, error rate checks |
| Nightly build | `0 2 * * *` | Run full test suite, security scan |
<!-- 2-scheduled-operations-crons -->

### Loop Engineer Building Blocks

| Capability | Loop Engineer Equivalent | How |
|------------|---------------|----|
| Scheduled dispatch | `loop schedule` + `loop run` | A host scheduler fires `loop run <job>`, which runs the session under its budget and guard |
| Memory System | session management + memory | Built-in persistence + knowledge graph |
| Tool Registry | MCP servers | Dynamically loaded tool providers |
| Orchestration | Loop Engineer skills + agents | Skill definitions direct agent behavior |
| Computer Use | computer-use MCP | Native browser and desktop control |
| Context Manager | session management + memory | Loop Engineer session lifecycle |
| Task Queue | memory-persisted task list | task tracking + memory files |
<!-- loop-engineer-building-blocks -->
