---
name: automation-audit-ops
description: "Audit every automation the chain runs - CI workflows, scheduled jobs, hooks, scripts - for dead, broken or unowned entries."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain cron-scheduler, cron-via-minions and the cron-schedule guide (MIT, Garry Tan)"
---

# Automation Audit Ops

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for auditing the automations the
chain runs. The chain has scripts, hooks, scheduled jobs, CI
workflows, and external integrations. Over time, automations go stale
(their owner leaves, the upstream API changes, the script breaks
silently). The audit surfaces dead, broken, or unowned automations.

## When to use

- During a chain release, as part of the release-readiness check.
- After adding a new hook or scheduled job, to make sure the change
  is consistent with the rest.
- As a periodic maintenance signal: monthly or quarterly.
- When a CI failure is mysterious: the audit surfaces the
  automations that might be related.

### When not to use

| Instead of this skill | Use |
|---|---|
| A code review | `code-reviewer` |
| A security review | `security-compliance` |
| A performance review | `latency-critical-systems` |
| A docs review | `living-docs-governance` |

## Output

A single Markdown report with the four categories, a per-automation
list and the schedule findings. The audit is read-only; the maintainer triages.
## Failure modes

### Anti-patterns

- **An audit that becomes a chore.** The audit is a signal, not a
  habit. A monthly audit is fine; a daily audit is noise.
- **An audit that flags everything.** A report with 100 findings
  is a report that gets ignored. The audit is severe on the
  most-impactful items, light on the rest.
- **An audit that hides the owner.** "Stale" is a fact; "who owns
  it" is a fact. Both belong in the report.
- **An audit that runs without a fix path.** The report must
  name the fix for each finding, not just the finding.
## Related Skills

`code-reviewer` - the per-PR review; the audit is the whole-project view; `release-check` - the consumer of the audit; treats stale or unowned automations as release blockers; `living-docs-governance`.

## Required Reads

1. `AGENTS.md`
2. `scripts/automation_audit.py`
3. `plan/SCHEDULES.json`, `loop schedule check`, `loop schedule list`, `loop runs`
4. the LE app's manifests, hooks, harnesses, scripts, and CI

## Loop

```text
WALK the LE app's automation surface -> CLASSIFY each automation (healthy / stale / unowned / risky) -> EMIT plan/AUTOMATION_AUDIT.md
```

### What the Audit Walks

| Source | What it checks |
|---|---|
| `.claude/settings.json*` and equivalents | registered hooks; matched scripts exist |
| `harnesses/*.json` | trust + invocation fields consistent with the LE app |
| `scripts/` | every script has a matching test; deprecated scripts removed |
| `manifests/install_profiles.json` | every capability in a profile has a positive context budget |
| `manifests/capabilities.json` | every command in a capability is reachable from at least one activation source |
| `manifests/agents.json` | every role has `model` and `hands_off_to`; assurance roles are independent from builders |
| `docs/UPGRADE.md` and similar | upgrade paths reference current code, not deprecated scripts |
| `templates/` | all templates are referenced by at least one command or skill |
| GitHub Actions / `.github/workflows/` | all referenced scripts exist; all secrets are declared |
| `plan/SCHEDULES.json` and every host schedule | the schedule checks in step 2 |

### 1. Run the audit

```bash
python scripts/automation_audit.py --root <le-app> --out plan/AUTOMATION_AUDIT.md
```

The script walks the sources above and emits a Markdown report.

### 2. Audit the schedules

The script does not read schedules; check them yourself. For every job in
`plan/SCHEDULES.json` and every schedule installed on a host (crontab, systemd, launchd,
Windows Task Scheduler, `on: schedule` workflows, Claude `/loop` or cloud tasks), each
failed check is a finding:

- **Thin prompt.** The host entry runs `loop run <job>`; the runner builds the prompt, which
  points at its run brief (`.loop/run-brief/`). A long hand-written host prompt is a finding.
- **Push triggers.** For a job pushing from github-actions, every push-triggered workflow
  ignores `loop/auto/**` or holds no secret (`loop schedule check` warns).
- **Staggered.** At most 1 job per 5-minute slot. `loop schedule check` enforces this for
  enabled jobs; check host-only entries yourself.
- **Notify.** `notify` is `none`, the only value the spec accepts.
- **Idempotent.** A second run of one slot does no work twice (`loop run` locks each slot and
  skips one already delivered); long work checkpoints and resumes.
- **Dated report.** Every run leaves `.loop/runs/<job>/<slot>/REPORT.md`.
- **Exit codes checked.** No `2>/dev/null` and no `|| true` around the run.
- **No secrets in logs.** No env dump, no `set -x`, no credential value in a log or report.
- **Owner.** Each job names an owner role (a role, not a person); the spec has no owner key,
  so the report records it.
- **Deadman.** No run without a report: `loop runs` lists a started run with no `run.json`,
  older than its budget plus 15 minutes, as lost.
- **Breakers reviewed.** No tripped breaker in `loop schedule list` left unreviewed.
- **Declared.** No host schedule missing from `plan/SCHEDULES.json`.
- **Runtime present.** No schedule on a host without the Loop runtime and its guard hook.

The audit reports. Enabling, fixing or removing a schedule is the user's step.

### 3. Triage the report

The report's structure is:

- **Healthy** — automations that pass every check.
- **Stale** — automations that reference a non-existent file or skill.
- **Unowned** — automations with no clear owner; the chain cannot
  reach the owner on a failure.
- **Risky** — automations that depend on a secret or external API
  that has rotated or expired.

The report is a list, not a verdict. The maintainer triages.

### 4. Take action

- **Stale** — remove the stale automation, or fix the reference.
- **Unowned** — the maintainer names an owner role (never a person's
  name); the next audit report records it. `plan/SCHEDULES.json` has no
  owner key, and an unknown key fails `loop schedule check`.
- **Risky** — rotate the secret, update the API version, or add a
  fallback.

## Continuation

Stale or risky automations become Stop Conditions in the next release
check. Unowned automations need an owner role from the maintainer before
the next audit.
