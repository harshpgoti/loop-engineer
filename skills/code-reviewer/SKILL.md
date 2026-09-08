---
name: code-reviewer
description: "Review changed code on two separate axes - Spec (did it do what the task asked?) and Standards (is it built the way this repo builds things?)."
---

# Code Reviewer

Inherits `docs/SKILL_CONTRACT.md`.

Two axes, reported separately. **Spec** - does the change do what the task asked for?
**Standards** - is it built the way this repo builds things?

A change can pass one and fail the other: code that follows every convention while
implementing the wrong thing, or code that does exactly what was asked while breaking
the codebase's conventions. Report them under separate headings and never merge or
re-rank across them - one axis masking the other is what the separation prevents.

The builder does not approve its own work (`AGENTS.md`). Run this as a separate pass
with the diff in front of you, not as a self-assessment from memory of what you intended.

## Required Reads

| Axis | Source of truth |
|------|-----------------|
| both | the diff or changed files, and the test output |
| Spec | the active task in `plan/BUILD_CONTEXT.md` - its `acceptance` list **is** the spec |
| Spec | the active feature's `spec.md`, when one exists; `GATES.yml` for the gate behind it |
| Standards | `CONTEXT.md` - the repo's vocabulary and conventions (`loop glossary`) |
| Standards | `DECISIONS.md` - decisions in the area being changed |
| Standards | `skills/codebase-design/SKILL.md` (seams), `skills/tdd/SKILL.md` (test bar) |

## Loop

```text
READ the diff + the task's acceptance -> READ CONTEXT.md + DECISIONS.md
  -> EMIT Spec findings + Standards findings, kept separate
```

**Spec axis.** Quote the criterion for each finding: *missing or partial* (asked for,
not there), *scope creep* (behaviour nobody asked for - speculative generality counts),
*wrong* (looks implemented, does not satisfy). Then: does the change satisfy its gate,
or does the gate need to move?

**Standards axis.** Whatever `CONTEXT.md` and `DECISIONS.md` document comes first - **a
documented repo standard always wins**, and suppresses any baseline flag it contradicts.
Skip anything tooling already enforces. Then the harness rules that need no repo
documentation: tests exist, are meaningful, and clear the `tdd` bar (#10); secrets and
sensitive data protected (#6); tenant queries server-scoped and tested (#7); minimal
diff, no drive-by refactors (#9); idempotent workflows, audited transitions (#8).

### Smell baseline

The 12-smell matrix - what each is, its fix, and the default to rule out before
reporting it - is `skills/code-reviewer/smells.md`. Read it when a Standards finding
is forming; a run whose findings are all Spec never needs it. Shallowness is worth
naming when you see it: an interface nearly as complex as what it hides.

### Pre-report gate

Every HIGH or CRITICAL clears all four questions or drops to LOW and leaves the
actionable set:

1. Can I cite the exact lines in the diff, with surrounding context?
2. Can I name the user-visible failure - what breaks, for whom, in what scenario?
3. Does the rule still apply to the **current** codebase, not a stale mental model?
4. Is the severity defensible - would I still ship if this were the only thing wrong?

A clean review is a valid review. Manufacturing findings to justify the call is the
failure this gate prevents.

## Output

`plan/CODE_REVIEW.md`, two sections, findings worst-first within each:

```text
## Spec
  <criterion quoted> - missing / partial / wrong / not asked for
  <what is actually there>
  <suggested fix>

## Standards
  <severity> <file:symbol> - <the standard cited, or the smell named>
  <suggested fix>
```

Close with one line per axis: how many findings, and the worst. **Never pick a single
winner across the axes.** No findings on an axis? Say so, and name the residual risk or
test gap that remains anyway.

## Failure modes

Read-only; rollback N/A. A failing review is a Stop Condition - the chain halts until
the user resolves. A passing review is one axis with no findings, and a clean run is a
valid result: do not manufacture findings to look thorough.

## Related Skills

A finding often has a sharper follow-up pass. Load the named skill; do not re-derive its
rules here.

| Signal in the diff | Follow-up |
|---|---|
| Complexity, dead branches, unclear names worth a behavior-preserving pass | `code-simplifier` |
| Comments inaccurate, stale, or low-value | `comment-analyzer` |
| An algorithmic or Web Vitals regression the smell table only hints at | `performance-optimizer` |
| Unused exports or dependencies left behind | `refactor-cleaner` |
| A type that fails to express or enforce its invariant | `type-design-analyzer` |
| Tests present but assertions trivial or isolation missing | `pr-test-analyzer` |

Verdict wording: `docs/shared/approval-criteria.md`.
