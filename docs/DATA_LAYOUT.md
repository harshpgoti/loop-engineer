# Loop Engineer - Data Layout

Loop Engineer separates **updatable app code** from **durable product state** -
the tool runtime is never a write target for product memory.

Works the same on Windows, macOS, and Linux.

## One workspace: the folder you run in

```text
my-product/                   # <-- run the agent here; this folder IS the workspace
├── src/                      # your product code
├── CONTEXT.md                # standing rules and the product's own words: the one file read at every start
├── TASKS.yml                 # the record: what is open (tasks, gates, decisions, questions, findings)
├── TASKS_ARCHIVE.yml         # what is finished, a few lines each
├── plan/
│   ├── main_plan.md          # what every planning session needs
│   ├── main_plan/            # strategy sections (market, customers, pricing), read on demand
│   └── products/<slug>/      # a sub-product: its plan documents, its own TASKS.yml and TASKS_ARCHIVE.yml
├── memories/                 # MEMORY.md and any custom USER.md or SOUL.md
├── skills/                   # when the product has its own skills
├── .loop/                    # Loop's own small files (below)
├── .worktrees/<TASK-ID>/     # a git worktree per task that has one (`loop worktree`)
└── ...
```

When the workspace is a `.loop-engineer/` folder inside the product, `.worktrees/` is beside it,
in the product's folder, and not inside the workspace.

No detection, no registry, no global fallback: `loop session-start` uses the
current working directory, or an explicit `--workspace <path>`. Sub-products
are **scopes** inside this workspace (`plan/products/<slug>/`) - including one
whose code lives in another repo. There is no second workspace and nothing to
sync. See [`docs/SCOPES.md`](docs/SCOPES.md).

```text
my-product/
├── plan/products/auth/      one sub-product: prd, steps, features, TASKS.yml, TASKS_ARCHIVE.yml
├── services/auth/           its code (or another repo entirely - scope.json says where)
└── apps/portal/
```

## The record: `TASKS.yml` and `TASKS_ARCHIVE.yml`

Each scope has one record. A task holds what belongs to it: its acceptance, how far it is, what
blocks it, and the decisions, questions and findings made on the way, one line each. What
belongs to no single task is in the scope's own lists, in the same file. Nothing has a file of
its own.

```yaml
# loop:tasks v1 - the one record of this scope
progress: discount API merged
next: wire the invoice total
gates:
  G-BUILD-01:
    name: Build
    status: blocked
decisions:
  - D-012 | 2026-12-09 | active | Pricing: per seat, billed monthly
doubts:
  - DQ-031 | 2026-12-10 | open | Which clinics pilot first?; blocking=yes; default=the two in Pune
evidence:
  - E-044 | 2026-12-11 | active | Load test: p95 180 ms at 50 rps; type=benchmark; confidence=high
tasks:
  - id: TASK-120
    title: Discount applies to the invoice total
    status: in_progress
    gate: G-BUILD-01
    worktree: .worktrees/TASK-120
    progress: API done, UI pending
    acceptance:
      - the total shows the discount
    decisions:
      - D-014 | 2026-12-12 | active | Rounding: half up, to 2 decimals
```

| | Holds | Written by |
|---|---|---|
| `TASKS.yml` | What is open: tasks and gates in full, and one line per decision, question and finding | `loop write`, `loop record`, `loop doubts`, `loop verify done`, `loop worktree` |
| `TASKS_ARCHIVE.yml` | What is finished: a done or dropped task as its short record (what it was, what was decided and found, what proved it), a passed gate, an answered question, a replaced decision, and findings older than 60 days that no open work names | The upkeep at session start, by code alone |

How an agent reads and writes them is `docs/SKILL_CONTRACT.md` -> Ledgers. `loop entry <ID>`
prints one entry, open or finished; `loop entry --open` lists what is open, one line each;
`loop entry --find "<words>"` lists the entries that hold those words. The names
`DECISIONS.md`, `EVIDENCE_LOG.md`, `DOUBTS.md`, `GATES.yml` and `HANDOFF.md` in a skill or a
command mean the lists of the record, and `plan/SESSION_MANIFEST.md` and
`plan/BUILD_CONTEXT.md` mean the page a session start prints and the active task on it: no
such file exists.

A line is at most 600 characters: it says what was decided, asked or found, not the argument
behind it. A finding that left by its age and that open work names again comes back by itself.

Reports are printed, not kept: `loop status`, `loop doctor`, `loop sync` and
`loop release-check` write a file only where `--output <file>` names one. Two files are still
written, because other commands read them: `plan/PROD-GAP.md` (`loop prod-gap`), and
`STATUS.md` in the worktree of an unattended run, which its runner collects.

`plan/main_plan.md` keeps the sections every planning session needs. Strategy sections live in
`plan/main_plan/<nn-slug>.md`, with one line each in the plan. `CONTEXT.md` holds standing
constraints only and never repeats the plan.

### What `.loop/` holds

Loop's own state, which no agent reads at start: `session.json` (the current session,
overwritten each time), `events.jsonl` (what the session history and the factory report are
built from) and `graph-history.json`. Other files appear when their feature is used:
`verification.jsonl` (the proof behind "done"), `stop_gate.json`, `active-scope.json`,
`trace.jsonl`, and `pending/` once a step waits for approval. There are no generated views in
it. `backups/` holds the copy a command makes before it overwrites a memory file or an approved
file; a session start prunes it to the newest few. `runs/` holds the worktree and the report of
each unattended run (`loop runs`), and a worker's worktree is under `workers/` beside it. A
task's own worktree is in neither: `loop worktree` makes it at the product's folder, in
`.worktrees/<TASK-ID>`. Packages, wheels, models and other throwaway output go to
`LOOP_SCRATCH` (`loop scratch -- <command>`).

