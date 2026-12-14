# Phase: Release

> Loaded by `skills/develop-product/SKILL.md` when `BUILD PHASE: release` - the build is
> complete and the remaining work is getting it shippable. Load only this file.

## Purpose

Close the production gaps: security, compliance, deployment, CI/CD.

## Read First

1. `plan/BUILD_CONTEXT.md`
2. `skills/security-compliance/SKILL.md`
3. `skills/prod-gap/SKILL.md`
4. `skills/deployment-plan/SKILL.md`
5. `skills/cicd-release/SKILL.md`
6. `skills/release-check/SKILL.md`
7. `plan/PROD-GAP.md`, `DEPLOYMENT_PLAN.md`

This is the only phase that loads these release skills - which is why they are not in the
other phases' read lists.

Load with them when the run needs them:

- `skills/codehealth-mcp/SKILL.md` - health snapshot feeding the gap analysis
- `skills/config-gc/SKILL.md` - pre-release config audit
- `skills/gateguard/SKILL.md` - machine-verifiable gate enforcement
- `skills/dashboard-builder/SKILL.md` - release dashboard when one is wanted

## Process

1. **Run the gap analysis**: `loop prod-gap`. Work its P0s, then P1s.
2. **Security and compliance** via `skills/security-compliance/SKILL.md`. Secrets,
   tenant isolation, dependency audit. Nothing regulated moves before
   `G-SENSITIVE-DATA` passes.
3. **Deployment plan** - `loop deployment-plan`. Reuse cloud/LLM answers already in
   `DECISIONS.md` - every scope reads the same file, so nothing is inherited across a boundary.
4. **CI/CD** via `skills/cicd-release/SKILL.md`.
5. **Release readiness**: `loop release-check`. `error` findings are launch blockers,
   including unresolved findings in any sub-product.

## Done means

The product is not done until each of these holds, and each is checked, not asserted:

- PRD and ADRs exist. Every feature passed its checklist and its Tasks section matches `TASKS.yml`
- Every done task carries `verified_by` - a green run or a recorded waiver
- Backend, database migrations and frontend work; agent loops are schema-validated
- Tests and evals pass; security scans pass or carry documented waivers
- The product's risk and compliance packet exists
- CI/CD deploys to staging; rollback and smoke tests are documented
- `loop feature converge` shows no critical drift and `plan/PROD-GAP.md` has no open P0
- `DEPLOYMENT_PLAN.md`, `memories/MEMORY.md` and `HANDOFF.md` are current

## Human approval

Deploying, spending, publishing and anything irreversible or external needs explicit
user approval (`AGENTS.md` #5). Prepare the change and ask - do not execute it and report.

## Continue automatically

- **Gaps closed, no approval needed** -> continue through the checklist.
- **An action needs approval, or a blocker is human-owned** -> Stop Condition. Name the
  action, what it will do, and what you need from the user.

## Output

Gaps closed, scan results, deployment plan state, release-check verdict, and the exact
list of things awaiting a human.
