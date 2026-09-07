---
name: status
description: Shows current workspace, product, gate, task, human blockers, and next recommended command in STATUS.md. Use when the user types /status or asks what is happening now.
---

# Status

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Provide a fast operational snapshot without running a full planning or development loop.

## Read First

- `skills/status/SKILL.md`
- `memories/MEMORY.md`
- `DOUBTS.md`
- `plan/main_plan.md`
- `TASKS.yml`
- `GATES.yml`
- `CURRENT_STATE.md`
- `HANDOFF.md`
- `plan/PROD-GAP.md`

## Write

- `STATUS.md`
- optional note in `.ai/SESSION_LOG.md`

## Must Include

- current workspace
- product name and phase
- active gate
- active task
- open human blockers
- next recommended command

## Optional Script

Use `scripts/status.py` for a structured draft, then refine if needed.

## Closeout

Tell the user the next command and any human blockers that need attention.

`/status` is a fixed snapshot, not a Q&A. If the user wants detail - "why did we decide X?",
"how does Y work?", "what's built vs pending?" - point them at `/ask-loop`
(`skills/ask-loop/SKILL.md`), which answers from full plan and build context.

If open doubts (`DOUBTS.md`) or blocked pre-development gates remain, point the user at
`/resolve-doubts` (`skills/plan-loop/phases/resolve-doubts.md`) to clear them interactively
before starting development.

## Invocation

Show a quick snapshot of the active product workspace: current product, gate, task, human blockers, and the next recommended command.

## How To Interpret

If the user says `/status`, `status`, `where am I`, `what is next`, or `show current state`, execute this file directly.

## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. `skills/status/SKILL.md`
3. `memories/MEMORY.md`
4. `DOUBTS.md`
5. `plan/main_plan.md`
6. `TASKS.yml`
7. `GATES.yml`
8. `CURRENT_STATE.md`
9. `HANDOFF.md`
10. `plan/PROD-GAP.md`

## Loop

```text
READ STATE -> SUMMARIZE -> WRITE STATUS.md -> UPDATE HANDOFF IF NEEDED
```

<!-- merged from the /status command -->

### Optional Script (invocation)

```bash
python scripts/status.py
```

Custom workspace:

```bash
python scripts/status.py --workspace ../product
```

Workspace detection helper:

```bash
python scripts/detect_workspace.py
```

## Continuation

**Read-only - deliberately does not cascade.** Reporting state and recommending the
next command *is* this command's product, not a continuation failure. See the
read-only exemption in `docs/CONTINUATION.md`.

## Output

Return:

1. `STATUS.md` path
2. Current workspace and product
3. Active gate and task
4. Open human blockers
5. Next recommended command
