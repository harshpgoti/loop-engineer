---
name: session-lifecycle
description: Always-on session start/end for any tool. Run loop session-start before work and loop session-end before stopping. Regenerates plan/SESSION_MANIFEST.md and runs memory review.
user-invocable: false
---

# Session Lifecycle (Always-on)

Inherits `docs/SKILL_CONTRACT.md`.

Lifecycle transitions are also appended idempotently to `.loop/events.jsonl` through
`scripts/event_store.py`; payload keys associated with credentials are redacted before write.

Persistent memory that works in **Cursor, Claude Code, Codex, OpenCode, Grok, or any LLM with filesystem access** - not tied to one IDE.

## Loop

### Command

| When | Command | Slash |
|------|---------|-------|
| **Before any loop work** | `loop session-start` | `/session-start` |
| **Before stopping** | `loop session-end` | `/session-end` |

Optional flags:

```bash
loop session-start --command /develop-product --tool cursor
loop session-end --summary "Built hero section; next: API wiring"
```

### What session-start does

1. Ensures memory layout (`memories/`, `state.db`, etc.) in the folder you run in - that folder is the workspace, no detection
2. Recalls past sessions from `state.db` → inline `## Recall` in the manifest (top 5, one line each)
3. Auto-selects skills only when product signals match, rendered inline in the manifest's `## Auto-selected` block; reuses previous picks when nothing changed and there is no new user text
4. Runs each workspace scan once (doubts, freshness, evidence, graph, reconcile, release) and shares the result between maintenance and the manifest
5. Retires folded generated files (`SESSION_RECALL.md`, `SESSION_CLOSEOUT.md`, `MEMORY_REVIEW.md`, `AUTO_*.md`) left by older versions, and prunes retired metadata keys
6. Writes **`plan/SESSION_MANIFEST.md`** - core reads first (7 files), everything else on demand with its trigger
7. Logs to `state.db`

Skips rescans and rebuilds when product state is unchanged since the last start (fingerprint-gated) - a repeat start costs a recall query plus a manifest render.

### What session-end does

1. **Enforces the state budget** (`loop budget`) - every canonical state file has a
   declared byte ceiling in `scripts/state_budget.py`. Dated ledgers (`HANDOFF.md`,
   `CURRENT_STATE.md`) rotate their oldest entries to `plan/archive/` with a pointer;
   entry-shaped files (`DECISIONS.md`, `EVIDENCE_LOG.md`, `TASKS.yml`, `DOUBTS.md`) are
   reported for `loop archive`, which stays deliberate because *settled* is a judgement.
   Nothing is ever summarized - whole blocks move, so the full text is always one file away.
2. Curates memory (dedupe, trim, closeout proposals)
3. Mines the session transcript for corrections, repeated mistakes, and injection attempts (`skills/conversation-analyzer/SKILL.md`), promoting eligible observations to staged records (`skills/learn-curator/SKILL.md`) when `.loop/learning/` has candidates
4. Records the memory-review line (usage vs limits) in `state.db` + session metadata - no review file
5. **Writes** `memories/MEMORY.md` for this workspace - no approval step
6. Runs `feature converge` for mutating planning/development commands when an active feature exists
7. Rebuilds the reference graph only when the session changed source files (fingerprint-gated)
8. Records the closeout summary in `state.db` + session metadata - the next manifest renders it as `## Last session`
9. Logs closeout to `state.db` (sessions pruned past retention; events log and session log keep bounded tails)

Nothing is left for the user to run. `.loop/pending/` collects only
agent-authored skill files waiting for a human decision - a single-product
loop never fills it.

### Parent-context assimilation

Sub-products are scopes in this workspace (`plan/products/<slug>/`), not
separate workspaces - there is nothing to sync across. A scope's plan, spec,
and tasks live here; cross-scope contracts are checked deterministically
(`loop scope check`), and that check remains an explicit diagnostic command
for a requested mid-session recheck only.

### Agent rules (all tools)

1. **First action** when user runs `/plan-loop`, `/develop-product`, `/loop-engine`, or any product work: `loop session-start` (workspace = the folder you run in)
2. **Read** `plan/SESSION_MANIFEST.md` - core reads first, on-demand reads only on their trigger
3. **Last action** before ending the turn/session: update `HANDOFF.md` (the discipline is `skills/handoff/SKILL.md`) + `memories/MEMORY.md`, then `loop session-end`
4. Do not skip because the tool changed - memory lives in the workspace folder, not the chat

### What HANDOFF.md has to carry

The next agent starts cold. `HANDOFF.md` is the only thing that survives the gap, so it is
written for someone with no memory of this session and no way to ask you a question.

**Reference, never restate.** Anything already captured elsewhere - a spec, a decision, a
task's acceptance criteria, a commit, a diff - gets named by its path, not copied. A copy goes
stale the moment the original moves, and a handoff full of stale copies is worse than a short
one. Say what changed and where it lives.

Four things, in this order:

1. **Continue here** - the state the next agent inherits, in a few sentences. What is done,
   what is verified, and what must not be repeated.
2. **The immediate next action** - one thing, specific enough to start on. Not a menu.
3. **What is waiting on an input you do not control** - the task, and the exact input that
   unblocks it. This is what stops the next session re-attempting work that cannot succeed.
4. **Load these** - the command to run, and the skills that apply to this particular work.
   The next agent cannot infer that a red test means `skills/diagnose-loop/SKILL.md`, or that
   a seam decision means `skills/codebase-design/SKILL.md`. Name them.

**Redact.** `AGENTS.md` #6 applies here too: no credentials, no regulated data, no customer
identifiers - not in a path, a sample payload, or a quoted error.

### Idempotent

Safe to run `session-start` multiple times per day; each run refreshes recall and manifest.

### See also

- `docs/SESSION_LIFECYCLE.md`
- `skills/session-recall/SKILL.md`
- `skills/memory-review/SKILL.md`

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
