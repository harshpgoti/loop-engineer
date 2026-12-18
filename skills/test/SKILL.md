---
name: test
description: "Run the project's tests with the configured command and record the result in the verification ledger."
---

# test

Inherits `docs/SKILL_CONTRACT.md`.
Run the project's test suite. Stack-agnostic via `<workspace>/.loop/dev_config.json`.
Use before release, after a feature, or as a CI gate.

## Required Reads

1. `AGENTS.md`

2. `<workspace>/.loop/dev_config.json` (the test config; reads `test.command`). In a
   scheduled run's worktree it is the main workspace's file (`LOOP_RUN_HOME`); a copy in
   the worktree changes nothing.

## Loop

```text
READ .loop/dev_config.json -> RUN the configured test command -> EMIT pass/fail
```

### Script

```bash
python scripts/dev.py test --workspace <ws>            # standard
python scripts/dev.py test --workspace <ws> --coverage  # coverage variant
```

## Output

1. A summary of the run (counts, the first failures, the last lines) + exit code; `--full`
   prints the whole output
2. A clear "no config" message if `<workspace>/.loop/dev_config.json` does
   not declare a `test.command`

## Continuation

A failing test is a Stop Condition. A passing test returns 0. A
workspace without the config file is guided to add one.
