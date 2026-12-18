---
name: code-simplifier
description: "Behaviour-preserving refactor of complexity, dead branches and unclear names, after a feature lands or when review flags a complexity smell."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack principle-minimize-reader-load, principle-migrate-callers-then-delete-legacy-apis, principle-laziness-protocol, no-comments and poteto-mode refactoring (MIT, Lauren Tan)"
---

# Code Simplifier

Inherits `docs/SKILL_CONTRACT.md`.

A read-then-edit refactor discipline. The skill reads code,
identifies complexity that does not earn its keep, and proposes
minimal edits that preserve behavior. It does not change behavior,
rename public APIs, or rewrite tests. It is a maintenance
discipline, not a redesign.

## When to use

- A feature lands and tests pass; the diff is larger than
  necessary.
- An assurance review (`code-reviewer`, `qa-evaluator`) flags a
  complexity smell (Feature Envy, Shotgun Surgery, Long Method).
- A refactor is on the task list but the scope is unclear; this
  skill narrows the scope to "smaller, clearer, same behavior."
- A new maintainer joins; this skill makes the existing code easier
  to read before the next change.

### When not to use

| Instead of this skill | Use |
|---|---|
| A code review (read-only) | `code-reviewer` |
| Dead-code removal | `refactor-cleaner` |
| A type design review | `type-design-analyzer` |
| A performance fix | `performance-optimizer` |
| A full rewrite | `/plan-loop` then `/develop-product` |
## Output

A list of proposed edits, each with:

- The file and line range.
- The smell being addressed (Feature Envy / Long Method / etc.).
- The proposed change (one paragraph).
- The test that proves behavior is preserved.

### Validation

- **Tests pass** before and after each edit.
- **Public API** is unchanged (names, signatures, JSON shape).
- **Diff size** is small (one concern per commit; no drive-by
  refactors).
- **Cyclomatic complexity** drops or stays the same; never rises.
- **Coverage** is unchanged or rises.

## Failure modes

### Anti-patterns

- **A simplify that changes behavior.** Tests must pass before and
  after; a behavior change is a refactor, not a simplify.
- **A simplify that renames a public API.** Rename is a separate
  concern with its own migration; do not bury it in a simplify.
- **A simplify that hides a bug.** Dead code is sometimes
  load-bearing — a comment that says "this branch is unreachable"
  is a hint that the type checker is wrong. Read before deleting.
- **A simplify that the next maintainer cannot read.** Clarity is
  the goal; clever is the failure mode. A one-liner that needs
  three comments is not simpler.

### Stop conditions and rollback

Stop when a test fails after an edit, when an edit would change behaviour or a public
API, or when reader load does not drop. Rollback: revert that edit alone and re-run the
suite; earlier green edits stay. Recovery from a suite that is red before the first edit:
stop, because a simplify on a red baseline proves nothing, and hand it to `diagnose-loop`.

## Approval Criteria (E5)

- **Approve** — the test suite passes before and after each edit;
  the public API is unchanged; the diff is small and named.
- **Warning** — the edit is correct but renames a name others call.
  Internal-only (every caller is in this repo): migrate the callers and
  delete the old name in the same change, with no alias. External or
  published: deprecate it per `skills/api-design/SKILL.md`.
- **Block** — a test fails after the edit, the public API
  changed silently, or the simplify hides a bug.

## Related Skills

`code-reviewer` - reads the diff for Spec/Standards smells; `refactor-cleaner`; `type-design-analyzer`; `codebase-design`; `tdd` - the test bar the simplify must clear.

## Required Reads

1. `AGENTS.md`
2. the current diff or the file under review
3. the test runner configuration

## Loop

```text
READ the diff or the file -> IDENTIFY complexity that does not earn its keep -> PROPOSE minimal edits (tests before and after must pass) -> COMMIT per edit
```

1. **Read the diff or the file** under review. No edits until the
   read is complete.
2. **Measure reader load** on two axes and cut what does not earn
   its keep:
   - **Layers** between a question and its answer: inline wrappers
     with one caller, adapters with no second implementation, and
     pass-through methods (the deletion test, `codebase-design`).
   - **State** a reader must hold: returns over mutation; the
     narrowest scope (locals, then fields, then module state, then
     globals); derive a value instead of syncing two copies, and
     keep a decision made in several places behind one source of truth.

   The 30-second test: can a new reader answer "where does X come
   from?" and "what can change X?" in under 30 seconds? If not, cut a
   layer or a piece of state. Dead branches, nested ternaries and
   comments that restate the code are the usual first cuts.
3. **Propose minimal edits** that preserve behavior. Each edit must
   be testable: a passing test before the edit must still pass
   after.
4. **Run the test suite** after each edit. If a test fails, revert
   the edit; the skill is a discipline, not a free pass.
5. **Commit per edit** with a message that names the smell
   (`refactor: extract x` not `refactor: cleanup`).

Inside an explicit refactor task - pin, subtract, migrate callers,
prove equivalence, keep only what lowers reader load - follow
`skills/code-simplifier/refactor-protocol.md`.

## Continuation

The chain halts on any test failure; the user is the final reviewer for
public API renames. The next `/code-reviewer` or `/qa-evaluator` run
verifies the change.
