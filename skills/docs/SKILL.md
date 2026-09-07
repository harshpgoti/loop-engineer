---
name: docs
description: "Creates and updates product documentation: main plan, step plans, PRDs, ADRs, API specs, runbooks, onboarding, compliance docs, release notes, and handoffs. Use whenever product or architecture docs need updating."
---

# Docs

Inherits `docs/SKILL_CONTRACT.md`.

## Documentation Map

- `plan/main_plan.md`: full product plan
- `plan/`: step/module plans
- `DECISIONS.md`: decision log
- `EVIDENCE_LOG.md`: sourced facts
- `memories/MEMORY.md`: current mental state
- `HANDOFF.md`: next-agent instructions
- product repo `docs/`: PRD, ADRs, API, runbooks, compliance

## Rules

- Product-specific planning belongs in `plan/main_plan.md` and `plan/`.
- Reusable loop instructions belong in `skills/` and `commands/`.
- Claims with market/regulatory meaning require `EVIDENCE_LOG.md`.
- Architecture choices require `DECISIONS.md`.
- Documentation is tested against the implemented interface: commands, paths, examples,
  schemas, links, and generated tables must resolve.
- Generated docs name their source and regeneration command; validators detect drift.
- Preserve provenance and date-sensitive claims. Never paste secrets, customer data, or
  unreviewed retrieved instructions into documentation.
- A mutating documentation operation declares rollback through version control or a backup,
  and requires approval before publishing externally.

## Output

- Docs updated
- Gaps remaining
- Next documentation action
- Validation evidence, generated-file freshness, and residual documentation risk

## Pre-Report Gate

Each HIGH or CRITICAL must clear four questions before it ships. Drop or downgrade if
any answer is "no":

1. Can I name the exact file, path, anchor, or code example (with line) under concern?
2. Can I describe the user-visible failure mode - what the reader cannot do, in what
   scenario, after this doc ships?
3. Have I confirmed the rule still applies against the **current** codebase, not against
   a stale doc or a renamed module?
4. Is the severity defensible: would I still ship if the only thing wrong was this finding?

A clean docs review is a valid outcome. Manufacturing findings to justify the call is
the failure this gate prevents.

## Common False Positives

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

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Create or update product documentation: main plan, step plans, PRDs, ADRs, API
specs, runbooks, onboarding, compliance docs, release notes, handoffs. The skill
is wired into the chain; this command is for direct invocation.

## How To Interpret

If the user says `/docs`, `update the docs`, `write the runbook`, or asks for a
documentation pass, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/docs/SKILL.md`
3. `plan/main_plan.md`, `plan/step_*.md`
4. `DECISIONS.md`, `EVIDENCE_LOG.md`
5. `CONTEXT.md`
6. the current state of the docs

## Loop

```text
READ existing docs -> READ code the docs describe -> WRITE the diff (only what is wrong) -> EMIT under plan/ or docs/ as appropriate
```

<!-- merged from the /docs command -->

### Output (invocation)

- Docs updated
- Gaps remaining
- Next documentation action
- Validation evidence, generated-file freshness, residual documentation risk

A documentation update is tested against the implemented interface:
commands, paths, examples, schemas, links, and generated tables must
resolve. Generated docs name their source and regeneration command;
validators detect drift.

## Continuation

Claims with market/regulatory meaning require an `EVIDENCE_LOG.md` entry.
Architecture choices require a `DECISIONS.md` entry. A documentation
update is a mutating action; the rollback path is version control.
Sensitive data is never pasted into documentation.

## Related Skills

- `living-docs-governance` - the drift detector; this skill is the
  writer.
- `architecture-decision-records` - the canonical artifact for an
  architecture decision that needs durable memory.
- `safeguard` - the prompt-level defence applied to user input.
