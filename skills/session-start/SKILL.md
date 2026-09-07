---
name: session-start
description: "Always-on memory bootstrap - run **before** any loop work in any tool. Invoke when the user types /session-start or asks for this workflow."
---

# session-start

Inherits `docs/SKILL_CONTRACT.md`.
Always-on memory bootstrap - run **before** any loop work in any tool.

## Agent (mandatory)

```bash
loop session-start --command "<active-command>" --tool "<tool-name>"
```

The workspace is the folder you run in - no detection, no registry. Then read
**`plan/SESSION_MANIFEST.md`**: core reads first, on-demand reads only on their
trigger. In a scoped workspace, the `## Scope` block names which sub-product
this session is about; it is read during the active command, not a manual
follow-up.

## Tool names

Use `--tool` hint when known: `cursor`, `claude`, `codex`, `opencode`, `grok`, `api`, `other`.

## Required Reads

1. `AGENTS.md`

3. `skills/session-lifecycle/SKILL.md`
4. `plan/SESSION_MANIFEST.md` (after the script runs)
5. the previous `state.db` rows and `HANDOFF.md` from the last session

## Wired into

`/plan-loop`, `/develop-product`, `/loop-engine`, and ad-hoc product work - always run this first.

## Continuation

**Bootstrap, then run the command that triggered it.** `session-start` is a bookend,
never the whole turn: after the manifest is written, execute the active command and
carry it to its terminus. See `docs/CONTINUATION.md`.

## How To Interpret

If the user says `/session-start`, the user resumes the chain, or a coding agent begins a new session, execute this file directly.

## Loop

1. LOAD `state.db` and the most recent `HANDOFF.md`
2. RECALL any open doubts (`loop doubts ask`)
3. RECONCILE the in-flight task with `TASKS.yml`
4. RESUME the next concrete action from `HANDOFF.md`

## Output

1. `plan/SESSION_MANIFEST.md` populated
2. The next action printed to the user
3. The active feature pointer verified
