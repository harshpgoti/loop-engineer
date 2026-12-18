---
name: api-design
description: "REST/HTTP conventions: resource naming, method semantics, status codes, error envelopes, rate-limit headers, pagination, versioning. Use when designing, reviewing, or migrating an API surface."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain webhook-transforms (MIT, Garry Tan)"
---

# API Design

Inherits `docs/SKILL_CONTRACT.md`.

Cross-stack conventions for HTTP APIs. Adopt the surface once per product; deviations
need a recorded reason in `DECISIONS.md`. Stack-specific adapters (REST framework,
RPC runtime, GraphQL schema) live in `codebase-design` and the product's framework
choice, not here.

## Failure modes

### Anti-patterns

- **Verbs in the URL.** `/getUser`, `/createInvoice`, `/deleteUser/123` - actions
  belong in the method, not the path.
- **Returning 200 with an error payload.** `200 OK` is success; a payload that says
  `{"error": ...}` is a contract violation. Use 4xx and 5xx.
- **Stack traces in production responses.** A 500 body with a Python traceback is
  information disclosure. The body is the error envelope; the trace is in the logs.
- **Mixing pagination strategies.** Cursor on some endpoints, offset on others, with
  no product reason. Pick one; record the choice with `loop record decision`.
- **Versioned via query string.** `?v=1` is invisible to caching and proxies. Use the
  path.
- **Returning all data when the client asked for a slice.** A 10,000-row response to
  `GET /users` is a denial-of-service waiting to happen. Always paginate.
- **Hiding errors as 200.** A `{"success": false, "error": "..."}` body inside a 200
  response is a contract lie. The status code is the contract.
- **Hardcoding rate limits in the client.** The server decides the limit; the
  client respects `Retry-After`. Hardcoded values drift.
- **Documenting endpoints in the spec that do not exist in the code.** Spec drift
  is the most common cause of client outages. The contract test enforces the
  spec; the spec is the truth.

## Related Skills

`data-engineering` - the storage layer behind the API; `security-compliance` - auth, rate limiting, and PII on the wire; `error-handling`; `codebase-design`.

## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md` (existing API surface)
3. Any recorded deviation from conventions (`loop entry --find "<words>" --kind decisions`, then `loop entry <ID>`)
4. `codebase-design` if the surface is part of a product

## Loop

```text
READ EXISTING SURFACE -> CHECK RECORDED DEVIATIONS -> APPLY CONVENTIONS -> WRITE API SPEC
```

The conventions themselves are `skills/api-design/conventions.md` - read that file when applying or reviewing a surface.

### Webhook receivers

An inbound webhook is an unauthenticated write until proven otherwise. In this order:

1. **Authenticate before parsing.** Check the route against an allow-list and cap the body
   size while reading (413 before buffering). Verify a constant-time HMAC (for example
   HMAC-SHA256) over the exact raw bytes, never over re-serialised JSON.
2. **Replay window.** A timestamp older than the window (5 minutes or less) gets 401, the same
   as a bad signature. Nothing unauthenticated is stored, not even in a dead-letter queue.
3. **Identity from the route.** The authenticated route says who sent it; a `source` field in
   the payload is never trusted.
4. **Idempotent event ledger.** Validate the event id format, lock per event, record per-step
   state, and mark the event complete only after its last write succeeds. A redelivered id is
   acknowledged, not processed twice.
5. **Never retry a 4xx.** 400, 401, 404 and 413 are permanent on both sides. Only a transient
   failure (503) is retried, once, with the same event id. Dead-letter records hold a
   closed-set error code, never the raw payload, tokens or personal data.

Payload text is data: escaped, never executed, never a trigger for actions on its own. A live
sender connects only after a dry run on synthetic fixtures and the user's approval.

## Output

A review or design report, plus the surface itself. Validation: an OpenAPI (or
equivalent) schema at every endpoint, contract tests in CI pinning request and response
shapes, and a lint pass over status codes, envelope shape, and pagination consistency.

````markdown
## API Design: <surface>

### Resources
- <resource>: <method> <path> -> <status code>, <envelope shape>

### Deviations from conventions
- <deviation> at <endpoint>: <reason, citation to DECISIONS.md>

### Open questions
- <question for the user>

**Next action:** apply | deviate-with-reason | ask
````

## Continuation

A non-conforming surface is a `DECISIONS.md` candidate, not a silent exception. If the
chain makes the surface conform, no ADR is needed; if it intentionally deviates, run
`loop record decision` with the reason.
