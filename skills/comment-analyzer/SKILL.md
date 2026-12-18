---
name: comment-analyzer
description: "Classify each comment as Inaccurate, Stale, Incomplete, or Low-value. Read-only. Use for 'check the comments', in code review, or as a periodic doc-quality signal."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack no-comments and comment-sicko (MIT, Lauren Tan)"
---

# Comment Analyzer

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for verifying that comments in the
codebase are accurate, current, and worth their keep. The skill is
read-only: it produces a report, not edits.

- Total comments: <n>
- Inaccurate: <n>
- Stale: <n>
- Incomplete: <n>
- Low-value: <n>

## When to use

- A code review flags a suspect comment (the code changed but the
  comment did not).
- A documentation-quality audit runs as part of `/living-docs-governance`.
- A new maintainer joins; this skill surfaces comments that need
  attention before the next change.

### When not to use

| Instead of this skill | Use |
|---|---|
| A refactor | `code-simplifier`, `refactor-cleaner` |
| A code review | `code-reviewer` |
| A docs review | `living-docs-governance` |
| A type design review | `type-design-analyzer` |

## Failure modes

### Anti-patterns

- **A comment analyzer that edits.** The skill is read-only. Edits
  are the maintainer's job; this skill produces the report.
- **A comment analyzer that flags every TODO.** A comment that
  says `TODO: refactor` is a useful sign-post, not a finding. The
  Inaccurate/Stale/Incomplete buckets are the real findings.
- **A comment analyzer that ignores doc-strings.** Doc-strings are
  comments; they are in scope. A stale doc-string is a finding.
- **A comment analyzer that hides the maintainer.** A report that
  flags 200 comments is a report the maintainer cannot act on.
  Limit to high-severity findings; bucket the rest as suggestions.

### Stop conditions and rollback

The skill is read-only; rollback is N/A. The chain halts when:

- The walk exceeds a configured time limit.
- A file is too large to read in one pass.
- The user asks to stop.
## Approval Criteria (E5)

- **Approve** — the report is small, the findings are bucketed, and
  the maintainer can act on each.
- **Warning** — the report is large; suggest a partial fix (one
  bucket at a time).
- **Block** — the report contains Inaccurate comments that imply
  the code does not do what the comment says; the maintainer must
  reconcile before the next release.

## Related Skills

`code-reviewer` - reads the diff for Spec/Standards smells; `code-simplifier` - edits the code based on the report; `living-docs-governance` - the doc-side equivalent; the comment-analyzer is the in-code equivalent; `documentation-reviewer` (role) - the role that owns this discipline.

## Required Reads

1. `AGENTS.md`
2. the active workspace's source tree

## Loop

```text
WALK the source files -> CLASSIFY each comment into 4 buckets -> EMIT a Markdown report
```

### The Four Buckets

| Bucket | Meaning | Action |
|---|---|---|
| **Inaccurate** | The comment does not match what the code does. | Edit the comment to match the code, or edit the code to match the comment. |
| **Stale** | The comment was true at some point but the code has moved on. | Delete the comment, or update it. |
| **Incomplete** | The comment is true but partial; it omits a case the code handles. | Add the missing case. |
| **Low-value** | The comment is true but trivial; it restates the code's syntax. | Delete the comment. |

A comment that is in any of the first three buckets is a finding. A
comment in the fourth bucket is a suggestion, not a finding.

### Never flagged

These kinds stay, whatever bucket they would otherwise fall in:

- Legal and license headers.
- A behaviour forced by something we cannot change - an external
  dependency, platform, vendor or protocol - ideally with a link. A
  surprise in our own code does not qualify: it is a refactor target.
- Formatter and lint pragmas whose rule is style-only or known to
  misfire, such as `prettier-ignore`.
- Doc comments that define a public API contract.
- Issue, ticket or RFC links explaining a constraint the code cannot
  express.

When it is unclear whether a comment qualifies, it does not.

### Suppressions and workarounds

- **Suppressions** (`eslint-disable`, `@ts-ignore`, `@ts-expect-error`,
  `# noqa`, `# type: ignore`, `//nolint`): look up the rule each one
  silences. When that rule guards correctness or safety, the suppression
  is a finding naming the rule and the code it hides.
- **Workaround comments** ("hack", "temporary", "fine for now", a long
  justification) in our own code are refactor targets, not doc fixes:
  name the symbol and the reshape (rename, extract, a type) that makes
  the comment unnecessary, for `code-simplifier`. Never suggest a
  shorter wording of the same excuse.
- **Constraint comments** ("do not remove", "talk to X before
  changing"): check the claim against the code and its history first.
  One that holds is offered as its cheapest check - a type, assertion,
  test or lint - for `code-simplifier` to encode and report.

### 1. Walk the surface

The chain walks all `.py` / `.ts` / `.go` / `.java` / `.rs` / `.md`
files in the active workspace (configurable).

### 2. Classify each comment

For each comment outside the keep-list, the chain reads the
surrounding code, compares it to the comment, and records the bucket,
or `Suppression` / `Workaround` for the two kinds above.

### 3. Emit the report

```markdown
# Comment Analysis

## Findings
| File | Line | Comment (truncated) | Bucket | Suggestion |
|------|------|---------------------|--------|------------|
| ... |
```

## Output

A Markdown report with the four-bucket classification and a per-comment
list with file, line, comment snippet, bucket, and suggestion.

### Validation

- The classification is deterministic: the same input produces the
  same output. The chain is not asked to be clever.
- The findings cite the file and line; the maintainer verifies
  before editing.
- The report is read-only and plain, with no persona; the chain does
  not modify the code.

## Continuation

The chain produces a report; the maintainer acts on the findings and
decides on the suggestions.
