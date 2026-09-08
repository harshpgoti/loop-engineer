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

Keep `memories/MEMORY.md` and `memories/USER.md` within bounded char limits, deduplicated, and aligned with product-state files.

## Output

- `plan/MEMORY_REVIEW.md`
- Usage vs limits
- Drift warnings
- Pending writes under `.loop/pending/` when staged

Return:

1. `plan/MEMORY_REVIEW.md` path
2. Memory and user char usage vs limits
3. Drift warnings
4. Pending staged writes (if `--stage`)
5. Next action (`loop pending list` / approve / reject)
## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md`
2. `memories/SOUL.md`
3. `memories/USER.md`
4. `memories/MEMORY.md`
5. `DOUBTS.md`
6. `DECISIONS.md`
7. `HANDOFF.md`
8. `plan/MEMORY_REVIEW.md` if it exists

9. `memories/SOUL.md`
10. `memories/USER.md`
11. `memories/MEMORY.md`
12. `DECISIONS.md`
13. `HANDOFF.md`
14. `DOUBTS.md`
## Loop

```text
ENSURE LAYOUT -> SCAN STATE -> CURATE -> WRITE MEMORY_REVIEW -> STAGE OR APPLY -> LOG SESSION
```

### Write budget

Write bullets with the writer, not by hand:

```bash
loop record memory --note "<what a future session must know>"
```

It bounds the bullet (300 characters) **and** the file: older bullets past the newest
few are pushed to `plan/archive/MEMORY_LOG.md` during the same write, in full. So
`memories/MEMORY.md` is inside its 2,200-byte ceiling after every write rather than
after a later rotation.

An over-long bullet is refused. That is the signal it is an argument, not a memory -
`loop record decision` and `loop record evidence` keep those, and the bullet cites them.

Hand-written sections (the undated kind above `## Recent`) are never rotated, so
standing guidance goes there and is kept current in place.

### Command

`/memory-review`

### Script

```bash
python scripts/memory_curator.py
loop memory review
```

Curate and write this workspace's memory (default):

```bash
python scripts/memory_curator.py
loop memory review
```

This workspace's own memory applies directly - it is rule-derived, reversible,
and not a "high-risk external action" under AGENTS.md non-negotiable #5. The
approval queue is reserved for writes a human must judge: a parent workspace
proposing into a sub-product, and agent-authored skill files.

Report only, change nothing:

```bash
python scripts/memory_curator.py --review-only
```

Stage for approval instead of writing (opt-in):

```bash
python scripts/memory_curator.py
loop memory review
```

### Limits

- `memories/MEMORY.md`: ~2,200 chars
- `memories/USER.md`: ~1,375 chars
- Entries separated by `§`

### Closeout Rules

1. Product facts belong in `plan/main_plan.md` and step plans - not duplicated in memory diary entries.
2. User preferences belong in `memories/USER.md`.
3. Session progress diary belongs in `memories/MEMORY.md`.
4. Default is direct apply for this workspace's own memory; use `--stage` only when the user explicitly asks for approval-gated writes. Staged `replace` payloads go stale fast - approving one after the file moved on re-applies an old snapshot.
5. Log the review in `state.db` via the script.

## When to use

- At closeout of `/plan-loop`, `/develop-product`, and `/loop-engine`
- When memory feels duplicated across `HANDOFF.md`, `plan/SESSION_MANIFEST.md`, and `memories/MEMORY.md`
- After `/migrate-import`
