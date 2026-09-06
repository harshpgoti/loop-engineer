---
name: session-recall
description: Recalls relevant past loop sessions from state.db. Session-start inlines top hits into the manifest automatically; use /session-recall for an explicit deep recall that writes plan/SESSION_RECALL.md.
---

# Session Recall

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Search `state.db` and inject top hits before planning or building. Automatic
recall lives in the manifest's `## Recall` section; this command is the
explicit version that writes the full `plan/SESSION_RECALL.md` file.

## Command

`/session-recall`

## Read First

1. `plan/main_plan.md`
2. `CURRENT_STATE.md`
3. `HANDOFF.md`
4. Manifest `## Recall` (or `plan/SESSION_RECALL.md` after an explicit run)

## Script

```bash
python scripts/session_recall.py
loop recall
```

## Bootstrap Order

After recall, session reads should follow:

```text
memories/SOUL.md -> memories/USER.md -> memories/MEMORY.md -> CONTEXT.md -> manifest ## Recall
```

Use `loop bootstrap` to print the resolved list for the active workspace.

## Reuse Rule

If a past session or plan file already answers a question, inform the user and do not ask again unless they want to change it.

## Output

- `plan/SESSION_RECALL.md` (explicit runs only)
- Query used and hit count
- Top excerpts to reuse
