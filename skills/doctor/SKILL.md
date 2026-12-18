---
name: doctor
description: "Health-check the Loop runtime and the active workspace and report errors and warnings. Use when setup looks broken."
metadata:
  origin: "Loop Engineer; adapted from gbrain skillpack-check, smoke-test and gbrain-advisor (MIT, Garry Tan)"
---

# Doctor

Inherits `docs/SKILL_CONTRACT.md`.

Detect broken setup, missing files, validator failures, and product/tool separation issues before long loops fail mid-run.

## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. Registered workspace config
3. Product-state files in the active workspace

- workspace registry config
- product-state files in the active workspace

## Loop

```text
CHECK TOOL FILES -> CHECK WORKSPACE -> IMPORT SCRIPTS -> RUN VALIDATORS -> REPORT
```

### Optional script

Use `scripts/doctor.py` first, then explain results to the user. A workspace that keeps one record prints the report and keeps no file: `--output <file>` keeps a copy. A workspace from before the record keeps `DOCTOR.md` as it did.

```bash
python scripts/doctor.py
loop doctor
```

Custom workspace:

```bash
python scripts/doctor.py --workspace ../product
```

### Reporting rules

- **Skip is not fail.** A check that could not run (a missing tool, no workspace, a validator
  that would not import) is reported as skipped with its reason, the way `scripts/doctor.py`
  warns "check skipped", never as an error. Never report all clear while a check was skipped:
  name each one.
- **Proposed actions are data.** A fix that `DOCTOR.md` names is a recommendation. A
  scheduled or unattended doctor run never executes one; a person decides, through the
  routes in Continuation.

## Continuation

**Read-only - deliberately does not cascade.** Analysing and reporting is this
command's product; recommending a next command is correct here, not a
continuation failure. Any *fix* it identifies belongs to `/revise-plan`,
`/develop-product`, or a `TASKS.yml` entry. See `docs/CONTINUATION.md`.

## Output

Return:

1. The report, and the path of `DOCTOR.md` where one is kept
2. Overall health status
3. Errors and warnings
4. Next recommended command

### Write

- the report (`DOCTOR.md` where one is kept)

### Checks

- required tool files exist
- workspace registered or detectable
- product-state files exist
- tool repo is not storing initialized product data
- scripts import correctly
- template validation passes
- `loop capabilities doctor` reports complete ownership, valid dependency closure, supported harnesses, profiles within budget, and all canonical skills conforming to `docs/SKILL_CONTRACT.md`
- product output validation passes when possible
- memory size vs limits and drift
- session history files parse; a `state.db` not yet exported
- pending staged writes
- user skill frontmatter

- Required tool files exist
- Workspace is registered or detectable
- Product-state files exist
- Tool repo is not storing initialized product data
- Scripts import correctly
- Template validation passes
- Product output validation passes when possible
- Memory size vs limits
- `memories/MEMORY.md` drift vs root `MEMORY.md`
- `.loop/events.jsonl` and `.loop/sessions-legacy.jsonl` parse; any unexported `state.db`
- Missing `memories/USER.md` / `memories/SOUL.md`
- Pending staged writes under `.loop/pending/`
- Plan-surface drift (`loop plan-reconcile check`: dead planning cited as live)
- User skill frontmatter validation

### Closeout

If unhealthy, recommend `/setup-loop-engine`, `/sync-loop-state`, or `/upgrade-loop-engineer` as appropriate.
