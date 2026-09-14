---
name: commit
description: "Stage all changes and commit with a conventional-commits message. Stack-agnostic via <workspace>/.loop/dev_config.json. Use after /lint, /test, and /format pass."
---

# commit

Inherits `docs/SKILL_CONTRACT.md`.
Stage all changes and commit with a structured message that follows the
conventional-commits template. Stack-agnostic via `<workspace>/.loop/dev_config.json`.
Use after `/lint`, `/test`, and `/format` have passed.

## Required Reads

1. `AGENTS.md`

2. `<workspace>/.loop/dev_config.json` (the commit config)

## Loop

```text
READ .loop/dev_config.json -> RUN `loop check` -> VALIDATE the message against the template -> STAGE all changes -> COMMIT
```

`loop check` runs the executable constraints first - credential values, unscoped tenant
queries, diffs over the task's cap, source with no covering test. A `high` finding stops
the commit; the script enforces it, so it holds in every harness.

### Script

```bash
python scripts/dev.py commit --workspace <ws> --message "feat(loop): add /lint command"
```

## Output

1. Validation result (type, scope, subject length)
2. The git commit result (commit hash + summary)
3. A clear "no config" message if `<workspace>/.loop/dev_config.json` does
   not declare a commit config

## Continuation

After a successful commit, the chain continues with the next action
(from `HANDOFF.md`). A validation failure is a Stop Condition; the user
authors a corrected message and re-runs.

### Commit Message Template

```
<type>(<scope>): <subject>

<body>

<footer>
```

Allowed types (configurable): `feat`, `fix`, `docs`, `refactor`, `test`,
`chore`. Subject max length: 72 chars.

## Failure modes

### Stop conditions

Stop and report rather than guessing: a check fails for a reason only the user
can settle, the working tree holds unrelated changes, or the action would be
irreversible without approval. See `docs/shared/stop-rollback.md`.

### Rollback

Every write this skill makes is reversible: the change is staged or backed up
before it lands, and `git checkout -- <path>` (or the named backup) restores the
prior state. See `docs/shared/stop-rollback.md`.
