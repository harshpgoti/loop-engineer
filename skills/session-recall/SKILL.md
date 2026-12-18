---
name: session-recall
description: Recalls relevant past loop sessions from the session history. Session-start inlines top hits automatically; /session-recall prints a deeper recall.
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack recall (MIT, Lauren Tan)"
---

# Session Recall

Inherits `docs/SKILL_CONTRACT.md`.

Search the session history and inject top hits before planning or building:
closeout events in `.loop/events.jsonl` plus rows exported from a retired
`state.db` to `.loop/sessions-legacy.jsonl` (`scripts/session_history.py`, plain
words, no query syntax). Automatic recall lives in the manifest's `## Recall`
section; this command is the explicit version and prints its hits - it writes no file.

## Output

Printed, never written to a file (explicit runs only). Return, in this order:

1. **Scope** - the window, the topic and the workspace, stated back
2. **Capsule** - at most 5 bullets: what the work is and where it stands
3. **Threads** - one line each with exactly one tag: `[merged #N]`, `[open PR #N]`,
   `[in flight <branch>]`, `[verified, uncommitted]`, `[reverted #N]` or
   `[planned, not started]`, and its pointer (`loop session --id <id>`, a commit, a PR)
4. **Problems** - at most 5, the recurring ones, including any fix that shipped and was reverted
5. **Next move** - one concrete action
6. The query used and the hit count, and a reminder not to re-ask what a past session
   already answered unless the user wants to change it

## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md`
3. `CURRENT_STATE.md`
4. `HANDOFF.md`, and the decisions and doubts the topic names, by id (`loop entry <ID>`)
5. `loop session -q <words>` when one past decision matters
6. Manifest `## Recall` (or the printed hits after an explicit run)

## Loop

```text
LOCK SCOPE -> SEARCH THE SESSION HISTORY -> SWEEP THE RECORD -> VERIFY AGAINST GIT -> PRINT THE BRIEF
```

1. **Lock the scope first** and state it back: the window (default the last 7 days), the
   topic if one is named, and the active workspace only. Never narrow "all" to "recent"
   quietly, and never read another workspace.
2. **Search** the session history (`loop recall --query "<topic>"`).
3. **Sweep the record**: `git log` over the window, the decisions and doubts dated in it
   (`loop entry --find "<YYYY-MM>"`), where the work stands, and, when `gh` is configured, `gh pr list` and `gh issue list` (read-only).
   An empty source is a finding; an unavailable one is named.
4. **Verify each thread against live git**: the branch exists, the commit is on the base, the
   PR state is current. Tag a thread by what git shows, not by what the record claims.

### Command

`/session-recall`

### Script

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

After recall, read the manifest's core list, and the rest only on its trigger:

```text
the session manifest -> CONTEXT.md -> where the work stands -> the active task
```

Use `loop bootstrap` to print the resolved list for the active workspace.

### Reuse Rule

If a past session or plan file already answers a question, inform the user and do not ask again unless they want to change it.

## When to use

- At the start of `/plan-loop`, `/develop-product`, and `/loop-engine`
- Before asking the user a question that may already be answered in past sessions
- After long gaps between sessions
