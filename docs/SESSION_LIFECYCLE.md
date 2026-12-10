# Always-on Session Lifecycle

Cross-tool persistent memory that works in **any agent tool**, not only Cursor.

Users invoke Loop through slash commands or natural language. The `loop` shell calls
shown below are internal runtime operations performed by the coding agent; they are
documented here for maintainers and harness integrations, not as user steps. See
`docs/INTERNAL_RUNTIME.md`.

## Principle

Memory lives in the **workspace folder** (the folder you run in), not in chat history. Every tool reads and writes the same files.

## Two commands (agents run these - not users)

| Phase | CLI | Slash |
|-------|-----|-------|
| Start | `loop session-start` | `/session-start` |
| End | `loop session-end` | `/session-end` |

## Session start

```bash
loop session-start --command /develop-product --tool cursor
```

Produces:

| File | Purpose |
|------|---------|
| `plan/SESSION_MANIFEST.md` | **Read first** - core reads + on-demand triggers, `## Recall`, `## Auto-selected`, `## Last session` |
| `.loop/session.json` | Session metadata (fingerprints, last summary/review) |

Auto-selected skills are named inline in the manifest's `## Auto-selected` block.
Session start no longer writes the four `plan/AUTO_*.md` files - the manifest
already listed every selected skill by name, so they cost four files and ~4.7KB of
duplicate context per session for the matched signal words alone. `loop auto-skills
--write` (and the agent/domain equivalents) still writes one on request, and a
stale one with no current signals is swept at the next start.

The session history is the closeout events in `.loop/events.jsonl`, plus rows
exported from a retired `state.db` to `.loop/sessions-legacy.jsonl` - no session
files beyond the manifest, and no database. Search it with `loop session -q <words>`.

## Session end

```bash
loop session-end --summary "Completed TASK-005; next: deploy staging"
```

Produces:

| File | Purpose |
|------|---------|
| `.loop/events.jsonl` | `session.ended` event (summary, memory-review line, actions) |
| `.loop/pending/**` | Writes awaiting a human decision - **not** this workspace's own memory |
| `plan/archive/**` | Ledger entries rotated out by the state budget (full text, nothing summarized) |

Closeout enforces the **state budget**: every canonical state file has a declared
byte ceiling in `scripts/state_budget.py`. Dated ledgers (`HANDOFF.md`,
`CURRENT_STATE.md`) rotate their oldest entries out; entry-shaped files
(`DECISIONS.md`, `EVIDENCE_LOG.md`, `TASKS.yml`, `DOUBTS.md`) are reported for
`loop archive`. Check any time with `loop budget`.

Closeout writes this workspace's `memories/MEMORY.md` itself. The queue holds
only agent-authored skill files a human must judge. A normal single-product
loop never fills it.

```bash
loop pending list             # what is actually waiting
loop pending dedupe           # collapse identical proposals from older versions
loop pending approve <id>     # decide one at a time
```

## Tool integration

| Tool | How |
|------|-----|
| **Cursor** | Same CLI; optional: Cursor hook on session start (see below) |
| **Claude Code** | Read `CLAUDE.md`; commands route to `skills/session-start/SKILL.md` + `session-end.md` |
| **Codex / OpenCode / Grok / Pi** | Read `CODEX.md`, `OPENCODE.md`, `GROK.md`, `PI.md` |
| **Any other coding agent** | Read `AGENTS.md`; run the same `loop session-start` / `session-end` CLI |

### Optional Cursor hook (local)

Add to `.cursor/hooks.json` in your product repo (not required - agents can run CLI manually):

```json
{
  "version": 1,
  "hooks": {
    "sessionStart": [{ "command": "loop session-start --tool cursor" }],
    "stop": [{ "command": "loop session-end --tool cursor" }]
  }
}
```

Adjust paths if `loop` is not on PATH (use full path to `~/.loop-engineer/bin/loop`).

## When to run

| Situation | Start | End |
|-----------|-------|-----|
| `/plan-loop`, `/develop-product`, `/loop-engine` | Yes | Yes |
| Switching Cursor → Claude Code mid-product | Yes (refreshes manifest) | End previous tool first |
| Quick question in product repo | Start if touching plan/code | End if you changed state files |

## Bootstrap read order

After `session-start`, read files in order from `plan/SESSION_MANIFEST.md`:

```text
SESSION_MANIFEST (core 7) → SOUL → USER → MEMORY → CONTEXT → main_plan → HANDOFF
```

On demand per the manifest's triggers: DOUBTS, TASKS/GATES or BUILD_CONTEXT,
feature spec/plan/tasks. `loop recall` prints past sessions; `loop memory review`
writes `plan/MEMORY_REVIEW.md` explicitly.

Verify: `loop bootstrap`

## What the manifest now reports

- **`## Build phase`** names the verification state: a green `loop test` run for the current
  source, or why not. A built task with no green run routes to `test`, not `converge`.
- **`## Chain`** appears when the words given to `/loop-engine` (or `/all-in-one`) route
  to a work chain: `CHAIN:` and `STAGE:` lines, the matched request and mode, a table of
  stages with each one's state, skills (at most 3) and phase file, what closes the
  current stage, the deploy-target, verification and ignored-words lines, and the reply
  to end with. States are derived from evidence on every render, never stored, and
  `loop skills chain` prints the same view. While a chain is active it replaces
  `## Build phase`, so one router speaks. Words that match no recipe get a menu in place
  of the `CHAIN:` line.
- **`## Library skills matched`** lists library-tier skills whose signals appear in the
  user's words or the active task (`manifests/skill_triggers.json`).
- **`## Second provider`** appears when `loop.config.yml` names a review or council provider.
- **`## Degraded`** appears when a runtime step fell back on an exception. Anything that step
  computed may be wrong; fix it or say why it still holds.

## Typed memory

Start a `memories/MEMORY.md` bullet or a `HANDOFF.md` heading with `[rule]` or
`[constraint]` when its exact wording must survive. Closeout rotation never moves or trims
a typed rule; episodes rotate as before. Summarising rules and episodes at the same rate
kept 53% of safety rules after one compaction and 10% after five, where type-aware retention
kept 96% ([arXiv:2608.22752](https://arxiv.org/abs/2608.22752)). `loop recall --since
YYYY-MM-DD` bounds recall to a date window.

## Keeping the boot cost flat

`loop budget` reports every state file against its ceiling and prints the session
boot cost. The core read order is budgeted at ~55KB (~14K tokens); the point of the
ceilings is that this number does not drift upward as the product grows.

## Related

- `docs/DATA_LAYOUT.md` - where memory files live
- `skills/session-start/SKILL.md`
- `skills/session-end/SKILL.md`
- `skills/memory-review/SKILL.md`
