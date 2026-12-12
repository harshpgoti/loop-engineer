---
name: commit
description: "Commit only the paths you name, with a conventional-commits message, after loop check passes. Use after /lint, /test and /format pass."
---

# commit

Inherits `docs/SKILL_CONTRACT.md`.
Stage only the files and folders you name and commit them with a structured message that
follows the conventional-commits template. Stack-agnostic via
`<workspace>/.loop/dev_config.json`. Use after `/lint`, `/test`, and `/format` have passed.

Never stage everything (`git add -A`): that sweeps in a scratch file, a half-made change or
a secret that is not part of this change.

## Required Reads

1. `AGENTS.md`

2. `<workspace>/.loop/dev_config.json` (the commit config)

## Loop

```text
READ .loop/dev_config.json -> RUN `loop check` -> VALIDATE the message against the template -> STAGE the named paths -> COMMIT them
```

`loop check` runs the executable constraints first - credential values, unscoped tenant
queries, diffs over the task's cap, source with no covering test, and a new violation of an
accepted check in `plan/CHECKS.json`. A `high` finding stops the commit; the script
enforces it, so it holds in every harness. A check git HEAD accepts stays in force until a
commit changes it: dropping or loosening it in the working tree is `high` too, unless a
person approved that change. A `medium` finding names a baseline still to commit with the
registry, and the command that does it.

### Script

```bash
python scripts/dev.py commit --workspace <ws> --path src/app.py --path tests/test_app.py \
  --message "fix(app): reject an empty tenant id"
```

Repeat `--path` for each file or folder. The script runs `git add -- <paths>`, then
`git commit -- <paths>`, so anything staged earlier stays out of this commit. With no
`--path` it refuses and stages nothing. It also refuses, before staging anything and saying
why, a path git would widen: one that starts with `:` (pathspec magic such as `:/`), one
holding a wildcard (`*`, `?` or `[`), or the repository's top folder (`.` at the root).
Name each file or folder of the change instead.

## Output

1. Validation result (type, scope, subject length)
2. The git commit result (commit hash + summary)
3. The paths committed, or the refusal and its reason (no `--path`, or a path it refuses)
4. A clear "no config" message if `<workspace>/.loop/dev_config.json` does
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
before it lands, and `git restore -- <path>` (or the named backup) restores the
prior state. See `docs/shared/stop-rollback.md`.
