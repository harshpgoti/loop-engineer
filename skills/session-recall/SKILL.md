---
name: session-recall
description: Recalls relevant past loop sessions from state.db. Session-start inlines top hits into the manifest automatically; use /session-recall for an explicit deep recall that writes plan/SESSION_RECALL.md.
---

# Session Recall

Inherits `docs/SKILL_CONTRACT.md`.

Search `state.db` and inject top hits before planning or building. Automatic
recall lives in the manifest's `## Recall` section; this command is the
explicit version that writes the full `plan/SESSION_RECALL.md` file.

## Output

- `plan/SESSION_RECALL.md` (explicit runs only)
- Query used and hit count
- Top excerpts to reuse

Return:

1. `plan/SESSION_RECALL.md` path
2. Number of hits and query used
3. Top recalled decisions to reuse
4. Reminder not to re-ask unless the user wants to change something
## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md`
3. `CURRENT_STATE.md`
4. `HANDOFF.md`
5. `plan/SESSION_RECALL.md` if it exists

6. `plan/main_plan.md`
7. `CURRENT_STATE.md`
8. `HANDOFF.md`
9. Manifest `## Recall` (or `plan/SESSION_RECALL.md` after an explicit run)
## Loop

```text
INIT DB -> EXTRACT KEYWORDS -> FTS SEARCH -> WRITE SESSION_RECALL -> POINTER IN HANDOFF
```

### Command

`/session-recall`

### Script

```bash
python scripts/session_recall.py
loop recall
```

```bash
python scripts/session_recall.py
loop recall
```

Custom query:

```bash
python scripts/session_recall.py --query "deployment AWS"
loop recall --query "deployment AWS"
```

### Bootstrap Order

After recall, session reads should follow:

```text
memories/SOUL.md -> memories/USER.md -> memories/MEMORY.md -> CONTEXT.md -> manifest ## Recall
```

Use `loop bootstrap` to print the resolved list for the active workspace.

### Reuse Rule

If a past session or plan file already answers a question, inform the user and do not ask again unless they want to change it.

## When to use

- At the start of `/plan-loop`, `/develop-product`, and `/loop-engine`
- Before asking the user a question that may already be answered in past sessions
- After long gaps between sessions
