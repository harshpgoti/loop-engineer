---
name: session-recall
description: Recalls relevant past loop sessions from the session history. Session-start inlines top hits automatically; /session-recall prints a deeper recall.
---

# Session Recall

Inherits `docs/SKILL_CONTRACT.md`.

Search the session history and inject top hits before planning or building:
closeout events in `.loop/events.jsonl` plus rows exported from a retired
`state.db` to `.loop/sessions-legacy.jsonl` (`scripts/session_history.py`, plain
words, no query syntax). Automatic recall lives in the manifest's `## Recall`
section; this command is the explicit version and prints its hits - it writes no file.

## Output

- The hits, printed (explicit runs only); `loop session --id <id>` prints one in full
- Query used and hit count
- Top excerpts to reuse

Return:

1. The hits, each with its `loop session --id` pointer
2. Number of hits and query used
3. Top recalled decisions to reuse
4. Reminder not to re-ask unless the user wants to change something
## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md`
3. `CURRENT_STATE.md`
4. `HANDOFF.md`
5. `loop session -q <words>` when one past decision matters

6. `plan/main_plan.md`
7. `CURRENT_STATE.md`
8. `HANDOFF.md`
9. Manifest `## Recall` (or the printed hits after an explicit run)
## Loop

```text
EXTRACT KEYWORDS -> SEARCH THE SESSION HISTORY -> PRINT HITS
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
