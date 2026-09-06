---
name: memory-review
description: Curates bounded memory at loop closeout with size limits, dedupe, drift detection, and optional write-approval staging. Use when the user types /memory-review or at plan/develop/loop closeout.
---

# Memory Review

Inherits `docs/SKILL_CONTRACT.md`.

Repeated observations do not rewrite memory, rules, or skills automatically. Record them
through `scripts/learning_candidates.py`; promotion requires three distinct sessions,
confidence at or above the policy threshold, and an explicit approver, and still produces a
pending review artifact rather than mutating canonical instructions.

## Purpose

Keep `memories/MEMORY.md` and `memories/USER.md` within bounded char limits, deduplicated, and aligned with product-state files.

## Command

`/memory-review`

## Read First

1. `memories/SOUL.md`
2. `memories/USER.md`
3. `memories/MEMORY.md`
4. `DECISIONS.md`
5. `HANDOFF.md`
6. `DOUBTS.md`

## Limits

- `memories/MEMORY.md`: ~2,200 chars
- `memories/USER.md`: ~1,375 chars
- Entries separated by `§`

## Script

```bash
python scripts/memory_curator.py
loop memory review
```

## Closeout Rules

1. Product facts belong in `plan/main_plan.md` and step plans - not duplicated in memory diary entries.
2. User preferences belong in `memories/USER.md`.
3. Session progress diary belongs in `memories/MEMORY.md`.
4. Default is direct apply for this workspace's own memory; use `--stage` only when the user explicitly asks for approval-gated writes. Staged `replace` payloads go stale fast - approving one after the file moved on re-applies an old snapshot.
5. Log the review in `state.db` via the script.

## Output

- `plan/MEMORY_REVIEW.md`
- Usage vs limits
- Drift warnings
- Pending writes under `.loop/pending/` when staged


## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
