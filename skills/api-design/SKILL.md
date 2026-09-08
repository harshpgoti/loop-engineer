---
name: api-design
description: "REST/HTTP conventions: resource naming, method semantics, status codes, error envelopes, rate-limit headers, pagination, versioning. Use when designing, reviewing, or migrating an API surface."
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
  no product reason. Pick one; record the choice in `DECISIONS.md`.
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
3. `DECISIONS.md` (any recorded deviation from conventions)
4. `codebase-design` if the surface is part of a product

## Loop

```text
READ EXISTING SURFACE -> CHECK DEVIATIONS FROM DECISIONS.MD -> APPLY CONVENTIONS -> WRITE API SPEC
```

The conventions themselves are `skills/api-design/conventions.md` - read that file when applying or reviewing a surface.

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
chain makes the surface conform, no ADR is needed; if it intentionally deviates, write
a one-line `DECISIONS.md` entry citing the reason.
