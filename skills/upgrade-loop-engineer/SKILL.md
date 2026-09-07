---
name: upgrade-loop-engineer
description: Safely upgrades Loop Engineering OS while preserving product plans, memory, tasks, gates, evidence, decisions, handoffs, compact summaries, and product docs. Use when the user types /upgrade-loop-engineer or asks how to update the tool without losing data.
---

# Upgrade Loop Engineer

Inherits `docs/SKILL_CONTRACT.md`.

## Purpose

Update reusable loop-engineering files without overwriting user product state.

## Read First

- `skills/upgrade-loop-engineer/SKILL.md`
- `docs/UPGRADE.md`
- `memories/MEMORY.md`
- `HANDOFF.md`
- `plan/SESSION_MANIFEST.md`

## Protected Product-State Files

Never overwrite:

- `plan/main_plan.md`
- `plan/`
- `memories/MEMORY.md`
- `DOUBTS.md`
- `TASKS.yml`
- `GATES.yml`
- `HANDOFF.md`
- `CURRENT_STATE.md`
- `DECISIONS.md`
- `EVIDENCE_LOG.md`
- `plan/SESSION_MANIFEST.md`
- `.ai/`
- `docs/`

## Safe Process

1. Run or recommend `/session-start` first.
2. Identify setup:
   - separate `loop-engineer/` and `product/`
   - embedded copy inside product repo
3. For separate setup, update only `loop-engineer/`.
4. For embedded setup, run `scripts/upgrade_loop_engineer.py` dry-run first.
5. Apply only after dry-run confirms protected files are untouched.
6. Run `scripts/migrate_workspace.py` on the product workspace.
7. Run validators, then `/doctor` and `/status`.
8. Update `memories/MEMORY.md`, `HANDOFF.md`, and `.ai/SESSION_LOG.md`.

## Output

- Detected setup
- Protected files status
- Files to update
- Backup location
- Validation result
- Next command

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Upgrade Loop Engineering OS without losing product data.

## How To Interpret

If the user says `/upgrade-loop-engineer`, `upgrade loop engineer`, `update loop engine`, or asks how to pull new tool changes safely, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/upgrade-loop-engineer/SKILL.md`
3. `memories/MEMORY.md`
4. `HANDOFF.md`
5. `plan/SESSION_MANIFEST.md`
6. `docs/UPGRADE.md`

<!-- merged from the /upgrade-loop-engineer command -->

### Protected Product-State Files (invocation)

Never overwrite these during a tool upgrade:

```text
plan/main_plan.md
plan/
MEMORY.md
DOUBTS.md
TASKS.yml
GATES.yml
HANDOFF.md
CURRENT_STATE.md
DECISIONS.md
EVIDENCE_LOG.md
plan/SESSION_MANIFEST.md
.ai/
docs/
```

## Separate Folder Setup

For:

```text
Main/
├── loop-engineer/
└── product/
```

Upgrade only the tool:

```bash
loop update
```

Do not copy product data into `loop-engineer/`.

## Embedded Setup

If Loop Engineering OS files were copied into a product repo:

1. Run `/session-start`.
2. Back up or commit product work.
3. Run dry-run first:

```bash
python path/to/new-loop-engineer/scripts/upgrade_loop_engineer.py --source path/to/new-loop-engineer --target path/to/product
```

4. If dry-run looks safe, apply:

```bash
python path/to/new-loop-engineer/scripts/upgrade_loop_engineer.py --source path/to/new-loop-engineer --target path/to/product --apply
```

The script backs up overwritten tool files and refuses to touch protected product-state files.

<!-- merged from the /upgrade-loop-engineer command -->

### Output (invocation)

Return:

1. Setup detected: separate or embedded
2. Protected files confirmed
3. Dry-run or apply result
4. Validation result
5. Next command

## Loop

1. READ the current LE app version
2. RUN `python scripts/upgrade_loop_engineer.py` (or `loop update`)
3. VERIFY the upgrade does not touch product-state files
4. EMIT the post-upgrade audit result
