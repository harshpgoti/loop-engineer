---
name: upgrade-loop-engineer
description: "Upgrade Loop Engineering OS while preserving plans, memory, tasks, gates, evidence, decisions, and handoffs. Use to update the tool without losing product data."
---

# Upgrade Loop Engineer

Inherits `docs/SKILL_CONTRACT.md`.

Update reusable loop-engineering files without overwriting user product state.

## Output

- Detected setup
- Protected files status
- Files to update
- Backup location
- Validation result
- Next command

Return:

1. Setup detected: separate or embedded
2. Protected files confirmed
3. Dry-run or apply result
4. Validation result
5. Next command
## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md`
2. `memories/MEMORY.md`
3. `HANDOFF.md`
4. `plan/SESSION_MANIFEST.md`
5. `docs/UPGRADE.md`

- `docs/UPGRADE.md`
- `memories/MEMORY.md`
- `HANDOFF.md`
- `plan/SESSION_MANIFEST.md`
### Separate Folder Setup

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

### Embedded Setup

If Loop Engineering OS files were copied into a product repo:

1. Run `/session-start`.
2. Back up or commit product work.
3. Run dry-run first:

```bash
python path/to/new-loop-engineer/scripts/upgrade_loop_engineer.py --source path/to/new-loop-engineer --target path/to/product
```

1. If dry-run looks safe, apply:

```bash
python path/to/new-loop-engineer/scripts/upgrade_loop_engineer.py --source path/to/new-loop-engineer --target path/to/product --apply
```

The script backs up overwritten tool files and refuses to touch protected product-state files.

## Loop

1. READ the current LE app version
2. RUN `python scripts/upgrade_loop_engineer.py` (or `loop update`)
3. VERIFY the upgrade does not touch product-state files
4. EMIT the post-upgrade audit result

### Protected Product-State Files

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

### Safe Process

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
