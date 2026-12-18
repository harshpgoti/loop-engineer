---
name: data-engineering
description: Designs and validates data models, migrations, pipelines, quality controls, lineage, retention, and tenant-safe access. Use when work changes stored, transformed, imported, exported, or analytical data.
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain bulk-ingestion, data-research, two-tier-extraction, schema-unify and minion-orchestrator (MIT, Garry Tan)"
---

# Data Engineering

Inherits `docs/SKILL_CONTRACT.md`.

## Output

Return changes, validation evidence, lineage and retention impact, findings, rollback or
recovery path, and remaining approval requirements.

- Schema/migration changes
- Validation evidence (forward/recovery, idempotency, replay, compatibility, data-quality thresholds)
- Access-control, retention, deletion, tenant-isolation tests
- Lineage and retention impact
- Findings (with the Pre-Report Gate applied)
- Rollback or recovery path
- Remaining approval requirements

### Validation

- Migration forward/recovery, idempotency, replay, and compatibility tests
- Data-quality thresholds with explicit failure routing
- Access-control, retention, deletion, and tenant-isolation tests where applicable

### Pre-Report Gate

`docs/shared/pre-report-gate.md` - the four questions every HIGH or CRITICAL
clears before it ships. Here, "cite it exactly" means **the exact column, query, table, or file, with its diff or migration reference**.

## Failure modes

### Common false positives

Skip these unless the data product or stage of work shows otherwise. Each is a pattern the
LLM reviewer will reach for; in this codebase or stage, it is almost always wrong.

- "Add an index" on a table that is read <10 times/day. Indexes are a build cost; add them when
  a query plan proves they pay back, not because they sound right.
- "Use UUID instead of auto-increment PK" without naming the multi-region or distributed-write
  reason. Single-region, single-writer apps are fine with serial PKs.
- "Denormalize for performance" when the join is on a foreign key with an existing index.
  Denormalization fixes hot-path latency, not every slow query.
- "Add a soft-delete column" when the data is regulated and must be erased on request, not
  marked deleted. Soft delete is a UX choice; erasure is a compliance one.
- "Add a `created_at`/`updated_at` on every table" when no consumer reads them and no audit
  trail is in scope. Columns are a maintenance cost.
- "Use a separate read replica" at <1k daily active users. Read replicas pay back at scale;
  premature replication is operational drag.
- "Switch to `bigint` IDs" on a table that will not exceed 2^31 rows in the product's lifetime.
  `int` is fine; cite the growth plan that proves otherwise.
- "Add row-level security" when the product is single-tenant. RLS is the right answer for
  multi-tenant; for single-tenant it adds a filter the query planner may not optimize.
- "Add a cache layer" when the read path is sub-100ms and the dataset fits in memory.
  Caching fixes a measured latency budget, not a vague worry.
- "Migration is irreversible" on a forward-only expand-contract migration that already has a
  rollback contract in `DECISIONS.md`. Reuse the recorded policy.
- "Foreign key missing" on a polymorphic association or an event-log row that intentionally
  has no FK. The reviewer missed the design.
- "Add a unique constraint" on a column whose duplicates are a known feature (audit log of
  retries, idempotency keys, time-series samples). Cite the product rule that proves uniqueness.
- "Schema column should be `NOT NULL`" when the column represents optional metadata by design
  (e.g., a soft `deleted_at`). Nullability is a product decision.
- "Add a database view for query X" when X is used once and the join is six lines. Views are a
  reuse boundary; premature views are documentation debt.

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. `loop entry --open` - open doubts and gates not passed
3. the migrations and schema files
4. the pipeline definitions

## Loop

```text
READ schema + migrations + pipeline -> STATE source, owner, classification, schema, freshness, volume, retention -> EMIT findings (completeness, uniqueness, validity, consistency, timeliness)
```

1. State source, owner, classification, schema, freshness, volume, and retention contracts.
2. Design migrations for compatibility, safe retry, validation, and rollback.
3. Check completeness, uniqueness, validity, consistency, and timeliness.
4. Preserve lineage from source through transformations to every consumer.
5. Scope tenant-owned access on the server and test cross-tenant denial.
6. Use synthetic or de-identified fixtures; keep sensitive data out of tests and prompts.
7. For a model run over many items, or a reshape of stored records, follow
   `skills/data-engineering/agentic-batch.md`: an approved USD cap, a 5-10 item trial, a ramp,
   status read from disk, and a privacy wall before any model call.

## Continuation

A migration is forward-only in production; expand-contract is the
default. A migration that cannot be rolled back is a planning problem,
not a build-time surprise — escalate to the user.
