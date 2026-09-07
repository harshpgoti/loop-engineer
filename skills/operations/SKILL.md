---
name: operations
description: Designs and validates production operations, observability, SLOs, incident response, backups, capacity, cost, and recovery. Use for runtime reliability and operational readiness.
---

# Operations

Inherits `docs/SKILL_CONTRACT.md`.

## Required method

1. Define owner, critical journey, SLI, SLO, alert threshold, and error budget.
2. Instrument actionable metrics, logs, and traces without secrets or sensitive payloads.
3. Define capacity, scaling limits, quotas, cost guardrails, and degradation behavior.
4. Test backup restoration, failover, rollback, and dependency outage behavior.
5. Create runbooks for detection, triage, containment, recovery, communication, and review.
6. Require approval before production mutation, spend, traffic shift, or destructive recovery.

## Validation

- Health, readiness, alert, and synthetic-journey checks
- Restore and rollback evidence tied to environment and artifact version
- Failure exercise evidence plus on-call ownership and escalation verification

## Output

Return changes, SLO and monitoring coverage, validation evidence, structured findings,
rollback or recovery path, approval status, and residual reliability risk.

## Pre-Report Gate

Each HIGH or CRITICAL must clear four questions before it ships. Drop or downgrade if
any answer is "no":

1. Can I name the exact SLI, SLO, alert, runbook step, or operational artifact (with
   path and version) under concern?
2. Can I describe the user-visible failure mode - what breaks, for whom, for how long,
   in what scenario?
3. Have I confirmed the rule still applies against the current deployment shape, not
   against a stale runbook or a forgotten staging environment?
4. Is the severity defensible at this stage of the product, not just in principle?

A clean operations review is a valid outcome. Stating "no findings" beats manufacturing
one to look thorough.

## Common False Positives

Skip these unless the production system or stage of work shows otherwise. Each is a
pattern the LLM reviewer will reach for; in this codebase or stage, it is almost always
wrong.

- "Add a circuit breaker" on a synchronous call between services in the same region with
  a 50ms timeout. Circuit breakers are for cross-region / external calls; the reviewer
  missed the locality.
- "Cache everything" when the data is per-user, real-time, and not read-mostly. Caching
  fixes a measured hot-path; cite the access pattern.
- "Add retries" on an idempotent operation that already has retry-with-jitter and
  exponential backoff in its SDK. The reviewer missed the existing config.
- "Add monitoring" on a metric that is already exported via the platform's standard
  collector (Cloud Run metrics, Prometheus scrape, etc.). Verify the alert exists before
  flagging.
- "Define SLO" on a one-shot internal CLI that runs once per build. SLOs are for
  always-on user-facing journeys.
- "Add a runbook" when the failure mode is "the build broke" and the runbook is the CI
  pipeline's own retry / red-build workflow. The reviewer missed the existing automation.
- "Increase timeout" when the dependency's documented SLA is below the current timeout;
  raising it past the SLA just moves the failure downstream.
- "Add a health check" when the platform already provides one (Kubernetes liveness,
  Cloud Run startup probe). Cite the probe before flagging.
- "Add rate limiting" on an internal API that is only reachable from the same VPC. Public
  rate limiting is the right answer; internal shaping is a different decision.
- "Encrypt data in transit" on a connection that is already HTTPS / mTLS by default. The
  reviewer should cite the actual cipher before flagging.
- "Back up this table" when the table is regenerated from source data on every deploy.
  Backups are for state that is not reconstructible.
- "Add audit logging" on an internal admin action that already emits an audit event via
  the platform's structured-logging pipeline. Cite the event before flagging.
- "Failover to another region" without naming the latency cost, the data residency
  implications, and the cost of running hot standby. Multi-region is a paid decision.
- "Set the on-call rotation" when the team is one person or the rotation is already
  configured in the incident tool. The reviewer should cite the current config.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Run the production operations review: observability, SLOs, incident
response, backups, capacity, cost, recovery. Use for runtime reliability and
operational readiness. The skill is wired into the chain; this command is
for direct invocation.

## How To Interpret

If the user says `/operations`, `ops review`, `SLO check`, `runbook check`, or
asks for an operations pass, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/operations/SKILL.md`
3. `GATES.yml`, `DOUBTS.md`
4. the production environment, monitoring, alerting

## Loop

```text
READ critical journey + SLO + alert -> INSTRUMENT actionable metrics without secrets -> TEST backup, failover, rollback -> EMIT findings
```

<!-- merged from the /operations command -->

### Output (invocation)

- SLO and monitoring coverage
- Validation evidence (health, readiness, alert, synthetic-journey, restore, rollback, failure exercise)
- Failure-exercise evidence plus on-call ownership
- Rollback or recovery path
- Approval status
- Residual reliability risk
- Findings (with the Pre-Report Gate applied)

## Continuation

A deploy without tested rollback is a Stop Condition. An alert that
fires for nothing is a finding; an alert that does not fire is a
finding. The chain halts on either.
