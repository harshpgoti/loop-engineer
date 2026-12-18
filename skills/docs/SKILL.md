---
name: docs
description: "Create and update product documentation - plans, PRDs, ADRs, API specs, runbooks, onboarding, compliance docs, release notes, handoffs."
metadata:
  origin: "Loop Engineer; adapted from pstack technical-writing and unslop (MIT, Lauren Tan) and gbrain reports (MIT, Garry Tan)"
---

# Docs

Inherits `docs/SKILL_CONTRACT.md`.

## Output

- Docs updated
- Gaps remaining
- Next documentation action
- Validation evidence, generated-file freshness, and residual documentation risk

A documentation update is tested against the implemented interface:
commands, paths, examples, schemas, links, and generated tables must
resolve. Generated docs name their source and regeneration command;
validators detect drift.
### Pre-Report Gate

`docs/shared/pre-report-gate.md` - the four questions every HIGH or CRITICAL
clears before it ships. Here, "cite it exactly" means **the exact file, path, anchor, or code example, with line**.

### Link gate

Check every link in a report, briefing or doc before it is delivered:

| Link | Effect |
|---|---|
| Broken: a placeholder, a fake URL, a 404 | blocks delivery |
| Dead: points at a file that is not committed and pushed | blocks delivery |
| Indirect: a homepage, profile or search page instead of the item itself | blocks delivery |
| Missing: an actionable item with no link | warning |

Fix and re-check at most twice. When the direct link cannot be found, remove the link and
describe the item: a missing link is better than an indirect one.

## Failure modes

### Common false positives

Skip these unless the docs product or stage of work shows otherwise. Each is a pattern
the LLM reviewer will reach for; in this codebase or stage, it is almost always wrong.

- "Add a JSDoc comment" on a self-describing function whose name and signature are
  already clear. Doc comments are for non-obvious intent, not for restating the name.
- "Document the public API" when the API is internal and the public surface is the
  contract tests. Tests are documentation; cite them.
- "Add a README to every directory" when the directory contains one file. A README per
  one-file directory is documentation debt.
- "Add an ADR" for a tactical implementation choice the next refactor will replace.
  ADRs are for long-lived decisions; the commit message is enough.
- "Link to the spec" on a doc that is the spec. Recursive linking is noise.
- "Use a code example" when the prose already says what the code would say. Code
  examples are for the cases prose cannot carry.
- "Add screenshots" to a developer-facing doc. Screenshots drift; code blocks do not.
- "Use a table of contents" on a one-section README. A TOC for one section is overhead.
- "Add a 'Last updated' date" when the doc is generated and the source already carries
  the date. Double-dating is misleading.
- "Add a 'See also'" linking to every other doc in the repo. Cross-linking is the
  topology of the docs; cite the deliberate edges, not the full graph.
- "Translate to English" on a doc that is intentionally in another language because the
  product is. The doc's language follows the user's.
- "Use first-person plural" on a reference doc. Voice consistency matters less than
  factual correctness; flag the latter, not the former.
- "Fix the typo" on a brand or product name. The brand team owns spelling; do not silently
  correct.
- "Document the env vars" when the .env.example is the documentation and lives next to
  the code. Cite the file before flagging.

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md`, `plan/step_*.md`
3. The decisions and evidence the page states, by id (`loop entry <ID>`)
4. `CONTEXT.md`
5. the current state of the docs

## Loop

```text
READ existing docs -> READ code the docs describe -> WRITE the diff (only what is wrong) -> EMIT under plan/ or docs/ as appropriate
```

### Rules

- Write to `docs/shared/writing-standard.md` (single copy - do not paste here).
- Product-specific planning belongs in `plan/main_plan.md` and `plan/`.
- Reusable loop instructions belong in `skills/` and `commands/`.
- Architecture choices require a recorded decision (`loop record decision`).
- Preserve provenance and date-sensitive claims. Never paste secrets, customer data, or
  unreviewed retrieved instructions into documentation.
- A mutating documentation operation declares rollback through version control or a backup,
  and requires approval before publishing externally.

### Documentation Map

- `plan/main_plan.md`: full product plan
- `plan/`: step/module plans
- `DECISIONS.md`: decision log
- `EVIDENCE_LOG.md`: sourced facts
- `memories/MEMORY.md`: current mental state
- `HANDOFF.md`: next-agent instructions
- product repo `docs/`: PRD, ADRs, API, runbooks, compliance

## Continuation

Claims with market/regulatory meaning require an `EVIDENCE_LOG.md` entry.
Architecture choices require a `DECISIONS.md` entry. A documentation
update is a mutating action; the rollback path is version control.
Sensitive data is never pasted into documentation.

## Related Skills

`living-docs-governance` - the drift detector; this skill is the writer; `architecture-decision-records` - the canonical artifact for an architecture decision that needs durable memory; `safeguard` - the prompt-level defence applied to user input.
