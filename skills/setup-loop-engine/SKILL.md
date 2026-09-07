---
name: setup-loop-engine
description: First-time setup with global (~/.loop-engineer/data/) or local (<product-folder>/.loop-engineer/) memory. Local data dirs are auto-detected on return. Use when the user types /setup-loop-engine.
---

# Setup Loop Engine

Inherits `docs/SKILL_CONTRACT.md`.

## Memory modes

| Mode | Path | Command |
|------|------|---------|
| Global (default) | `~/.loop-engineer/data/` | `loop setup` |
| Local | `<product-folder>/.loop-engineer/` | `loop setup --use-cwd` |

## Auto-detection

After local setup, `/plan-loop` and `/loop-engine` auto-use the product folder when loop data exists there.

## Commands

```bash
loop setup
loop setup --use-cwd --name qeautoai
loop setup --memory-mode local --workspace H:/POC/QEAutoAI --name qeautoai
loop setup --interactive
```

## Importing memory/data from another tool during setup

Pass `--source <path>` to import an external tool's `memories/MEMORY.md`, `memories/USER.md`, `memories/SOUL.md`,
and `skills/` in the same step - no separate `/migrate-import` call needed:

```bash
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export --dry-run
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export --scan
```

`--scan` handles tools with a **different file structure**: dump everything in one
folder and each file is classified by content and routed to the right home
(profile -> `memories/USER.md`, rules -> `memories/SOUL.md`, notes ->
`memories/MEMORY.md`, how-tos -> `skills/imported/`, plans -> `plan/imported/`;
secrets never copied). See `skills/migrate-import/SKILL.md` for the full table.

- Fresh workspace: the imported files supersede Loop Engineer's own starter
  placeholders automatically (there is nothing real to protect yet).
- Existing workspace: real content is protected - pass `--overwrite` to replace it.
- To import later instead, use `skills/migrate-import/SKILL.md` (`/migrate-import`)
  standalone - same underlying `run_import()`, same `--overwrite` semantics.

See `docs/DATA_LAYOUT.md`.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

First-time setup for Loop Engineering OS.

## Purpose

Register where product memory lives and seed missing starter files.

<!-- merged from the /setup-loop-engine command -->

### Memory modes (invocation)

| Mode | Location | Setup |
|------|----------|--------|
| **Global** (default) | `~/.loop-engineer/data/` | `loop setup` - no extra flags |
| **Local** | `<product-folder>/.loop-engineer/` | `loop setup --use-cwd` or `loop setup --memory-mode local --workspace H:/POC/QEAutoAI` |

**Auto-detection:** After local setup, when you return to that folder and run `/plan-loop` or `/loop-engine`, loop data is detected automatically. No need to pass flags again.

## Ask the user

> Where should product memory live?
>
> 1. **Local** - in your product folder (multiple products, separate memory each)
> 2. **Global** - in `~/.loop-engineer/data/` (default)

## Scripts

Global (default):

```bash
loop setup
python scripts/setup_loop_engine.py
```

Local in current folder:

```bash
cd H:/POC/QEAutoAI
loop setup --use-cwd --name qeautoai
```

Local with explicit path:

```bash
loop setup --memory-mode local --workspace H:/POC/QEAutoAI --name qeautoai
```

Interactive:

```bash
loop setup --interactive
```

Import memory/data from another tool in the same step:

```bash
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export --dry-run
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export --overwrite
loop setup --use-cwd --name qeautoai --source /path/to/other-tool/export --scan
```

`--scan` additionally classifies files that don't match Loop Engineer's names by
content and routes them (profile/rules/notes -> `memories/`, how-tos ->
`skills/imported/`, plans -> `plan/imported/`; secrets never copied).

Imports `MEMORY.md`, `USER.md`, `SOUL.md`, and `skills/` from `--source`. On a fresh
workspace the import supersedes Loop Engineer's own starter placeholders automatically;
on an existing workspace, real content is protected unless `--overwrite` is passed.

## Continuation

Terminus: **workspace registered, starter files seeded, agents wired.** Finish all
of that in one run. Starting product planning is a scope the user opts into, so
recommending `/plan-loop` here is correct - see `docs/CONTINUATION.md`.

## Output

1. Workspace path and memory mode
2. Files created / skipped
3. Next command: `/plan-loop`

See `docs/DATA_LAYOUT.md`.

## Required Reads

1. `AGENTS.md`

3. `skills/setup-loop-engine/SKILL.md`
4. the current working directory

## Loop

1. DETECT whether the cwd has a `.loop-engineer/` (local) or should use the global default
2. RUN `python scripts/setup_loop_engine.py` (or `loop setup`)
3. SEED missing starter files (per the script)
4. EMIT the next-action at the end of the script's output
