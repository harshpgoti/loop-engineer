---
name: migrate-import
description: Imports memory and skills from an external agent workspace into the active Loop Engineer product workspace. Use when the user types /migrate-import.
---

# Migrate Import

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Copy durable memory and skills from another tool's workspace folder into Loop Engineer paths.

## Command

`/migrate-import`

## Script

```bash
python scripts/migrate_import.py --source /path/to/source --dry-run
python scripts/migrate_import.py --source /path/to/source
loop migrate import --source /path/to/source --scan          # + classify arbitrary files
```

## Scan mode (`--scan`) - different tool, different file structure

When the source tool's files don't use Loop Engineer's names, add `--scan`: every
file in the folder is classified deterministically (filename + content signals -
rules first, no LLM call) and routed:

| Detected as | Goes to |
|-------------|---------|
| user profile / preferences | appended to `memories/USER.md` |
| behavior rules / persona / prompts | appended to `memories/SOUL.md` |
| project memory / notes / logs | appended to `memories/MEMORY.md` |
| how-tos / runbooks / procedures | `skills/imported/<slug>.md` (frontmatter added) |
| plans / roadmaps / PRDs / specs | `plan/imported/` - absorb via `/plan-loop` next session |
| secrets / API keys | **never copied** - warned; re-enter any keys manually |
| binary / unclassifiable | skipped / staged in `.loop/import-review/` for manual review |

Appends carry an `Imported from <path>` marker, so re-running is idempotent.
Dry-run first: `loop migrate import --source <path> --scan --dry-run`.

## Rules

- Require explicit `--source` path.
- Dry-run first unless user approves apply.
- Do not copy secrets automatically.
- Never overwrite core product plan files without user approval.

## One-shot alternative

To import during first-time setup instead of as a separate step, pass `--source` to
`/setup-loop-engine` directly (`loop setup --use-cwd --source /path/to/other-tool`) -
same underlying `scripts/migrate_import.run_import()`, same `--overwrite` semantics.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Import memory, user profile, skills, and workspace instructions from another agent workspace into the active Loop Engineer product workspace.

## How To Interpret

If the user says `/migrate-import`, `migrate import`, or asks to import memory from another tool, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/migrate-import/SKILL.md`
3. `docs/DATA_LAYOUT.md`

## Imports

From `--source` directory when present:

- `MEMORY.md` → `memories/MEMORY.md`
- `USER.md` → `memories/USER.md`
- `SOUL.md` → `memories/SOUL.md`
- skills → `skills/imported/`
- `AGENTS.md` → `AGENTS.imported.md` (full preset only)

<!-- merged from the /migrate-import command -->

### Rules (invocation)

- Dry-run first unless the user explicitly approves apply.
- Do not copy secrets/API keys automatically.
- Never overwrite existing product plan files (`plan/main_plan.md`, `plan/`, `TASKS.yml`, ...).
- Initialize memory layout (`memories/`, `state.db`, `skills/`) before import.

<!-- merged from the /migrate-import command -->

### Script (invocation)

```bash
python scripts/migrate_import.py --source /path/to/source --dry-run
python scripts/migrate_import.py --source /path/to/source --workspace ../product
loop migrate import --source /path/to/source --scan   # classify arbitrary files by content
```

With `--scan`, files that don't match Loop Engineer's names are classified by
content (user profile -> `memories/USER.md`, rules -> `memories/SOUL.md`, notes ->
`memories/MEMORY.md`, how-tos -> `skills/imported/`, plans -> `plan/imported/`;
secrets are never copied). See `skills/migrate-import/SKILL.md`.

## Output

1. Source path
2. Files copied/skipped
3. Next: review `memories/` and `skills/imported/`

## Loop

1. READ the external workspace's state
2. MAP external skills/commands/agents to LE equivalents
3. WRITE the staged migration plan
4. APPLY on user approval
