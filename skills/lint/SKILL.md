---
name: lint
description: "Run the project's linter with the command configured in .loop/dev_config.json."
---

# lint

Inherits `docs/SKILL_CONTRACT.md`.
Run the project's linter. Stack-agnostic via `<workspace>/.loop/dev_config.json`.
Use before committing or as a CI gate.

## Required Reads

1. `AGENTS.md`

2. `<workspace>/.loop/dev_config.json` (the lint config; reads `lint.command`). In a
   scheduled run's worktree it is the main workspace's file (`LOOP_RUN_HOME`); a copy in
   the worktree changes nothing.

## Loop

```text
READ .loop/dev_config.json -> RUN the configured lint command -> EMIT pass/fail
```

### Script

```bash
python scripts/dev.py lint --workspace <ws>            # check
python scripts/dev.py lint --workspace <ws> --fix     # auto-fix (if configured)
```

## Output

1. A summary of long output (the first findings, the last lines) + exit code; `--full`
   prints all of it
2. A clear "no config" message if `<workspace>/.loop/dev_config.json` does
   not declare a `lint.command`

## Continuation

A failing lint is a Stop Condition; the chain halts until the user
fixes or accepts. A passing lint returns 0. A workspace without the
config file is guided to add one.
