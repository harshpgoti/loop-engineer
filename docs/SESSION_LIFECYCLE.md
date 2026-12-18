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

Prints the session page, and writes one file:

| | Purpose |
|------|---------|
| The page, printed | **Read first** - `CONTEXT.md` and the on-demand triggers, `## Progress`, `## Recall`, `## Auto-selected`, `## Last session`; in a build, the active task with its gate and blocking questions |
| `.loop/session.json` | Session metadata (fingerprints, last summary/review) |

The page is the session manifest. It names the skills and phase for this request; when a
chain is active, its stage names the skills. `## Progress` says where the work stands, from
the record itself: what the scope says for itself, the tasks somebody is on with how far each
is and what blocks it, and what waits for the user's approval. Nothing is written to be read
back, and running `loop session-start` again prints the same page. Read a source entry with
`loop entry <ID>` when the page directs you there.

A workspace from before the record (`docs/DATA_LAYOUT.md`) keeps its files: the manifest is
written to `plan/SESSION_MANIFEST.md`, and a build with tasks also gets
`plan/BUILD_CONTEXT.md`. An edited copy stays in place.

Automatic recall links up to three past sessions matching the request, or the
active plan when no request text is supplied. The latest summary appears once.

The session history is the closeout events in `.loop/events.jsonl`, plus rows
exported from a retired `state.db` to `.loop/sessions-legacy.jsonl` - no session
files beyond the manifest, and no database. Search it with `loop session -q <words>`.

## Upkeep

Every start, and the plugin's own start hook, runs `scripts/upkeep.py`: code, no model call,
and a second run changes nothing. In a workspace that keeps the record it

- moves what is finished from `TASKS.yml` to `TASKS_ARCHIVE.yml` (`docs/DATA_LAYOUT.md`): a
  done or dropped task as its short record, a passed gate, an answered question, a replaced
  decision, and a finding of the scope that is older than 60 days and that no open work
  names. A line written on a task stays with its task, a decision that still stands stays
  however old it is, and a finding open work names again comes back;
- removes the worktree of a finished task when it holds nothing unsaved and its commits are
  in the product's checkout or on another branch (`loop worktree`);
- prints one line: what moved, and what to look at - a record over its size, a worktree that
  was kept and why, an old file that nothing reads beside a record.

It does nothing in an unattended run, whose branch carries its own change, and nothing in a
workspace from before the record. So no agent and no skill compacts, trims or summarises a
state file. `loop budget` reports the sizes and `loop archive` runs the archiving by hand;
neither is part of a closeout.

## Cleanup and recovery

Each skill starts with the same cleanup, including on an upgrade or a repeat
invocation. A routine session needs just `session.json` and `events.jsonl` under
`.loop/`. Tool traces, verification, pending approvals and graph history appear
as needed. A full graph snapshot is available through `loop graph build`.

At first start Loop remembers existing unmanaged names without scanning their
contents. It checks the top level of `.loop/` and, for nested workspaces, a
parallel project-root `.loop/`. New unmanaged entries fail `loop check` and
`loop verify done`, even after restarting. Inspect ownership before moving
anything. Supported hooks also block common writes before they happen.
Use `loop scratch -- <command>` for temporary output. Tests and unattended
sessions already receive a disposable `LOOP_SCRATCH` directory.

- Loop removes unused starter files only when their contents match a known template.
  It keeps filled-in reports, profiles and project notes. It removes an unneeded
  build slice only when the generated body still matches its recorded digest.
- Older session summaries, router reports and generated caches have no reliable
  edit history. Loop checks the exact path and generator markers, saves the originals
  under `.loop/backups/retired/` and verifies the ZIP before retiring them.
  Explicit router reports such as `loop auto-skills --write` remain available
  for the current task.
- A saved scale takes precedence during automatic planning. Before replacing
  an annotated or older platform status report, Loop verifies a recovery ZIP.
- New root steps use a single document under `plan/steps/`. Eligible legacy
  packs are combined by section. Their originals go into a verified ZIP under
  `.loop/backups/packs/`. Active feature folders, mixed folders and conflicting
  targets remain in place.
- To recover an older version, open the ZIP in a separate directory and compare
  the workspace-relative paths. Backups are subject to the workspace retention
  budget. Identical historical memory backups keep the latest copy.

## Session end

```bash
loop session-end --summary "Completed TASK-005; next: deploy staging"
```

Produces:

