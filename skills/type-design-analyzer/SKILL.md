---
name: type-design-analyzer
description: "Score type design on encapsulation, invariant expression, usefulness and enforcement, in review or before a public API change. Read-only."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack principle-type-system-discipline and typescript-best-practices (MIT, Lauren Tan)"
---

# Type Design Analyzer

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for scoring type design on four
axes. The skill is read-only: it produces a report, not edits. The
goal is to surface "do the types make illegal states harder or
impossible to represent?"

## When to use

- A code review is about to land a public API change; the types are
  the contract.
- A new module is being designed; the type signatures are the
  sketch.
- A periodic design-quality signal: monthly, score the top N
  types in the codebase.
- A bug was caused by an illegal state that was representable; this
  skill would have caught the type.

### When not to use

| Instead of this skill | Use |
|---|---|
| A code review | `code-reviewer` |
| A refactor | `code-simplifier` |
| A dead-code removal | `refactor-cleaner` |
| A performance fix | `performance-optimizer` |

## Output

```markdown
# Type Design Analysis: <TypeName>

A Markdown report with the four scores, the total, and a per-finding list
with file, line, axis, and one-line remediation.
## Scores
- Encapsulation: 2/3
- Invariant Expression: 1/3
- Usefulness: 3/3
- Enforcement: 1/3
- Total: 7/12 (acceptable)

## Findings
- Invariant Expression: the field `status` is a `string`; an enum
  would make the state machine explicit.
- Enforcement: the constructor accepts `Optional[Email]` but the
  type does not validate it; a `NewType` or a `__post_init__` would.

## Remediation
1. Add an `Email` NewType with a `validate` constructor.
2. Replace `status: str` with `status: Status` where `Status` is an
   enum.
```

### Validation

- The score is consistent: the same type scored twice produces the
  same score.
- The findings cite the file and line; the maintainer verifies
  before editing.
- The score is not a gate: a low score is a finding, not a stop
  condition. The maintainer decides whether to fix.

## Failure modes

### Anti-patterns

- **A scorer that scores on vibes.** "Looks fine" is not a score;
  cite the axis and the finding.
- **A scorer that is a gate.** A low score is a finding, not a
  stop condition. The maintainer decides.
- **A scorer that confuses the axes.** Encapsulation is not
  Invariant Expression; Usefulness is not Enforcement. Cite the
  axis.
- **A scorer that edits.** The skill is read-only. Edits are the
  maintainer's job; this skill produces the report.

### Stop conditions and rollback

The skill is read-only; rollback is N/A. The chain halts when:

- The type is too large to score in one pass.
- The user asks to stop.
- The score is inconsistent with a prior pass (a signal the skill
  needs more context).
## Approval Criteria (E5)

- **Approve** — the score is consistent, the findings cite the
  file and line, and the maintainer can act on each.
- **Warning** — the score is borderline (5-6); suggest a partial
  fix.
- **Block** — the score is low (0-4) and the type is on a public
  API; the type must be improved before the next release.

## Related Skills

`code-reviewer` - reads the diff for Spec/Standards smells; `code-simplifier`; `refactor-cleaner`; `architect` (role) - the role that owns this discipline.

## Required Reads

1. `AGENTS.md`
2. the type or interface under review
3. the type's callers

## Loop

```text
READ the type and its callers -> SCORE each of 4 axes (Encapsulation, Invariant Expression, Usefulness, Enforcement) -> EMIT a report with score, findings, and remediation
```

### The Four Axes

| Axis | Question | What to look for |
|---|---|---|
| **Encapsulation** | Are the fields private? Are the invariants enforced? | Public fields; getters that return mutable state; no constructor validation. |
| **Invariant Expression** | Do the types make the invariant obvious? | `string` for an enum, `int` for a state, `Optional[T]` for a required value; a union or enum handled with no exhaustiveness check (`never`, `assertNever`, an exhaustive `match`). |
| **Usefulness** | Do the operations do what the type is for? | A `User` type with no `login` method; a `Money` type with no `add`. |
| **Enforcement** | Are the types enforced at runtime? | Type assertions in the constructor; `NewType` for distinct types; branded types for IDs. Flag external data (JSON, env, rows, RPC payloads) used before a parse function returns the typed model, and a hand-written type parallel to a schema that owns the shape: derive or generate it (`contract-first`). |

Each axis is scored 0-3. The total is 0-12. A total of 0-4 is a finding
("the type does not earn its keep"); 5-8 is acceptable; 9-12 is
excellent. TypeScript remedies for each axis, with examples:
`skills/type-design-analyzer/typescript-patterns.md`.

1. **Identify the type** under review. A single class, struct, or
   interface.
2. **Read the type and its callers.** The callers reveal what the
   type must do.
3. **Score each axis** with one specific finding or "no finding."
4. **Emit the report** with the score, the findings, and a one-line
   remediation per finding.
## Continuation

The chain produces a report; the maintainer acts on the findings. A low
score is a finding, not a stop condition.
