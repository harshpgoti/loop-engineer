---
name: error-handling
description: "Cross-stack conventions for turning internal exceptions into the API error envelope: typed errors, validation mapping, no stack traces to users."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from gbrain mcp-access and webhook-transforms (MIT, Garry Tan)"
---

# Error Handling

Inherits `docs/SKILL_CONTRACT.md`.

How a server turns an internal failure into the public response envelope defined in
`api-design`. The rules apply regardless of language or framework; the implementation
details are stack-specific (recorded in `codebase-design`).

## Failure modes

### Anti-patterns

- **Empty catch blocks.** Swallowed exceptions are silent failures. Either re-throw
  as a typed error or log and recover with a deliberate, documented decision.
- **`catch (Exception)` and a generic 500 without logging.** A 500 the user sees and
  the server forgets is the worst possible outcome: visible to the user, invisible to
  the team.
- **Returning `null` for a failed read.** A `null` is ambiguous: did the resource not
  exist, did the caller lack permission, or did the system fail? Throw a typed error.
- **Using 200 with an `{"error": ...}` body.** The status code is the contract; 200
  with an error payload is a lie. See `api-design`.
- **Including the user's password in the error.** A validation message that says
  "password 'hunter2' is too short" is a credential leak. Say "password is too short."
- **Throwing the framework's default error class.** A `RuntimeException` or
  `Exception` thrown from a service reaches the boundary unchanged and gets
  generic-mapped to 500. The typed error is the contract.
- **Logging the full request body on every error.** A request body may contain
  PII, secrets, or large payloads. Log the structured fields; redact what is not
  necessary.
- **Mapping 404 and 403 to the same response.** A user with the wrong ID and a user
  without permission are not the same; record the choice (`loop record decision`) if they
  are intentionally collapsed.
- **Stack traces in production.** The stack trace is the developer's debug tool; it
  is the attacker's roadmap. Stack traces live in the logs.
- **Retrying a mutation blind.** A timeout or dropped connection after a write was sent
  means the outcome is unknown, not failed. Read the resource, or look up the idempotency
  key, before retrying; an idempotency key or a version check (`If-Match`) keeps a retry
  from applying twice.
- **Treating a failed list as an empty list.** A list call that errored is an error, not
  `[]`. A caller that collapses the two reports "nothing to do", re-creates what exists, or
  deletes what it could not see.

## Related Skills

`api-design` - the response envelope this skill shapes; `security-compliance` - what must not be in the error body; `data-engineering` - the storage layer's error types and their typed mapping; `qa-validation` - golden cases for each error class; `codebase-design` - the seam where internal exceptions cross the boundary.

## Required Reads

1. `AGENTS.md`
2. `skills/api-design/SKILL.md` (the envelope shape)
3. `skills/security-compliance/SKILL.md` (what must not be in the body)
4. `plan/main_plan.md` and `codebase-design` (the codebase's existing error types)

## Loop

```text
READ EXISTING ERROR TYPES -> MAP TO ENVELOPE -> FLAG LEAKS -> WRITE ERROR CONTRACT
```

The conventions themselves are `skills/error-handling/conventions.md` - read that file when applying or reviewing a surface.

## Output

The error contract for the surface: the internal-exception to external-envelope mapping,
and any leak found, with severity.

````markdown
## Error Handling: <surface>

### Internal exception layer
- <typed error> -> maps to <status code>, <code>, <envelope fields>

### External response layer
- The envelope defined in `api-design`; no stack traces, no internal class names, no
  file paths, no query strings with credentials.

### Leaks
- <location>: <sensitive field exposed to the user>

### Open questions
- <question for the user>

**Next action:** apply | fix | ask
````

## Continuation

A new typed error is a contract change. Mirror it into the API spec, the error envelope
table, and the `qa-validation` golden cases (one per status code, one per `code`).