| File | Purpose |
|------|---------|
| `.loop/events.jsonl` | `session.ended` event (summary, memory-review line, actions) |
| `.loop/pending/**` | Writes awaiting a human decision - **not** this workspace's own memory |
| `plan/archive/**` | Only in a workspace from before the record: entries moved out of a file over its ceiling (full text, nothing summarized) |

Record the work before it: `loop record handoff` for the state and the next action (the
`progress`, `next` and `blocker` of the task or of the scope), `loop record memory` for what a
later session must know, `loop doubts add` for each question left open. On a workspace from
before the record, closeout also moves settled entries out of the files over their ceiling, by
code.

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
| **Codex / OpenCode / Grok** | Read `CODEX.md`, `OPENCODE.md`, `GROK.md` |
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

After `session-start`, read the page it printed and `CONTEXT.md`, and nothing else yet:

```text
the printed page → CONTEXT → in a build, the active task on that page
```

On demand per the page's triggers: `plan/main_plan.md`, `memories/`, the feature spec, plan
and tasks, an entry by its id (`loop entry <ID>`) or by its words
(`loop entry --find "<words>"`), and everything open (`loop entry --open`). `loop recall`
prints past sessions; `loop memory review`
writes `plan/MEMORY_REVIEW.md` explicitly.

A workspace from before the record reads `plan/SESSION_MANIFEST.md`, then `HANDOFF.md` and
`CONTEXT.md`, and `plan/BUILD_CONTEXT.md` in a build.

Verify: `loop bootstrap`

## What the manifest now reports

The manifest is the page `loop session-start` prints. It is a file,
`plan/SESSION_MANIFEST.md`, only in a workspace from before the record.

- **`## Build phase`** names the verification state: a green `loop test` run for the current
  source, or why not. A built task with no green run routes to `test`, not `converge`.
- **`## Chain`** appears when the words given to `/loop-engine` (or `/all-in-one`) route
  to a work chain: `CHAIN:` and `STAGE:` lines, the matched request and mode, a table of
  stages with each one's state, skills (at most 3) and phase file, what closes the
  current stage, the deploy-target, verification and ignored-words lines, and the reply
  to end with. States are derived from evidence on every render, never stored, and
  `loop skills chain` prints the same view. While a chain is active it replaces
  `## Build phase`, so one router speaks. Its `- Library` line names, per open stage, the
  specialist skills no word brought in, each with a few words on what it is for: the
  orchestrator has the request and adds one to a stage's brief only when the work plainly
  needs it. Words that match no recipe get a menu in place of the `CHAIN:` line; it names
  every recipe, and a reply of `<recipe>: <the user's words>` starts that chain with the
  words kept. While a person is watching, the orchestrator may answer the menu itself when
  the words plainly say which recipe (never `deploy` or `automation`), saying so in one
  line; in doubt it asks, and an unattended run's menu never offers this.
- **`## Library skills matched`** lists library-tier skills whose signals appear in the
  user's words or the active task (`manifests/skill_triggers.json`). A signal is a word or
  phrase, or several joined by ` + ` that must share a sentence (`slow|sluggish + page|screen`);
  `unless` phrases blank a word used in another sense.
- **`## Second provider`** appears when `loop.config.yml` names a review or council provider.
- **`## Degraded`** appears when a runtime step fell back on an exception. Anything that step
  computed may be wrong; fix it or say why it still holds.

## Typed memory

Start a `memories/MEMORY.md` bullet (or, in a workspace from before the record, a
`HANDOFF.md` heading) with `[rule]` or `[constraint]` when its exact wording must survive. The
writers never move or trim a typed rule; episodes move out by age. Summarising rules and episodes at the same rate
kept 53% of safety rules after one compaction and 10% after five, where type-aware retention
kept 96% ([arXiv:2608.22752](https://arxiv.org/abs/2608.22752)). `loop recall --since
YYYY-MM-DD` bounds recall to a date window.

## Keeping the boot cost flat

A session start reads the printed page and `CONTEXT.md`. The page does not grow with the
product: `## Progress` names at most eight tasks, the ones somebody is on first, cuts each
statement to 240 characters and gives every other sub-product one line, and what is finished
has left the record. The whole of a task is one `loop entry <ID>` away.

In a build the page also carries the active task as it is written, with every line on it. A
task that holds a lot costs that much at every start, so keep a task to what its builder
needs. `loop budget` reports each state file against its ceiling (`scripts/state_budget.py`);
the record's is 48,000 bytes of open work, and the upkeep names a record that is over it.

## Related

- `docs/DATA_LAYOUT.md` - where memory files live
- `skills/session-start/SKILL.md`
- `skills/session-end/SKILL.md`
- `skills/memory-review/SKILL.md`
