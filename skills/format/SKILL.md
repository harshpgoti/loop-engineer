---
name: format
description: "Format the project with the command in .loop/dev_config.json, or check formatting with --check."
disable-model-invocation: true
---

# format

Inherits `docs/SKILL_CONTRACT.md`.
Format the project. Stack-agnostic via `<workspace>/.loop/dev_config.json`. Use
after writing code, before a commit, or as a CI gate (with `--check`).

## Required Reads

1. `AGENTS.md`

2. `<workspace>/.loop/dev_config.json` (the format config; reads `format.command`). In a
   scheduled run's worktree it is the main workspace's file (`LOOP_RUN_HOME`); a copy in
   the worktree changes nothing.

## Loop

```text
READ .loop/dev_config.json -> RUN the configured format command -> EMIT pass/fail
```

### Script

```bash
python scripts/dev.py format --workspace <ws>            # write
python scripts/dev.py format --workspace <ws> --check  # check only
```

## Output

1. A summary of long output (the first findings, the last lines) + exit code; `--full`
   prints all of it
2. A clear "no config" message if `<workspace>/.loop/dev_config.json` does
   not declare a `format.command`

## Continuation

A failed check (`--check`) is a Stop Condition. A successful write
returns 0. A workspace without the config file is guided to add one.

## Failure modes

### Stop conditions

Stop and report rather than guessing: a check fails for a reason only the user
can settle, the working tree holds unrelated changes, or the action would be
irreversible without approval. See `docs/shared/stop-rollback.md`.

### Rollback

Every write this skill makes is reversible: the change is staged or backed up
before it lands, and `git checkout -- <path>` (or the named backup) restores the
prior state. See `docs/shared/stop-rollback.md`.
