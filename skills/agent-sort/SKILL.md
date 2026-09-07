---
name: agent-sort
description: Classify the canonical skills, commands, agents, rules, and hooks in a workspace as DAILY (load every session) or LIBRARY (keep accessible, do not auto-load). Run parallel subagent review passes over each surface and write an evidence_table. Use when adopting Loop Engineer on a project, or as a periodic audit to keep the loaded set small.
---

# Agent Sort

Inherits `docs/SKILL_CONTRACT.md`.

A classification pass that splits the loop's surface into **DAILY** (loaded
every session) and **LIBRARY** (kept accessible, do not auto-load). The
goal is the smallest possible working set; everything else is a tax on
context and focus.

## When to use

- Loop Engineer is being adopted on a project; the default skill set is
  too large to load every session.
- A periodic audit reveals the working set has drifted (a skill is being
  loaded that no one uses; a skill that everyone needs is not loaded).
- A capability addition introduced skills that should be LIBRARY.

## When NOT to use

- The project is tiny and a single load is fine.
- The audit is per-skill; sort the whole surface, not one skill.

## The Five Parallel Review Passes

Five surfaces, five parallel subagent reviews. Each surface produces an
`evidence_table` row:

```text
| path | type | bucket | evidence | justification |
```

`path` is the surface element (skill name, command, agent id, rule path,
hook event). `type` is one of: `skill`, `command`, `agent`, `rule`,
`hook`, `extra`. `bucket` is `DAILY` or `LIBRARY`. `evidence` is the grep
or file-content snippet that proves the classification. `justification`
is the one-sentence reason.

The five passes:

| Pass | What is reviewed |
|---|---|
| Skills | `skills/*/SKILL.md` |
| Commands | `skills/*/SKILL.md` |
| Agents | `manifests/agents.json` |
| Rules | any `*.rules.md` or `CLAUDE.md` rule blocks |
| Hooks + Extras | any `harnesses/`, `tools/`, `templates/`, `evals/` |

Each pass is a parallel subagent with the same prompt shape:

```text
You are reviewing the <SURFACE> surface of the Loop Engineer installation
in <WORKSPACE>. For each element, classify it as DAILY (load every
session) or LIBRARY (keep accessible, do not auto-load).

DAILY: <def - every session needs this; central to the chain's default loop>
LIBRARY: <def - useful but only when explicitly triggered; rare in practice>

Cite grep evidence. Do not classify without evidence. Output an
evidence_table with one row per element.
```

## Output Format

```markdown
# Agent Sort Report: <workspace>

## Summary
- Skills scanned: <n> | DAILY: <n> | LIBRARY: <n>
- Commands scanned: <n> | DAILY: <n> | LIBRARY: <n>
- Agents scanned: <n> | DAILY: <n> | LIBRARY: <n>
- Rules scanned: <n> | DAILY: <n> | LIBRARY: <n>
- Hooks + Extras scanned: <n> | DAILY: <n> | LIBRARY: <n>

## Per-surface evidence tables
### Skills
| skill | bucket | evidence | justification |
| ... |

### Commands
...

### Agents
...

### Rules
...

### Hooks + Extras
...

## Recommended action
- Default working set: <list of DAILY skill/command/agent ids>
- DAILY-by-exception: <list of LIBRARY items that should be loaded conditionally>
- DAILY-by-evidence-of-use: <list of DAILY items that no evidence supports; move to LIBRARY>
```

## Default Working Set

The "DAILY" set is what the chain auto-loads. The "LIBRARY" set is
discoverable but not loaded. The chain's `loop auto-skills` or equivalent
honours the split; a user-invoked command always loads regardless of
its bucket.

## Anti-Patterns

- **A DAILY set that is too small.** A DAILY set that excludes something
  the chain uses every session forces a reload mid-flow. The set is
  the working memory; it is large enough to cover the common cases.
- **A LIBRARY set that is too small.** A LIBRARY set that is missing
  something the user wants to invoke means the chain cannot find it.
  LIBRARY is "not auto-loaded," not "doesn't exist."
- **No evidence.** A classification without a grep citation is a
  guess. The whole point of agent-sort is to replace vibes with
  evidence; an ungrounded sort is worse than no sort.
- **A sort that runs forever.** The sort is a one-shot per workspace,
  not a continuous classification. Re-run when the surface changes
  (a new skill, a new command), not on every commit.
- **A DAILY set determined by a single user.** The sort is evidence-
  based; the user's gut is one input, not the only input.

## Related Skills

- `skill-scout` - the audit before the sort (find what exists).
- `skill-stocktake` - the periodic verdict on each skill's quality.
- `codebase-onboarding` - the trigger for a first-time sort.
- `harness` - the per-coding-agent loader that honours the DAILY set.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## How To Interpret

If the user says `/agent-sort`, `sort skills into daily and library`, `what should
we auto-load`, or asks to keep the loaded set small, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/agent-sort/SKILL.md`
3. `manifests/skill_policy.json`
4. `manifests/capabilities.json`
5. `manifests/agents.json`
6. the workspace's `skills/`

## Loop

```text
LAUNCH 5 PARALLEL SUBAGENTS (skills, commands, agents, rules, hooks+extras) -> COLLECT evidence_tables -> WRITE REPORT
```

## Output

`plan/AGENT_SORT_REPORT.md` with:

- Per-surface evidence tables (one row per surface element)
- Summary counts (DAILY vs LIBRARY per surface)
- Recommended default working set
- Recommended DAILY-by-exception set
- DAILY items that lack evidence of use (move to LIBRARY)

## Continuation

The DAILY set is what the chain auto-loads. Update the harness's loader
configuration to honour the recommendation. Re-run when the surface changes
(a new skill, a new command).
