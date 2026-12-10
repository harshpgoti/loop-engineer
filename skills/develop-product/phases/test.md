# Phase: Test

> Loaded by `skills/develop-product/SKILL.md` when `BUILD PHASE: test` - a QA task, or a
> built task with no green run for the current source. Load only this file.

## Purpose

Make the acceptance criteria in `plan/BUILD_CONTEXT.md` verifiable, run them, and
leave a recorded result.

## Read First

1. `plan/BUILD_CONTEXT.md` - the task's `acceptance` list is the specification
2. `skills/qa-validation/SKILL.md`
3. `skills/tdd/SKILL.md` - the bar a test has to clear to count
4. `docs/TEST_PLAN.md`, `docs/ACCEPTANCE_CRITERIA.md` when they exist

## Process

1. **Test the acceptance criteria, not the implementation.** Each line under
   `acceptance:` maps to at least one test, observed from the seam the plan named, and
   the test names the line's id (`AC-2`) in its name or a comment.
2. **A test that cannot fail proves nothing.** Expected values come from the criterion
   or a known-good literal - never recomputed the way the code computes them.
3. **Run what exists first:** `loop tests impacted`, then `loop test`. A failing
   existing test outranks writing a new one.
4. **Required checks, as the workspace configures them:** lint and typecheck; unit and
   integration tests; migration tests; an end-to-end smoke for a user-visible flow;
   secret scan and dependency audit; no sensitive data in logs; tenant isolation where
   data is tenant-owned. `skills/dev-tooling/SKILL.md` wires the commands. A change on
   a user-visible hot path carries its p99 budget and a before/after profile
   (`skills/latency-critical-systems/SKILL.md`).
5. **Where a mutation tool is configured**, run `loop mutation`. A suite that kills no
   mutants is a finding, whatever its coverage.
6. **Record the real result.** `loop test` writes it to the verification ledger. A
   suite that could not run is recorded with `loop verify done <task> --waiver "<why>"`
   - never reported as passing.
7. **Fix or file.** Red with a technical cause: fix the code here. Red with a cause
   the diff does not explain: `skills/diagnose-loop/SKILL.md`, building the loop that
   goes red before forming a theory. Red that needs a product decision:
   `loop doubts add`, marked blocking, naming what it holds up.

Never edit an existing test to turn it green. When the request changes the behaviour a
test checks, or the test is genuinely wrong, add it to the task's `files:`, update it in
the same change, and list it in the report with why (`AGENTS.md` #10) - no separate
approval.

## Continue automatically

- **Green and recorded** -> recompute; `converge` follows. Do not stop to report a pass.
- **Red, and the fix needs a product decision** -> Stop Condition. Name the failure and
  the decision required.

## Output

Suites run with their record ids and real results, tests added, failures fixed, and
anything filed as a doubt.
