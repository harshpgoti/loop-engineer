---
name: refactor-cleaner
description: "Hunt dead code with knip / depcheck / ts-prune - unused exports, dependencies, unreachable branches - classified SAFE / CAREFUL / RISKY and removed one batch per commit."
---

# Refactor Cleaner

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for removing dead code. The skill
uses static analysis (knip, depcheck, ts-prune) to find unused
exports, unused dependencies, and unreachable branches, then
classifies each finding and removes one category at a time.

## When to use

- A feature lands; the diff added a new export, but old exports
  may be unused.
- A periodic maintenance signal: monthly, find the dead code that
  has accumulated.
- A test fails; the test references a now-removed export.
- A bundle size alert fires; the cause is likely an unused
  dependency.

### When not to use

| Instead of this skill | Use |
|---|---|
| A code review | `code-reviewer` |
| A type design review | `type-design-analyzer` |
| A behavior-changing refactor | `code-simplifier` |
| A full rewrite | `/plan-loop` then `/develop-product` |
## The Three Categories

| Category | Tool | Severity |
|---|---|---|
| **Unused exports** | `knip` (TS/JS), `vulture` (Python), `unused` (Go) | SAFE |
| **Unused dependencies** | `depcheck` (Node), `pip-check-reqs` (Python), `go mod tidy` (Go) | CAREFUL |
| **Unreachable code** | static analysis + coverage report | RISKY |

The categories are removed in order. Unused exports are safe to
delete; unused dependencies need a package.json update; unreachable
code needs a test that proves it is unreachable before deletion.

## Validation

- **The test suite passes** after each removal.
- **The static analysis tool reports zero** for the removed
  category (a re-run is the proof).
- **The build size drops** by the expected amount.
- **The package manager agrees** with the change (lock file
  updated, no orphan deps).

## Output

A report listing each finding with:

- The file and line.
- The category (unused export / unused dep / unreachable).
- The severity (SAFE / CAREFUL / RISKY).
- The proposed change (delete / uninstall / comment-out).
- The test that proves the change is safe.

A list of findings, each with the file, line, category, severity, and
proposed change. After each category is removed, the re-run of the
static analysis tool reports zero for that category.
## Failure modes

### Anti-patterns

- **A cleaner that deletes tests.** Tests are not dead code. A
  failing test after a cleanup is a sign the cleanup removed a
  feature; restore the test, then restore the feature.
- **A cleaner that hides a bug.** Dead code is sometimes
  load-bearing — a comment that says "this branch is unreachable"
  is a hint that the type checker is wrong. Read before deleting.
- **A cleaner that does not run the test suite.** A removal
  without a test is a guess; the test is the only proof.
- **A cleaner that deletes category at a time.** Mixing
  categories hides the effect; per-category commits expose the
  cause.

### Stop conditions and rollback

## Approval Criteria (E5)

- **Approve** — the test suite passes after each category; the
  static analysis tool reports zero for the removed category; the
  build size drops as expected.
- **Warning** — the test suite passes but a category was removed
  without a re-run of the static analysis; suggest a follow-up.
- **Block** — a test fails, the build size does not drop, or the
  static analysis tool still reports findings.

## Related Skills

- `code-simplifier` - the behavior-preserving refactorer.
- `type-design-analyzer` - the type design reviewer.
- `codebase-design` - the seam vocabulary the cleaner respects.
- `tdd` - the test bar the cleaner must clear.

### When to stop

- A test fails; revert immediately.
- A category has no clear before/after evidence; defer the
  removal.
- The user marks a file as "do not touch"; respect the marker.
- The cleaner is producing more findings than it can fix; pause
  and triage.

### Rollback path

- **A single-category rollback** is `git revert <sha>`; the
  per-category commits make this a one-command operation.
- **A multi-category rollback** is `git revert <first>..<last>` to
  undo the whole cleanup.
- **A cleanup that hid a bug** is rolled back fully, then the bug
  is fixed in a separate commit with a regression test.

## Required Reads

1. `AGENTS.md`
2. the active workspace's source tree
3. the project's static analysis tool (knip, depcheck, ts-prune, etc.)

## Loop

```text
RUN the static analysis tool -> CLASSIFY each finding (SAFE / CAREFUL / RISKY) -> REMOVE one category at a time -> RE-RUN the tool -> RE-RUN the test suite
```

1. **Run the static analysis tool** for the project's language.
2. **Classify each finding** as SAFE / CAREFUL / RISKY.
3. **Remove one category at a time.** Mixing categories hides the
   effect; per-category commits expose the cause.
4. **Run the test suite** after each category. If a test fails, the
   removal was wrong; revert and try again.
5. **Commit per category** with a message that names the tool
   (`chore(deps): prune via depcheck` not `chore: cleanup`).
## Continuation

The chain halts on any test failure. The next `/code-reviewer` or
`/qa-evaluator` run verifies the cleanup.
