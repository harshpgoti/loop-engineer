---
name: living-docs-governance
description: "Detect drift between documentation (CLAUDE.md, ADRs, READMEs, API specs, runbooks) and the code it describes. Use when docs feel stale or an audit flags drift."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack maintain-verification-skill and maintain-formal-verification-skill (MIT, Lauren Tan)"
---

# Living Docs Governance

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic loop that detects documentation drift and surfaces a
doubt or a task to fix it. The skill does not auto-fix docs; it makes the
drift visible so a human (or a `/docs` pass) can act on it.

- docs scanned: <n>
- findings: <n>
- high: <n> | medium: <n> | low: <n>

## When to use

- After a feature ships and the docs may have gone stale.
- During `/prod-gap` as a companion pass.
- When a reviewer flags that a doc no longer matches the code.
- As a scheduled cadence (recommended: end of every release, before the
  release-check passes).
- To tune `AGENTS.md` or `CONTEXT.md` against what agents actually used: `loop probe`
  reports instruction lines no traced session touched, and folders agents read file by
  file with no context line naming them.
- A contract test, golden case or eval suite has drifted: `skills/living-docs-governance/verification-drift.md`.

### When not to use

| Instead of this skill | Use |
|---|---|
| Updating a single doc | `/docs` |
| A first-time onboarding | `codebase-onboarding` |
| A code-only audit | `code-reviewer` + `qa-validation` |
| An ADR lifecycle | `/adr` |

## Failure modes

### Anti-patterns

- **Auto-fixing docs without a human review.** The chain's "fix" may be wrong
  (the doc may be the source of truth, the code may have a bug). Drift is a
  finding, not a fix.
- **Drift detection that requires an LLM.** A check that needs a model is a
  check that hallucinates. Keep the checks deterministic.
- **Ignoring low-severity drift.** Low-severity drift is high-severity drift
  one release later. Track everything; prioritise by severity.
- **Tracking drift without fixing it.** The drift report is a task list. The
  tasks must close before the next release. A drift report that never closes
  is a backlog of lies.
- **Documenting the doc checks in the doc.** A "Documentation" doc that explains
  how to keep docs in sync is a smell; the checks themselves are the
  documentation.
## Related Skills

`docs` - the writer; this skill is the auditor; `codebase-onboarding` - generates docs; this skill keeps them honest; `prod-gap` - the parent that triggers this skill at release time; `release-check` - blocks release on unresolved drift (configurable).

## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. `CLAUDE.md`, `AGENTS.md`, `docs/adr/*.md`, `docs/*.md`, `README.md`,
   `docs/CONTRIBUTING.md`, `docs/api/*.md`, `docs/runbook/*.md`

## Loop

```text
DISCOVER DOC SURFACE -> RUN DETERMINISTIC CHECKS -> EMIT DRIFT REPORT -> FILE TASKS OR DOUBTS
```

### Drift Categories

| Category | Detection | Severity |
|---|---|---|
| **Outdated command or path** | doc references a command/path that does not exist in the repo | high |
| **Stale API shape** | doc lists a parameter or status code that the code does not return | high |
| **Wrong version pin** | doc names a version that is no longer the project's version | medium |
| **Drifted `CLAUDE.md`** | `CLAUDE.md` says X; the code does X+1 | medium |
| **Missing section** | a new code path has no corresponding doc section | low |
| **Dead link** | doc links to a URL or path that 404s | low |
| **Stale generated table** | a generated table (commands, paths, env vars) does not match the source | high |

### Detection Mechanism

For each drift category, a deterministic check:

- **Outdated command/path** - run the command; check exit code; verify the path exists.
- **Stale API shape** - read the API spec; cross-check against the route file's actual
  response. Diff the parameter list, the status codes, the response envelope.
- **Wrong version pin** - parse the version from the doc; parse the version from
  the manifest; diff.
- **Drifted `CLAUDE.md`** - read the rule; check the rule against the code's
  actual behaviour. Diff the named file paths, the named commands, the named
  env vars.
- **Missing section** - for every new public function/class/route, check
  whether the corresponding doc section exists.
- **Dead link** - HEAD-request every URL in the doc; record non-2xx.
- **Stale generated table** - regenerate the table; diff against the doc.

A check that requires an LLM (semantic drift, "is this paragraph still true?")
is **not** in scope for this skill. The deterministic checks are. The LLM
check is `/docs` with a follow-up doubt.

### 1. Discover doc surface

Walk the repo for: `CLAUDE.md`, `AGENTS.md`, `docs/adr/*.md`, `docs/*.md`,
`README.md`, `docs/CONTRIBUTING.md`, `docs/api/*.md`, `docs/runbook/*.md`,
generated tables.

### 2. Run the deterministic checks

For each doc on the surface, run the category checks that apply. Each check
produces a `Finding`:

```json
{
  "doc": "docs/api/users.md",
  "line": 42,
  "category": "stale-api-shape",
  "severity": "high",
  "expected": "GET /users returns 200 with { data: [...] }",
  "actual": "GET /users returns 200 with { items: [...] } (route file: src/routes/users.ts:12)",
  "remediation": "Update the example response in docs/api/users.md to match { items: [...] }"
}
```

Findings are sorted by severity, then by doc.

### 3. Emit drift report

```markdown
# Living-docs drift report

## Findings
- [high] docs/api/users.md:42 - the response envelope changed; update the example.
- [medium] CLAUDE.md:18 - the named env var is now FOO_V2; rename.

## Tasks
- (T-N) Fix docs/api/users.md envelope drift.
- (T-N+1) Update CLAUDE.md env var names.
```

The tasks land in `TASKS.yml` if a `/plan-loop` or `/develop-product` is active;
otherwise they are surfaced as doubts in `DOUBTS.md`.

### 4. Track over time

Drift reports accumulate under `plan/DOCS_DRIFT/` (one file per scan) so
trends are visible. A doc that drifts every release is a doc that needs
regeneration, not a doc that needs more manual editing.

## Output

- `plan/DOCS_DRIFT/<timestamp>.md` (the report)
- High-severity findings filed as tasks in `TASKS.yml` (if a `/plan-loop` or
  `/develop-product` is active) or as doubts in `DOUBTS.md`.

## Continuation

The drift report is a task list. The tasks must close before the next release.
A drift report that never closes is a backlog of lies.
