---
name: security-compliance
description: "Review work for security, privacy, sensitive data, tenant isolation, audit logs, secrets, prompt injection and approval boundaries."
metadata:
  origin: "Loop Engineer; adapted from gbrain company-brainify, publish, mcp-access, voice-persona-mars and webhook-transforms (MIT, Garry Tan)"
---

# Security Compliance

Inherits `docs/SKILL_CONTRACT.md`.

## Output

- Findings ordered by severity
- Baseline delta, policy outcome, scanner/rule provenance, and evidence-pack location
- Required fixes
- Counsel-needed items
- Gate status for `G-SECURITY-01`, `G-COMPLIANCE-01`, and sensitive-data gates
- The report written to `plan/SECURITY_REVIEW.md`, its last line the verdict alone:
  Approve, Warning or Block (pass -> Approve, warn -> Warning, fail or error -> Block);
  scanner findings, when any, to `plan/SECURITY_FINDINGS.json` in the
  `scripts/assurance_findings.py` format

A `fail` outcome is a launch blocker; a `warn` is recorded but does
not block.

## Failure modes

### Common false positives

Skip these unless the codebase shows otherwise; each is a reviewer reflex that is usually
wrong here.

- "Hardcoded secret" on a value that is a SHA-256 fingerprint, a UUID-shaped test
  identifier, or a public-facing webhook path (e.g., `hooks.example.com/...` with no
  signature in the file). Cite the regex match and the surrounding code before flagging.
- "Missing CSRF token" on a same-origin JSON API consumed only by an authenticated SPA
  with `SameSite=Strict` cookies and a custom header. CSRF protection matches the
  threat model; cite the actual cookie configuration.
- "JWT in localStorage" on a code path that does not use JWT, or a snippet quoted from
  documentation. The reviewer should look at the running auth flow, not the comment.
- "Permission check missing" on an internal endpoint reached only by another
  server-scoped handler that already enforced the check. Server-side scoping is the rule;
  cite the caller.
- "PII in logs" on a structured-log line that prints only `org_id` and a correlation id,
  or a value the user typed that is the legitimate input to a search.
- "Use a stronger hashing algorithm" on a value that is already bcrypt/argon2/scrypt with
  a documented cost factor, or on a cache key (cache keys are not secrets).
- "Add rate limiting" on an endpoint that already sits behind an upstream gateway with a
  rate-limit policy. The reviewer missed the gateway.
- "Disable autocomplete on password field" on a non-password field. The browser's
  autocomplete hint matches the field's purpose; flagging it is a category error.
- "Add CORS allowlist" when the request is same-origin or the response already sets a
  restrictive CORS policy that the reviewer missed.
- "Use HttpOnly cookies" on a session that does not use cookies (e.g., a bearer token
  service-to-service flow). The threat model for cookies does not apply.
- "Output not encoded" on a value rendered into a context that is not HTML (a JSON
  response, a CSV cell, a database parameter binding). Cite the sink before flagging.
- "Dependency vulnerable" when the scanner is reading an outdated advisory database or the
  product pins a version that supersedes the vulnerable one. Verify the advisory against
  the resolved version.
- "Tenant isolation missing" on a query that scopes by `org_id` server-side, even if the
  scope is implicit through a session lookup. The reviewer should follow the query plan,
  not the SQL string.
- "Prompt injection possible" on a value that is rendered into a system prompt only after
  escaping, sanitisation, or stripping of control characters. Cite the actual escape
  function before flagging.

## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. `skills/safeguard/SKILL.md`
3. `loop entry --open` - open doubts and gates not passed
4. the product source tree
5. the change set under review

## Loop

```text
READ the open gates and doubts -> ESTABLISH scope and policy threshold -> RUN deterministic checks (secrets, permissions, hooks, MCP, tenant scope) -> EMIT structured findings
```

1. Establish scan scope, policy threshold, baseline, trusted roots, and excluded generated/vendor paths before scanning.
2. Run deterministic checks first: secrets, permissions, hooks, MCP/tool configuration,
   instruction injection, unsafe execution, dependency exposure, tenant scope, and sensitive-data flows.
3. Emit structured findings using `docs/SKILL_CONTRACT.md`: stable rule ID and fingerprint,
   severity, confidence, location, evidence, remediation, and provenance.
   Use `scripts/assurance_findings.py` for baseline deltas, policy verdicts, and SARIF.
4. Deduplicate by fingerprint. Mark baseline findings as unchanged/new/resolved; never erase
   an issue because it was known. Exceptions require owner, rationale, scope, and expiry.
5. Verify high-severity findings independently and fail closed when required evidence or
   scanner provenance is missing.
6. Record counsel-needed issues (`loop doubts add --ask counsel`) and compliance evidence
   (`loop record evidence`).

Before open-sourcing a repo or sharing docs outside the team (investors, vendors), run
`skills/security-compliance/pre-publish.md`.

### Hard Rules

- No real sensitive or regulated data until the relevant gate passes.
- No sensitive data in logs, fixtures, screenshots, or third-party prompts.
- All tenant data is server-scoped by `org_id`.
- High-risk external actions require human approval in v1.
- Scope is not authority: a token's scope says what it can do, not what the user approved.
  Never retry with a broader scope.
- Only ids cross a URL; content, tokens and personal data never go in a path or query string.

### Review Areas

- Product-specific regulatory requirements
- Vendor/subprocessor risk
- Secrets management
- Encryption
- Audit logging
- IDOR and tenant isolation
- Prompt injection
- Workflow authorization
- Webhook receivers: authenticate before parsing (`skills/api-design/SKILL.md`)
- Incident response
- Network device configuration (SSH versions, SNMP, AAA, NTP, plaintext protocols) via `skills/network-config-reviewer/SKILL.md` when the product includes managed network infrastructure

### Policy outcome

- `pass`: no finding crosses the active policy threshold.
- `warn`: evidence is complete but non-blocking risk remains.
- `fail`: a threshold is crossed, required evidence is missing, or verification failed.
- `error`: the scan itself could not establish a trustworthy result; never convert this to pass.

## Continuation

Outside a work chain, a failing gate is a Stop Condition: halt; the user
resolves the underlying issue; then re-run. Inside one, Block halts the
stage: the builder fixes the finding and a fresh review re-runs; a stage
that fails on more than 2 sources is Stop Condition 5
(`skills/loop-engine/chain.md`), and the chain report lists every Block
finding and its fix. Counsel-needed items are
recorded in `DOUBTS.md` with the user as the named approver.