### A workspace from before the record

A workspace that still has `DECISIONS.md`, `EVIDENCE_LOG.md`, `DOUBTS.md`, `GATES.yml`,
`HANDOFF.md` and a plain `TASKS.yml` keeps them, and every command works on it as before,
until its owner converts it. `loop update` never does.

```bash
loop migrate workspace                   # what would change; nothing is written
loop migrate workspace --apply           # after the owner has read that
loop migrate workspace --restore <zip>   # put the files of a conversion back
```

- The dry run is the real conversion, run on a copy: it says how large each scope's record
  would be, what a line does not keep (a `Detail` or `Sourcing` pointer, text between
  entries), and what to look at.
- `--apply` first writes the originals to one zip outside the workspace, in
  `~/.loop-engineer/backups/` (`--backup-dir` names another place), and reads it back. Then
  each scope's files become its record. Every entry has to be found again under its id, every
  task with the status it had, every open question has to block exactly as before, and every
  finding has to be reviewed by the type, the confidence and the dates it was: when one
  differs, the files go back as they were and the zip is removed. An old file that somebody
  wrote while the run was under way stops it the same way.
- `HANDOFF.md`: its last entry becomes the scope's `progress`, `next` and `blocker`. The whole
  file is kept in `plan/archive/HANDOFF_LOG.md`, where `loop archive --search` finds it.
- A decision that stood below the block of an absorbed sub-product in the platform's
  `DECISIONS.md` says `scope=<that sub-product>` on its line, and sub-products still do not
  inherit it. A finding gets the date of its entry on its line, also where its review never
  read one.
- `--restore` stops when a file was written again after the conversion, and names it;
  `--discard-changes` restores anyway. A run that was cut short leaves its zip and
  `.loop/migration-started.json`: the next run stops and names the zip to restore from.
- An unattended run converts, restores and moves nothing. `scripts/migrate_workspace.py` run
  with no flag applies only the steps an update may run, never the conversion.
- Plan documents are only proposed for a move into a sub-product's folder. Write the moves you
  agree with into a file, one `plan/NAME.md -> plan/products/<slug>/NAME.md` per line, and run
  `loop migrate workspace --plan-moves <file> --apply`.
- `plan/archive/`, `CURRENT_STATE.md` files and `.loop/` are left as they are.
  `--loop-scan` lists what `.loop/` holds, by kind and size; nothing there is removed.

## Tool runtime: `~/.loop-engineer/`

```text
~/.loop-engineer/
├── app/                     # updatable tool runtime (git clone)
└── bin/loop                 # internal bridge used by coding-agent skills
```

Product state never lives in the app dir. Use `/upgrade-loop-engineer` to
update deliberately and `/doctor` to check the runtime and active workspace.
The coding agent invokes the internal runtime operations.

> Where a scope stands is the `progress`, `next` and `blocker` of its record and of its tasks
> (`loop record handoff`). A new workspace gets no `CURRENT_STATE.md` and no `HANDOFF.md`; an
> older one keeps the files it has until it is converted.

## Environment variables

| Variable | Purpose |
|----------|---------|
| `LOOP_ENGINEER_HOME` | Override home (default `~/.loop-engineer`) - `app/`, `bin/`, and `data/` all live under this |
| `LOOP_HOME` | Alias for `LOOP_ENGINEER_HOME` |

## Updates

Use `/upgrade-loop-engineer` to update deliberately and `/doctor` to check the runtime
and active workspace. The coding agent invokes the internal runtime operations.

Data (global `data/` or local `.loop-engineer/`) is never touched by a runtime update.

## Migrating from the old flat layout

If you have an existing install predating the `app/data` and `.loop-engineer/`
split (files sitting loose directly in `~/.loop-engineer/` or your product
folder root), run `/migrate-import` and ask it to migrate the legacy layout. It previews
the move before applying it.

Dry-run by default. Only moves an explicit allowlist of Loop-Engineer-owned
paths - never touches your actual product code. For local mode, `docs/` and
`skills/` are flagged rather than auto-moved (a real product may have its own),
except the three known Loop-Engineer-generated files under `docs/`.

## Session bootstrap read order

`loop session-start` prints its page, and that page is the whole start:

1. `CONTEXT.md`
2. the page itself: where the work stands (the tasks somebody is on, what blocks them, what
   waits for approval), what needs a decision, and for a build the active task with its gate

Nothing is written to be read back: there is no `plan/SESSION_MANIFEST.md` and no
`plan/BUILD_CONTEXT.md`. A workspace from before the record still gets both files, and reads
`HANDOFF.md` first.

Everything else is read when its trigger on the page fires: `plan/main_plan.md` and
`plan/main_plan/`, `memories/`, the active feature, `plan/products/<slug>/` for the active
sub-product, and any entry by id (`loop entry <ID>`).

All paths are relative to the workspace: the folder you run in, or `--workspace <path>`.

Feature specs: `docs/FEATURE_WORKFLOW.md`. Lifecycle: `docs/SESSION_LIFECYCLE.md`.
