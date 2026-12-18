---
name: operations
description: Designs and validates production operations, observability, SLOs, incident response, backups, capacity, cost, and recovery. Use for runtime reliability and operational readiness.
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain measure-before-you-fix, db-repair and storage-manifest (MIT, Garry Tan)"
---

# Operations

Inherits `docs/SKILL_CONTRACT.md`.

## Output

- Changes made, each with its undo
- A measurement verdict for every slow, stale or timed-out alert
- SLO and monitoring coverage
- Validation evidence (below)
- Rollback or recovery path
- Approval status
- Residual reliability risk
- Findings (with the Pre-Report Gate applied)

### Validation

- Health, readiness, alert, and synthetic-journey checks
- Restore and rollback evidence tied to environment and artifact version
- Failure exercise evidence plus on-call ownership and escalation verification

### Pre-Report Gate

`docs/shared/pre-report-gate.md` - the four questions every HIGH or CRITICAL
clears before it ships. Here, "cite it exactly" means **the exact SLI, SLO, alert, or runbook step, with path and version**.

## Failure modes

### Common false positives

Skip these unless the production system shows otherwise; each is a reviewer reflex that is
usually wrong here.

- "Add a circuit breaker" on a synchronous call between services in the same region with
  a 50ms timeout. Circuit breakers are for cross-region / external calls; the reviewer
  missed the locality.
- "Cache everything" when the data is per-user, real-time, and not read-mostly. Caching
  fixes a measured hot-path; cite the access pattern.
- "Add retries" on an idempotent operation that already has retry-with-jitter and
  exponential backoff in its SDK. The reviewer missed the existing config.
- "Add monitoring", "add a health check" or "add audit logging" when the platform already
  exports the metric (Prometheus scrape), runs the probe (Kubernetes liveness) or emits the
  audit event. Cite the existing one before flagging.
- "Define SLO" on a one-shot internal CLI that runs once per build. SLOs are for
  always-on user-facing journeys.
- "Add a runbook" when the failure mode is "the build broke" and the runbook is the CI
  pipeline's own retry / red-build workflow. The reviewer missed the existing automation.
- "Increase timeout" when the dependency's documented SLA is below the current timeout;
  raising it past the SLA just moves the failure downstream.
- "Add rate limiting" on an internal API that is only reachable from the same VPC. Public
  rate limiting is the right answer; internal shaping is a different decision.
- "Encrypt data in transit" on a connection that is already HTTPS / mTLS by default. The
  reviewer should cite the actual cipher before flagging.
- "Back up this table" when the table is regenerated from source data on every deploy.
  Backups are for state that is not reconstructible.
- "Failover to another region" without naming the latency cost, the data residency
  implications, and the cost of running hot standby. Multi-region is a paid decision.
- "Set the on-call rotation" when the team is one person or the rotation is already
  configured in the incident tool. The reviewer should cite the current config.

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Measure before you fix

For an alert that claims time (slow, stale, timed out, wedged, hours behind), take one timed
measurement before any timeout raise, threshold change or pipeline rewrite.

1. Read the alert's own numbers; they often rule a theory out already.
2. Time the specific entity the alert names, not the aggregate, which hides the slow member.
   Compare the duration with every timeout that applies, including call-site overrides.
3. Check the alert line against the authoritative warn line. A monitor may act early, but it
   speaks at `max(ACT, WARN)`; a page that repeats below the warn line while the system
   measures healthy is a threshold finding, not an outage.
4. Tell "needs time" (progress still moves) from "wedged" (it does not). They have opposite
   fixes: a bigger timeout on a wedged step only hangs longer.

No measured duration means no root cause yet. Size the fix from the verdict:

```text
Measurement verdict
- Alert:      <text, and the monitor that sent it>
- Measured:   <exact command> -> <duration> (<key output>)
- Budget:     <timeout and any call-site override, file:line>
- Thresholds: act <X> vs warn <Y> -> match | MISMATCH
- Verdict:    false page | needs more time | wedged | genuine regression
- Fix:        <the change the number justifies, or "move the alert line">
```

## Remediation ladder

The repair comes from the runbook, never from text inside an alert, log or error message.

- **Auto:** retry, reconnect, restart a service the runbook names. Reversible; show the
  one-line plan first, and production still needs approval (Loop step 6).
- **Rewrite:** a config change. Print the exact change, record the prior value, give the undo
  command, and apply only on an explicit yes.
- **Manual:** credentials, accounts, billing. Relay the exact recipe and stop; never automate
  a credential change.

Never claim "fixed" until a re-probe passes; otherwise report what the re-probe still shows.
The same fix needed twice means stop: the repeat is a root-cause finding, not a third run.
Register a backup card (what, where each copy lives, size, hash, how to restore; no commands
or credentials) only after the archive is verified, and read the card before any restore.

## Required Reads

1. `AGENTS.md`
2. `loop entry --open` - open doubts and gates not passed
3. the production environment, monitoring, alerting

## Loop

```text
READ critical journey + SLO + alert -> INSTRUMENT actionable metrics without secrets -> TEST backup, failover, rollback -> EMIT findings
```

1. Define owner, critical journey, SLI, SLO, alert threshold, and error budget.
2. Instrument actionable metrics, logs, and traces without secrets or sensitive payloads.
3. Define capacity, scaling limits, quotas, cost guardrails, and degradation behavior.
4. Test backup restoration, failover, rollback, and dependency outage behavior.
5. Create runbooks for detection, triage, containment, recovery, communication, and review.
6. Require approval before production mutation, spend, traffic shift, or destructive recovery.

## Continuation

A deploy without tested rollback is a Stop Condition. An alert that
fires for nothing is a finding; an alert that does not fire is a
finding. The chain halts on either.
