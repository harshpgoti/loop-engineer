---
name: session-start
description: "Always-on memory bootstrap: run before loop work in any tool to write the session manifest and recall."
metadata:
  origin: "Loop Engineer; adapted from pstack session-pickup (MIT, Lauren Tan) and gbrain brain-link-discipline (MIT, Garry Tan)"
---

# session-start

Inherits `docs/SKILL_CONTRACT.md`.
Always-on memory bootstrap - run **before** any loop work in any tool. Persistent memory
that works in **Cursor, Claude Code, Codex, OpenCode, Grok, or any LLM with filesystem
access** - not tied to one IDE. `skills/session-end/SKILL.md` is the closing bookend.

Lifecycle transitions are also appended idempotently to `.loop/events.jsonl` through
`scripts/event_store.py`; payload keys associated with credentials are redacted before write.

## Required Reads

1. `AGENTS.md`
2. The session manifest the script prints (`plan/SESSION_MANIFEST.md` in an older workspace),
   with its `## Progress`, `## Recall` and `## Last session`
3. What its core list names, and nothing else: `CONTEXT.md`, and `HANDOFF.md` in an older
   workspace. A build's active task is on the page (`plan/BUILD_CONTEXT.md` in an older workspace)

### Wired into

`/plan-loop`, `/develop-product`, `/loop-engine`, and ad-hoc product work - always run this first.

## Continuation

**Bootstrap, then run the command that triggered it.** `session-start` is a bookend,
never the whole turn: after the manifest is written, execute the active command and
carry it to its terminus. See `docs/CONTINUATION.md`.

## Loop

1. LOAD the recalled sessions and the most recent `HANDOFF.md`
2. RECALL any open doubts (`loop doubts ask`)
3. RECONCILE the in-flight task with its entry (`loop entry <ID>`)
4. RESUME the next concrete action from `HANDOFF.md`

### Picking up

The trail is authoritative: `HANDOFF.md`, and in a run worktree `.loop/RESUME.md` and
`.loop/decisions.tsv`. Do not redo finished work; resume at the first unfinished step.
Verify each inherited claim with git (`git log`, `git status`) and `loop verify status`
before building on it: a prior report is not proof. A path in the trail that no longer
resolves is reported, never guessed. Never read other workspaces or their transcripts.

After a long break, start a new session and pick up from the page it prints instead of resuming a
large conversation: every request in a resumed one re-reads all of it. Session end wrote
what the next session needs; if it did not run, run it first.

When the manifest carries the line `Mode: unattended run <id> (job <job>)`, read
`skills/loop-engine/unattended.md` and never ask: record a doubt and park the item instead.

### Agent (mandatory)

```bash
loop session-start --command "<active-command>" --tool "<tool-name>"
```

The workspace is the folder you run in - no detection, no registry. Then read
**the manifest it prints** (`plan/SESSION_MANIFEST.md` in an older workspace): core reads first, on-demand reads only on their
trigger: memory, the plan and any ledger entry wait for theirs. In a scoped workspace, the `## Scope` block names which sub-product
this session is about; it is read during the active command, not a manual
follow-up.

### Agent rules (all tools)

1. **First action** when the user runs `/plan-loop`, `/develop-product`, `/loop-engine`, or any product work: `loop session-start` (workspace = the folder you run in)
2. **Read** the manifest it prints - core reads first, on-demand reads only on their trigger
3. **Last action** before ending the turn/session: `skills/session-end/SKILL.md`
4. Do not skip because the tool changed - memory lives in the workspace folder, not the chat

### Tool names

Use `--tool` hint when known: `cursor`, `claude`, `codex`, `opencode`, `grok`, `api`, `other`.

### What session-start does

1. Ensures memory layout (`memories/`, `.loop/`, etc.) in the folder you run in - that folder is the workspace, no detection; a leftover `state.db` is exported to `.loop/sessions-legacy.jsonl` and moved to `.loop/backups/state-db/` once
2. Recalls past sessions from the session history -> inline `## Recall` in the manifest (top 5, one line each); the recall itself records nothing
3. Routes from live task inputs and lists matching skills in the manifest or the active chain.
4. Runs each workspace scan once (doubts, freshness, evidence, graph, reconcile, release) and shares the result between maintenance and the manifest
5. Runs the upkeep, by code: finished entries move to `TASKS_ARCHIVE.yml`, a finished task's worktree goes when nothing in it is uncommitted or unmerged, one line is printed. Never shrink a state file yourself. It also clears untouched optional templates and archives recognized legacy reports in verified ZIPs (`docs/SESSION_LIFECYCLE.md`)
6. Prints the session manifest (an older workspace: refreshes **`plan/SESSION_MANIFEST.md`** when its content changes). Read the existing files it lists. Leave unused templates absent.
7. Records nothing in the session history: only closeouts do

Keep planning in `plan/`. The runtime manages `.loop/`. Do not copy plans, skill lists or session summaries into extra files there.

**Idempotent:** safe to run multiple times per day; each run refreshes recall and manifest.

### Parent-context assimilation

Sub-products are scopes in this workspace (`plan/products/<slug>/`), not
separate workspaces - there is nothing to sync across. A scope's plan, spec,
and tasks live here; cross-scope contracts are checked deterministically
(`loop scope check`), and that check remains an explicit diagnostic command
for a requested mid-session recheck only.

## Output

1. The session manifest printed (`plan/SESSION_MANIFEST.md` populated in an older workspace)
2. The next action printed to the user
3. The active feature pointer verified

## See also

- `docs/SESSION_LIFECYCLE.md`
- `skills/session-end/SKILL.md`
- `skills/session-recall/SKILL.md`

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
