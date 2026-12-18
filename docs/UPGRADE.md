# Upgrade Guide

Use `/upgrade-loop-engineer` to update the reusable tool without losing product data.

## Best Setup: Separate Tool And Product Folders

```text
Main/
├── loop-engineer/
└── product/
```

Update the tool only through Loop's recoverable updater:

```bash
loop update
```

If the installed runtime contains local edits, Loop saves tracked and untracked
files in a named Git stash before updating. Divergent local commits are preserved
on a `loop-engineer/local-backup-*` branch. Product data is never stored in this
checkout and is not part of either backup.

Product data remains in `product/.loop-engineer/` (a hidden nested folder - see `docs/DATA_LAYOUT.md`).

In this setup, product state is never stored in `loop-engineer/`. Files like `plan/main_plan.md`, `memories/MEMORY.md`, `TASKS.yml`, and `HANDOFF.md` live in `product/.loop-engineer/`. Updating `loop-engineer/` cannot overwrite them.

Useful commands from `loop-engineer/`:

```bash
python scripts/workspace_registry.py current
python scripts/validate_outputs.py --workspace <your-product-workspace>
python scripts/detect_workspace.py
python scripts/migrate_workspace.py --workspace ../product   # shows what would change; --apply does it
python scripts/doctor.py --workspace ../product
```

## Embedded Setup: Tool Files Copied Into Product

If you copied Loop Engineering OS files into a product repo, use the upgrade script.

First refresh the manifest, and back the product up with git:

```text
/session-start
```

Then run dry-run:

```bash
python path/to/new-loop-engineer/scripts/upgrade_loop_engineer.py --source path/to/new-loop-engineer --target path/to/product
```

If the output looks safe:

```bash
python path/to/new-loop-engineer/scripts/upgrade_loop_engineer.py --source path/to/new-loop-engineer --target path/to/product --apply
```

## Protected Product-State Files

The upgrade script never copies over:

```text
plan/main_plan.md
plan/
memories/ (MEMORY.md, USER.md, SOUL.md)
DOUBTS.md
TASKS.yml
TASKS_ARCHIVE.yml
GATES.yml
HANDOFF.md
CURRENT_STATE.md
DECISIONS.md
EVIDENCE_LOG.md
plan/SESSION_MANIFEST.md
DEPLOYMENT_PLAN.md
memories/
skills/
state.db
.ai/
docs/
```

## What Gets Updated

Reusable tool files:

```text
commands/
skills/
scripts/
templates/
tools/
evals/
adapters and root tool docs
```

## After Upgrade

Run:

```bash
python scripts/validate_outputs.py --workspace <your-product-workspace>
```

Then continue:

```text
/loop-engine
```

## Migration notes

### One record per scope

A new workspace keeps one record per scope: `TASKS.yml` for what is open and
`TASKS_ARCHIVE.yml` for what is finished. Decisions, questions, findings and gates are short
notes in it, on the task they belong to. There is no `DECISIONS.md`, `EVIDENCE_LOG.md`,
`DOUBTS.md`, `GATES.yml`, `HANDOFF.md`, `plan/SESSION_MANIFEST.md` or `plan/BUILD_CONTEXT.md`:
a session start prints its page.

`loop update` leaves an existing workspace as it is, and every command still works on its
separate files. Its owner converts it:

```bash
loop migrate workspace                   # the dry run: sizes, what a line does not keep, what to look at
loop migrate workspace --apply           # the originals go into one zip outside the workspace first
loop migrate workspace --restore <zip>   # back to the files as they were
```

The conversion checks itself: every entry has to be found again under its id, and every open
question has to block as it did, or the files go back as they were (`docs/DATA_LAYOUT.md`).
Worktrees are made at the product's own folder, `.worktrees/<TASK-ID>`, with `loop worktree`,
and no longer inside `.loop/`.

### Planning skills merged into the plan-loop orchestrator

The six planning-phase skills - `ultraplan`, `product-grill`, `product-council`,
`spec-clarify`, `spec-checklist`, `task-compiler` - are no longer standalone
top-level skills. They now live as phase files under
`skills/plan-loop/phases/*.md`, loaded on demand by the `skills/plan-loop/SKILL.md`
orchestrator (progressive disclosure). Read the `PHASE:` line and any `## Plan bootstrap`
section in the session manifest. Only the explicit compatibility command
`loop plan-loop "<idea>"` writes `plan/PLAN_BOOTSTRAP.md`.

- The `/spec-clarify` and `/spec-checklist` commands are unchanged; `/ultraplan-loop`
  was renamed to **`/ultraplan-loop`**. `product-grill`, `product-council`, and
  `task-compiler` had no slash command and are reached via `/plan-loop`.
- The `loop plan-loop ultraplan next|status` CLI subcommand is unchanged.
- If a product workspace kept a **local skill override** (`skills/ultraplan/`,
  `skills/task-compiler/`, etc.) it will no longer be resolved by name. Move that
  content into the matching `skills/plan-loop/phases/<name>.md` override, or delete it.
