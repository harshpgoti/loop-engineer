---
name: release-check
description: "Run a focused pre-production readiness check and write RELEASE_CHECK.md: is the product ready to launch?"
metadata:
  origin: "Loop Engineer; adapted from the pstack poteto-mode shipping playbook (MIT, Lauren Tan)"
---

# Release Check

Inherits `docs/SKILL_CONTRACT.md`.

Provide a launch-focused gate review before production release or `G-RELEASE-01` approval.

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

In central-tool setup, read command/skill files from `loop-engineer/`, but read and write product-state files in the registered product workspace.

1. `AGENTS.md`
2. `skills/deployment-plan/SKILL.md`
3. `plan/main_plan.md`
4. `TASKS.yml`
5. `GATES.yml`
6. `plan/PROD-GAP.md`
7. `docs/TEST_PLAN.md`
8. Product source tree

- `skills/deployment-plan/SKILL.md`
- `plan/main_plan.md`
- `TASKS.yml`
- `GATES.yml`
- `plan/PROD-GAP.md`
- `docs/TEST_PLAN.md`
- product source tree
## Loop

```text
READ PLAN/GATES/PROD-GAP -> SCAN SOURCE TREE -> CHECK TESTS/CI/ENV/SECRETS/DOCS/DEPLOY -> WRITE RELEASE_CHECK.md -> UPDATE DEPLOYMENT_PLAN.md
```

### Verdict per change

Each change that would ship needs its own verdict - `PASS`, `PASS+NOTES` or `FAIL` - from a
verifier that did not write it and ran it as a user would. Green CI and an approving bot
review are not verdicts. A verdict covers a patch, not a SHA: after a rebase, compare
`git diff <base>...<tip> | git patch-id --stable` at the verdict tip and the current tip.
The same patch-id keeps the verdict; a changed patch needs a fresh one. Record each verdict,
its verifier and its patch-id in `RELEASE_CHECK.md`. Merging stays a step the user approves
(`AGENTS.md` #5): this check reports and never merges.

### Optional script

Use `scripts/release_check.py` for a structured draft, then refine with product-specific release requirements. Run `scripts/deployment_plan.py` to refresh deployment targets and ask only unresolved cloud/LLM questions.

```bash
python scripts/release_check.py
```

Custom workspace:

```bash
python scripts/release_check.py --workspace ../product
```

## Continuation

**Read-only - deliberately does not cascade.** Analysing and reporting is this
command's product; recommending a next command is correct here, not a
continuation failure. Any *fix* it identifies belongs to `/revise-plan`,
`/develop-product`, or a `TASKS.yml` entry. See `docs/CONTINUATION.md`.

## Output

Return:

1. `RELEASE_CHECK.md` path
2. Release status
3. Blockers and warnings
4. Deployment plan status
5. Next recommended command

### Write

- `RELEASE_CHECK.md`
- `DEPLOYMENT_PLAN.md`
- `.ai/SESSION_LOG.md`

### Checks

- tests
- CI
- a verifier verdict per change whose patch-id still matches
- env examples
- secrets-like patterns
- docs
- deploy artifacts
- rollback path
- monitoring/ops gaps when visible
- P0 blockers from `plan/PROD-GAP.md`
- unresolved deployment questions in `DEPLOYMENT_PLAN.md`

### Closeout

If not ready, route technical blockers to `/develop-product` and human blockers to `DOUBTS.md` and `HANDOFF.md`. Refresh `DEPLOYMENT_PLAN.md` and inform the user about reused vs unresolved deployment decisions.
