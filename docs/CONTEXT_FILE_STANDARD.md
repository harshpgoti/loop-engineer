# Context File Standard

How every `.md` file an agent reads is written: `AGENTS.md`, the tool adapters,
`skills/*/SKILL.md`, and `docs/`. The rules below are derived from published
measurements, not taste, and `scripts/skill_audit.py` enforces the mechanical ones.

## Why this exists

Four studies measured what context files actually do to an agent.

| Study | n | Result |
|---|---|---|
| *Evaluating AGENTS.md* (arXiv 2602.11988) | 4 agents, 300+ tasks | No significant success gain (-0.5% SWE-bench, -2% CTXbench). **Cost +20-23%**, p<0.001. **+2.45-3.92 steps** per instance. |
| *Agent READMEs* (arXiv 2511.12884) | 2,303 files, 1,925 repos | Median effective file **485 words**. One H1, **6-8 H2**, H3 for detail, H5+ absent. |
| *Context Engineering in OSS* (arXiv 2510.21413) | 466 projects | No established schema. AGENTS.md length variance 142 +/- 231 lines. |
| *Impact on Efficiency* (arXiv 2601.20404) | 124 PRs, 10 repos | **-28.6% runtime, -16.6% output tokens** when the file supplies repo organisation upfront. |

The last two disagree on sign, and the resolution is the whole standard:

> **A context file pays when it prevents search. It costs when it adds reading.**

2601.20404 measured files that stopped the agent exploring. 2602.11988 measured
files that gave the agent more to read without removing a lookup - and found
overviews "mostly redundant with existing documentation." Everything below follows
from telling those two cases apart.

## The four rules

### 1. Write only what the agent cannot discover

2602.11988's one positive finding: naming a non-obvious tool changed behaviour
decisively - `uv` was used **1.6 times per instance** when mentioned versus
**under 0.01** when not. Repo-specific tools: **2.5 times per instance**.

Its one negative finding: repository overviews did not help agents find files
faster.

So a line earns its place only if the agent could not have learned it by reading
the code. Conventions that contradict the language default, tools that are not
the obvious choice, invariants nothing in the repo states, a gate that exists for
a reason not visible in the diff - those. Directory listings, restated file
purposes, and "this project uses TypeScript" do not.

### 2. One fact, one place, and prefer the place already loaded

Duplication has three shapes, worst first.

**Within a file.** The expensive one, because the agent pays every time and there
is no upside. A skill that states its trigger in `description`, again under
`## When to use`, and a third time under `## How To Interpret` is billed for all
three. Collapse to one.

**Across files, universal.** If it applies to every skill, it goes in the
always-on layer (`AGENTS.md`), which loads once per session regardless. It is
then deleted from the skills - not linked from them. Zero copies and zero hops
beats one copy plus a hop.

**Across files, conditional.** Only here does a link win, and only above the size
gate in rule 3.

### 3. Size-gate every pointer

A `See <file>` pointer looks free and is not. Following it is a tool call plus
that file's whole word count - exactly the +2.45-3.92 steps 2602.11988 priced.

> **Inline when the target is under ~80 words and needed on most runs.
> Link when it is over ~200 words or read on a minority of runs.
> Between the two, inline the operative sentence and link the rest.**

Replacing a 60-word inline block with a pointer to a 1,100-word file is a
regression even though the diff shows a deletion. Count what the agent reads at
runtime, never what the file weighs on disk.

### 4. Budgets

Two budgets, because two things are being paid for.

**Always-on** - read every session, whatever the task. Every word is paid on every
run, so the numbers are 2511.12884's directly: 500 is its 485-word median rounded,
600 its "diminishing returns" line.

| File | Target | Hard ceiling |
|---|---|---|
| `AGENTS.md` | <= 700 words | 900 |
| Tool adapter (`CLAUDE.md`, ...) | <= 200 words | 300 |
| Frontmatter `description` | <= 25 words | 30 |

The `description` cap is the sharpest of these: all 128 sit in context on every
session before a single body loads, so each word is paid ~128 times over.

**On demand** - read once, by the run that needs it.

| File | Target | Hard ceiling |
|---|---|---|
| `SKILL.md` body | <= 800 words | 1,000, waived only with a stated reason |
| `docs/*.md` | <= 1,200 words | split beyond that |

These are *not* 2511.12884's numbers, and an earlier draft of this file wrongly made
them so. That study measured `CLAUDE.md` / `AGENTS.md` / `copilot-instructions.md` -
always-on files. It never measured skill files, and a budget for text read every
session does not transfer to text read once, by the one run that needs it.

