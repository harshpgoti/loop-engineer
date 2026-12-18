---
name: autonomous-agent-harness
description: "Turn a harness into an autonomous system: persistent memory, task queues, computer use, and scheduled runs through loop schedule."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain minion-orchestrator (MIT, Garry Tan) and pstack benny setup-benny, triage-issue-reports and reproduce-and-fix-issues (MIT, Lauren Tan)"
user-invocable: false
---

# Autonomous Agent Harness

Turn agent harness into a persistent, self-directing agent system using native features, MCP servers, and Loop's runner for anything scheduled.

## Loop Engineer integration

See `docs/shared/loop-engineer-integration.md` (single copy - do not paste here).

Inherits `docs/SKILL_CONTRACT.md`.

## Consent and Safety Boundaries

Autonomous operation must be explicitly requested and scoped by the user. Do not create schedules, dispatch remote agents, write persistent memory, use computer control, post externally, modify third-party resources, or act on private communications unless the user has approved that capability and the target workspace for the current setup.

Prefer dry-run plans and local queue files before enabling recurring or event-driven actions. Keep credentials, private workspace exports, personal datasets, and account-specific automations out of reusable Loop Engineer artifacts.

For work longer than 2 minutes, and for every write outside the repository, follow `skills/autonomous-agent-harness/durable-execution.md` (deadman, locks, the external-write checklist).

## When to use

- User wants an agent that runs continuously or on a schedule
- Setting up automated workflows that trigger periodically
- Building a personal AI assistant that remembers context across sessions
- User says "run this every day", "check on this regularly", "keep monitoring"
- Wants autonomous loop behaviour on top of the host harness
- Needs computer use combined with scheduled execution
### Architecture

Detail: `skills/autonomous-agent-harness/references/details.md` - section "Architecture".

## Core Components

### 1. Persistent Memory

Detail: `skills/autonomous-agent-harness/references/details.md` - section "1. Persistent Memory".

### 2. Scheduled Operations

Scheduling has one owner: `skills/continuous-agent-loop/SKILL.md`. `loop schedule` and `loop run` own every scheduled job (the spec, the check, a dry run, a supervised run, the host setup), each under a budget, a breaker and the kill switch `loop schedule off`. Never create a cron or a scheduled-task MCP job from this skill. A host scheduler, a scheduled-tasks MCP server included, is only an opt-in trigger the user picks: it runs `loop run <job>` and nothing else (`skills/continuous-agent-loop/references/hosts.md`).

### 3. Dispatch / Remote Agents

Trigger agent harness agents remotely for event-driven workflows.

**Dispatch patterns:**

```bash
# Trigger from CI/CD
curl -X POST "https://<host>/dispatch" \
  -H "Authorization: Bearer $HOST_AGENT_API_KEY" \
  -d '{"prompt": "Build failed on main. Diagnose and fix.", "project": "/repo"}'

# Trigger from webhook
# GitHub webhook → dispatch → host agent → fix → PR

# Trigger from another agent
<agent> -p "Analyze the output of the security scan and create issues for findings"
```

### 4. Computer Use

Leverage the host agent's computer-use MCP for physical world interaction.

**Capabilities:**
- Browser automation (navigate, click, fill forms, screenshot)
- Desktop control (open apps, type, mouse control)
- File system operations beyond CLI

**Use cases within the harness:**
- Automated testing of web UIs
- Form filling and data entry
- Screenshot-based monitoring
- Multi-app workflows

### 5. Task Queue

Manage a persistent queue of tasks that survive session boundaries.

**Implementation:**

```
# Task persistence via memory
Write task queue to <agent-config-root>/projects/*/memory/task-queue.md

# Task format
---
name: task-queue
type: project
description: Persistent task queue for autonomous operation
---

## Active Tasks
- [ ] PR #123: Review and draft comments if CI green
- [ ] Monitor deploy: check /health every 30 min for 2 hours
- [ ] Research: Find 5 leads in AI tooling space

## Completed
- [x] Daily standup: reviewed 3 PRs, 2 issues
```

### Loop Engineer Building Blocks

Detail: `skills/autonomous-agent-harness/references/details.md` - section "Loop Engineer Building Blocks".

## Setup Guide

### Step 1: Configure MCP Servers

Ensure these are in `<agent-config-root>.json`:

```json
{
  "mcpServers": {
    "memory": {
      "command": "npx",
      "args": ["-y", "<vendor>/memory-mcp-server"]
    },
    "computer-use": {
      "command": "npx",
      "args": ["-y", "<vendor>/computer-use-mcp-server"]
    }
  }
}
```

### Step 2: Schedules

Set them up through `skills/continuous-agent-loop/SKILL.md`, only when the user asks for one. The morning brief is the `morning-brief` job in `plan/SCHEDULES.json`.

### Step 3: Initialize Memory Graph

```bash
# Bootstrap your identity and context
<agent> -p "Create memory entities for: me (user profile), my projects, my key contacts. Add observations about current priorities."
```

### Step 4: Enable Computer Use (Optional)

Grant computer-use MCP the necessary permissions for browser and desktop control.

## Example Workflows

### Autonomous PR Reviewer (opt-in)

Only when the user asks for it. Review comments are drafts: posting one needs the user's approval, and an unattended run never posts (it parks a `comment` action).

```
Schedule: every 30 min during work hours (a job in plan/SCHEDULES.json)
1. Check for new PRs on watched repos
2. For each new PR:
   - Pull branch locally
   - Run tests
   - Review changes with code-reviewer agent
   - Draft review comments for the user to approve
3. Update memory with review status
```

### Personal Research Agent
```
Schedule: daily at 6 AM (a job in plan/SCHEDULES.json; paid search needs consent)
1. Check saved search queries in memory
2. Run Exa searches for each query
3. Summarize new findings
4. Compare against yesterday's results
5. Write digest to memory
6. Flag high-priority items for morning review
```

### Meeting Prep Agent
```
Trigger: 30 min before each calendar event
1. Read calendar event details
2. Search memory for context on attendees
3. Pull recent email/Slack threads with attendees
4. Prepare talking points and agenda suggestions
5. Write prep doc to memory
```

### Constraints

- Scheduled runs work in their own worktree and session; they share context with interactive sessions only through memory and the run report.
- Computer use requires explicit permission grants. Don't assume access.
- Remote dispatch may have rate limits. Space scheduled jobs to match; `loop schedule check` allows one per 5-minute slot.
- Memory files should be kept concise. Archive old data rather than letting files grow unbounded.
- Always verify that scheduled runs reported: `loop runs` lists a run that never did as lost.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
