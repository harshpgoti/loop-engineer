---
name: qa-validation
description: "Run product QA: unit, integration and end-to-end tests, golden cases, schema and tenant-isolation checks, recorded in the verification ledger."
metadata:
  origin: "Loop Engineer; adapted from pstack principle-prove-it-works, benny reproduce-and-fix-issues and the visual-parity playbook (MIT, Lauren Tan) and gbrain testing (MIT, Garry Tan)"
---

# QA Validation

Inherits `docs/SKILL_CONTRACT.md`.

## Output

- Tests run
- Failures fixed
- Remaining failures
- Gate status for `G-QA-01`
- Structured findings, baseline delta, residual gaps, and exact artifact tested

A clean run is a valid result. A finding must clear the Pre-Report Gate
before it ships.
### Pre-Report Gate

`docs/shared/pre-report-gate.md` - the four questions every HIGH or CRITICAL
clears before it ships. Here, "cite it exactly" means **the exact failing assertion or behavior, with a stable command and artifact identity**.

## Failure modes

### Common false positives

Skip these unless the product code shows otherwise. Each is a pattern the LLM reviewer
will reach for by default; in this codebase or stage of work, it is almost always wrong.

- "Add a test for X" when X is exercised by an existing golden case in `evals/` or a property
  test in `tests/`. The test already exists; the reviewer missed it.
- "Coverage is at 78%, raise it to 90%" without naming which branch is uncovered and why
  that branch matters. Coverage targets are configuration, not findings.
- "Flaky test, quarantine" on a test that has passed on the last 50 CI executions. Quarantine
  requires evidence, not intuition.
- "Mock is too generous" when the alternative is a brittle assertion that couples tests to
  implementation. Generous mocks are a feature for behavior tests; tighten only the contract.
- "Test naming convention violated" when the convention is not enforced by tooling and the
  test name is descriptive. `test_user_can_reset_password` is fine.
- "Assertion missing" on a test that already asserts via `expect()` in a different shape
  (`assert` macro, custom helper, property check). Same evidence, different syntax.
- "Test runs in 1.2s, must be <500ms" when the test covers a critical contract that justifies
  the time. Speed is a goal; correctness is the gate.
- "Integration test missing for module X" when module X is pure-functional with no I/O. Pure
  modules are unit-tested; that is correct.
- "No assertion in the test" when the test's `expectThrows` or `expectNotThrows` form is the
  assertion. Behavior under failure is the test.
- "Test depends on network" when the test uses `MSW`/`nock`/`vi.mock` and the dependency is
  fully stubbed. The reviewer missed the stub.
- "Snapshot test brittle" when the snapshot is small, deterministic, and the only failing
  line is whitespace or locale. Classify it STALE (below); do not delete the test.
- "Add a happy-path test" when every existing test in this file is already happy-path and the
  reviewer is asking for the missing edge-case. Name the edge case, not the happy path.
## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. The task and its gate: `plan/BUILD_CONTEXT.md`, or `loop entry <ID>`
3. the product's test docs
4. `skills/safeguard/SKILL.md`

## Loop

```text
READ the task + its gate -> RUN the smallest deterministic checks first -> RUN integration/E2E -> EMIT findings
```

1. Read the task, its gate, and product test docs.
2. Run relevant checks for the changed area against the running artifact: run the feature,
   CLI or page and read the actual value. A compile, cached output, an mtime or a
   self-report is a proxy, not proof.
3. Add missing tests when behavior changes.
4. Do not mark work complete without validation.
5. Record failures and gaps: `loop write task` for the fix, `loop record handoff` for the state.
6. Bind results to the exact code/configuration under test; stale green output is not evidence.
7. Run the smallest deterministic checks first, then integration/E2E and expensive suites.
   E2E proof needs the running app: with no harness to drive it, route to `skills/app-driver/SKILL.md`.
8. For every failure, record expected/actual behavior, reproduction command, environment,
   artifact identity, its failure class (below), and whether the baseline already fails it.
9. Quarantine requires owner, reason, expiry, and a replacement signal; retrying until green is not validation.

### Failure classes

When a check fails, suspect the observation first - a stale build, the wrong environment,
a cached artifact, the wrong target - before the system. Then attribute it with `git log`
over the window: did the test change, or the code it tests?

| Class | Meaning | Action |
|---|---|---|
| REGRESSION | The code changed and the test broke | Name the commit |
| STALE | The test expects behaviour that changed on purpose | Report it with the commit; never auto-edit it to pass. A test the current request changes is updated with it and reported (`AGENTS.md` #10); otherwise ask which behaviour is intended |
| FLAKE | Timeout, provider or service noise | Retry once and record it |
| NEW | The test was just added | Check it is meant to fail yet |
| INFRA | The environment broke or was wiped | Restore it, rerun, record it |

Security-test failures always escalate. Never report "all clear" when a tier was skipped:
name the tier and why. A visual baseline follows the test rule (`AGENTS.md` #10): one the
current request changes on purpose is updated with it and reported, diff included; any other
nonzero image diff is a failure. Never update a baseline to make a diff pass.

### Required Checks

- Unit tests
- Integration tests
- API contract tests
- Database migration tests
- Frontend type/lint/test
- E2E smoke tests
- Golden cases and evals
- Tenant isolation tests
- No-sensitive-data-in-logs tests

## Continuation

Failures fixed in this run are recorded in `TASKS.yml` and the
surrounding tasks' `tasks.md`. Failures that need product decisions are
filed in `DOUBTS.md` and `HANDOFF.md` as Stop Conditions.