Applied to skills, the borrowed 600 flagged two thirds of the corpus and its only
available fix was to split working procedures across sibling files - adding exactly
the hops rule 3 exists to prevent. A ceiling that makes rule 3 worse is the wrong
ceiling.

So these are anchored to what the corpus reaches once the duplication is gone: a
median of 750 words and a p75 of 895. 800/1,000 keeps pressure on the tail without
penalising a procedure that is honestly that long. It is also far tighter than the
20,000-byte (~3,000-word) ceiling `skill_audit.py` had been enforcing, which only
three skills ever hit.

The test for a long skill is not its length but whether the length prevents search.
A deploy sequence the agent would otherwise re-derive earns its words. A restated
trigger does not.

## Skill file shape

One H1. Three required H2, up to four optional. No H4 or deeper. The names are the
ones the corpus already used most - this is a convergence, not a rename.

```markdown
---
name: <slug>
description: <trigger + when. Imperative, <=25 words. This is the router - it decides
  whether the skill loads at all, so it states the trigger once, for good.>
---

# <Title>

Inherits `docs/SKILL_CONTRACT.md`.

<2-3 sentences: what this does, and what it deliberately does not do.>

## Required Reads          (required)
The files to read, most authoritative first. Never list the skill itself.

## Loop                    (required)
The procedure: a one-line pipeline, then numbered steps. The only place the steps
appear - no second pass under `## Workflow` or `## Required method`.

## Output                  (required)
The exact shape produced, once. One fenced example beats three sentences.

## When to use             (optional)
Reach-for conditions, plus a table of what to use instead. Omit when the
`description` already settles it - most skills can.

## Failure modes           (optional)
Anti-patterns, false positives, and the conditions that stop the run. Read-only
skills say "read-only; rollback N/A" and stop.

## Continuation            (optional)
The terminus: what state means done, and what the chain does next.

## Approval Criteria       (assurance skills only)
Approve / Warning / Block, with what each means *here*. Omit and inherit
`docs/shared/approval-criteria.md` when the generic wording says it better.
```

Sections outside that list do not get added without a reason that survives rule 1.

### Headings this replaces

| Was | Now |
|---|---|
| `How To Interpret`, `Invocation`, `When to Activate`, `Purpose` | frontmatter `description` - **banned as headings** |
| `Workflow`, `Required method`, `Process` | `Loop` |
| `Read First` | `Required Reads` |
| `Anti-Patterns`, `Common False Positives`, `Stop Conditions`, `Stop Conditions and Rollback` | `Failure modes` |
| `Prompt Defense Baseline` | `AGENTS.md` (universal - deleted from skills) |
| `Summary` | the prose under the H1 |

`How To Interpret` and `Invocation` are banned rather than merged: both restated
the frontmatter `description`, which is already in context on every session. They
existed because `scripts/command_audit.py` required them - the audit now rejects
them instead.

## Style

2511.12884 found that files scoring *easiest* on readability were the ones that
had degenerated into bare bullet lists, and that they carried less usable
architectural context than harder-reading files. Readability metrics are not the
target.

- Lead each section with prose, then bullets for the operational steps. Not
  bullets alone.
- Prescriptive and prohibitive voice ("Run X", "Never Y") over descriptive
  ("This project uses X"). 2510.21413 records all five voices in the wild; the
  imperative ones are the ones an agent can act on.
- Backtick every command, path, and identifier - it is what makes a file
  scannable rather than short.
- Show a bad/good pair wherever a convention is easy to get wrong.
- Spell out an acronym once, at first use.

## Maintenance

2511.12884 found 59-67% of context files are edited across multiple commits with
a median 22-68 hours between them: these are live artifacts, not documentation.
Growth is the failure mode - median **+57 words added per commit against under
15 deleted**. Left alone, every file drifts up through its ceiling.

Revise a file when its architecture, conventions, tests, or tooling change, and
delete on the same pass as you add. `python scripts/skill_audit.py` and
`python scripts/command_audit.py` report the ceilings; a file over budget is a finding, and the fix is a deletion, not a waiver.

## Enforcement

`scripts/skill_audit.py` checks, per skill: body word count against the ceiling,
`description` length, exactly one H1, H2 count, absence of H4+, no banned
heading from the replacement table, no re-pasted universal block, and that every
`See <path>` pointer resolves and clears the size gate.

Findings are `medium` - a file over budget is a smell, not a build break. The
grandfathered list may only shrink.

Two checks are `high`, because they are paid on every session rather than when a skill
loads: a frontmatter `description` over 25 words (`SKILL-DESC-001`), and a skill with no
tier in `manifests/skill_triggers.json` (`SKILL-TIER-001`). `scripts/skill_triggers.py
check` runs both in CI.
