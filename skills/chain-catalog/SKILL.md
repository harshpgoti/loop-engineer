---
name: chain-catalog
description: Render the full chain surface (skills, commands, roles, capabilities, profiles, harnesses) as a single Markdown catalog page. Use to onboard a maintainer, to evaluate a contribution, or to discover what's available without grepping the repo.
---

# Chain Catalog

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic skill that renders the chain's surface as one
Markdown page. The page is a single source of truth for "what does the
chain contain right now?" — useful for onboarding, for review, and for
discovery.

## When to use

- A new maintainer is onboarding; show them the chain as a page, not
  as 90 files to open.
- A contribution is being evaluated; the catalog surfaces where the
  new skill/command/role fits.
- A discovery question: "do we have a skill for X?" — the catalog
  answers it in one grep.
- A release-readiness review: the catalog is the diff against the
  previous release.

## When NOT to use

| Instead of this skill | Use |
|---|---|
| A per-skill or per-role discovery | `/skill-list` or `/roles` |
| A specific skill's body | read `skills/<name>/SKILL.md` |
| A benchmark of the chain's state over time | `/chain-bench` |

## Workflow

### 1. Generate the catalog

```bash
python scripts/chain_catalog.py --root <le-app>
```

The script walks `manifests/`, `skills/`, `commands/`, and `harnesses/`
and emits a single Markdown page with these sections:

- **Capabilities** — id, context cost, summary.
- **Skills** — name, class, owning capabilities, one-line summary.
- **Commands** — name, owning capabilities, one-line summary.
- **Roles** — id, class, model, `may_mutate`, skills, hand-off targets,
  independence boundaries.
- **Install Profiles** — id, summary, capabilities, context budget.
- **Harnesses** — id, trust level, invocation.

### 2. Save the catalog under `docs/CHAIN_CATALOG.md`

A generated file under `docs/` is the canonical reference. Update
the catalog after every round (the script is part of the post-round
checklist).

### 3. Diff against the previous catalog

Two consecutive catalogs, side by side, answer "what changed in
this round?" in a way that AGENTS.md's table cannot.

## Output

A single Markdown file with the six sections. The output is
deterministic: same input, same output. The script is safe to run
in CI.

## Anti-Patterns

- **A catalog that grows every round.** The chain is at 90 skills;
  adding 10 more per round is unsustainable. The catalog is the
  pressure to consolidate.
- **A catalog that hides the activation paths.** `/skill-list`
  shows activation paths; the catalog summarises. The summary must
  not hide the data.
- **A catalog that is auto-generated without review.** A generated
  catalog that lists dead skills is a maintenance lie. The catalog
  is a snapshot; the maintainer reviews it before publishing.
- **A catalog that drifts from the manifests.** The script reads
  the manifests; if the manifests are wrong, the catalog is wrong.
  The catalog is a mirror, not a source.

## Related Skills

- `agent-sort` - the DAILY vs LIBRARY classification; the catalog
  shows the totals that classification should reduce.
- `chain-bench` - the chain's own state benchmark; the catalog
  shows what the benchmark measures.
- `skill-list`, `roles` - the per-section discoveries; the catalog
  is the single-page union of both.

## How To Interpret

If the user says `/chain-catalog`, `catalog the chain`, `render the full surface`,
`what's in the chain`, or asks for a single-page overview of everything, execute
this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/chain-catalog/SKILL.md`
3. `scripts/chain_catalog.py`

## Loop

```text
READ manifests + skills + commands + roles + harnesses -> EMIT single-page catalog (Markdown by default; --json for tooling)
```

## Script

```bash
python scripts/chain_catalog.py --root <le-app>            # Markdown
python scripts/chain_catalog.py --root <le-app> --json    # JSON
python scripts/chain_catalog.py --root <le-app> --out docs/CHAIN_CATALOG.md
```

<!-- merged from the /chain-catalog command -->

### Output (invocation)

A single Markdown page with six sections: Capabilities, Skills, Commands,
Roles, Install Profiles, Harnesses. The output is deterministic and safe
to commit.

## Continuation

Save the output under `docs/CHAIN_CATALOG.md` at the end of each round.
Diff consecutive catalogs. A growing skill count is expected; growing
duplicate activation paths is a sign of drift.
