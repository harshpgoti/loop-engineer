---
name: skill-list
description: "List every chain skill with its class, tier and activation paths, or find the skill for a need with loop skills find."
---

# skill-list

Inherits `docs/SKILL_CONTRACT.md`.
List every skill in the Loop Engineer chain with its class, owning capability,
and activation paths. Use to discover the chain's surface, audit wiring, or
prepare a change.

## Required Reads

1. `AGENTS.md`
2. `manifests/skill_policy.json`
3. `manifests/capabilities.json`

## Loop

```text
WALK skills/ -> READ manifests -> BUILD owner + activation map -> EMIT table
```

### Script

```bash
python scripts/skill_list.py                # Markdown table
python scripts/skill_list.py --json        # JSON
python scripts/skill_list.py --class assurance   # filter
loop skills find "<need in plain words>"         # rank skills for a need, core and library
loop skills check                                # every skill has a tier; descriptions fit the cap
```

Only core skills are listed in every session. Library skills load when a phase file names
them, when the session manifest matches their signals, or when `loop skills find` returns
them (`manifests/skill_triggers.json`).

## Output

A single table with one row per skill: name, class (`read-only` / `stateful` /
`mutating` / `assurance`), owning capability, and the list of activation
sources (AGENTS.md, command files, and other skills that reference it).

A skill with no activation path is reachable only via direct human
invocation or via the harness's role-pick; surface those in audit.

## Continuation

A skill with no activation path is a candidate for `agent-sort` (move
to LIBRARY) or for deletion. A skill with multiple owners is a
candidate for `skill-stocktake` (merge or keep with documented split).
The list is read-only; the chain does not modify skills from this command.

### Composed surface

This skill is one member of the chain's meta surface; `skills/chain-meta/SKILL.md` describes how it relates to the others.
