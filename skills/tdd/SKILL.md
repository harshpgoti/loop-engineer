---
name: tdd
description: "Test-first discipline and the bar a test must clear: which seam to test at, and the anti-patterns that make a green suite prove nothing."
metadata:
  origin: "Loop Engineer; adapted from pstack principle-test-behavior-not-implementation, tdd and create-formal-verification-skill (MIT, Lauren Tan)"
---

# Test-Driven Development

Inherits `docs/SKILL_CONTRACT.md`.

`AGENTS.md` #10 requires tests. This is the bar they have to clear.

The loop is red -> green: write the failing test, then only enough code to pass it. Everything
below is what makes the tests that loop produces worth keeping.

## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. the active task's acceptance criteria
3. the test runner configuration

## Loop

```text
READ acceptance -> WRITE failing test (RED) -> IMPLEMENT minimum passing change (GREEN) -> REFACTOR -> COMMIT checkpoints
```

### Test behaviour, through the interface

A good test reads like a specification. `user can checkout with valid cart` names a capability
and survives any refactor that keeps it true, because it does not know how the code is
arranged.

```python
def test_user_can_checkout_with_valid_cart():
    cart = create_cart(); cart.add(product)
    assert checkout(cart, payment_method).status == "confirmed"
```

Verify through the interface, never around it. Asserting on a database row after calling
`create_user` tests the storage layout; asserting that `get_user` returns the name tests the
capability.

### Seams, agreed before the test is written

A **seam** is the public boundary a test observes from. Tests live at seams, never against
internals. `skills/codebase-design/SKILL.md` holds the vocabulary.

Name the seams a task will be tested at, and confirm them, **before writing any test**. You
cannot test everything; agreeing the seams up front is how the effort lands on critical paths
and complex logic rather than on every edge case. Record them in the task's plan, so review
checks the tests that were agreed rather than the tests that happened.

Prefer an existing seam to a new one, and the highest one that reaches the behaviour. The
fewer seams a codebase has, the better.

### The two-edit test

Judge every test, new or existing, by two imagined edits. **Break the behaviour** (a wrong
value, a skipped or doubled effect): the test must fail. **Change only the internals**,
every observable result kept: the test must pass. A test that survives the first proves
nothing; one that fails the second is pinned to the implementation.

Four common ways a test fails one edit or the other:

1. It asserts on data the test built itself.
2. It asserts that an internal helper was called. What an external service receives is
   behaviour; a call to your own helper is not.
3. It claims "this never happens" with no paired case where it does happen.
4. It asserts the error message instead of the error type callers branch on.

An existing test that fails either edit is a finding for review, never edited to reach
green (`AGENTS.md` #10).

### Three anti-patterns

**Implementation-coupled** - mocks internal collaborators, tests private methods, asserts call
counts, or verifies through a side channel. The tell: the test breaks when you refactor and
the behaviour has not changed.

**Tautological** - the expected value is computed the way the code computes it, so the test
passes by construction and can never disagree with the code. The most common failure in
generated tests:

```python
expected = sum(i.price for i in items)      # recomputes the implementation
assert calculate_total(items) == expected   # proves nothing

assert calculate_total([{"price": 10}, {"price": 5}]) == 15   # an independent fact
```

Expected values come from an independent source: a known-good literal, a worked example, the
acceptance criterion. Not from the code under test.

**Horizontal slicing** - all the tests first, then all the implementation. Bulk tests verify
imagined behaviour, commit to a structure before the implementation is understood, and go
insensitive to real change. Work vertically: one test, one implementation, repeat, each cycle
responding to what the last one taught you.

### Mocking

Mock at system boundaries only: external APIs, time, randomness, sometimes the filesystem or
the database - prefer a test database. Never mock your own modules or internal collaborators.

Make boundaries mockable by injecting them, and by giving each external operation its own
function rather than one generic fetcher with conditional logic inside it. One shape per mock,
no branching in test setup.

### When an example test is the wrong tool

- **A failing test is impractical** (production-only state, a heavy harness for a small
  fix): use the closest executable regression check - a script, a CLI run on a fixture, a
  browser check - and say why. No new test beats a bad one.
- **An invariant** (never negative, round-trips, idempotent) gets a property-based test:
  generated inputs on the real code, not a hand model of it. State its bounds, show it
  failing on a broken variant, and never weaken the property until it passes.

### Rules of the loop

1. Red before green. The failing test first, then the minimum code that passes it.
2. One slice at a time. One seam, one test, one implementation per cycle.
3. Refactoring is not part of this loop. It belongs to review - `skills/code-reviewer/SKILL.md`.
4. Do not anticipate the next test. Speculative generality is a review finding.

### Reaching for a real bug

A test that reproduces a reported bug is the feedback loop from
`skills/diagnose-loop/SKILL.md`, and it must go **red on that bug** before the fix lands. A
regression test written after a green fix, never seen failing, is evidence of nothing.

## Output

- Failing test (with the spec it covers)
- Minimum implementation
- Refactor notes
- Test commit (RED) and fix commit (GREEN) and refactor commit (REFACTOR) identifiers
- Coverage delta
- Findings: existing tests that fail the two-edit test, left unchanged

## Continuation

The TDD discipline is the bar `AGENTS.md` #10 is measured against. A task
without a TDD-grade test is not done.
