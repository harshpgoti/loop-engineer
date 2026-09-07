---
name: onboard
description: "Print or open the Loop Engineer contributor onboarding guide. The guide is the 60-minute introduction to the chain: what to read first, what not to touch, how to add a skill/command/role/capability safely. Use on the contributor's first day or as a refresher for returning maintainers. Invoke when the user types /onboard or asks for this workflow."
---

# onboard

Inherits `docs/SKILL_CONTRACT.md`.
Print or open the Loop Engineer contributor onboarding guide. The guide is the
60-minute introduction to the chain: what to read first, what not to touch, how
to add a skill/command/role/capability safely. Use on the contributor's first day
or as a refresher for returning maintainers.

## How To Interpret

If the user says `/onboard`, `onboarding`, `first day`, `how do I contribute`,
`what should I read first`, or asks about the chain's contribution surface,
execute this file directly.

## Required Reads

1. `AGENTS.md` (always)
2. `docs/SKILL_CONTRACT.md`
3. `docs/LE_ONBOARDING.md` (the full guide)

## Loop

```text
CONFIRM the contributor is starting fresh -> PRINT or OPEN the guide -> POINT to AGENTS.md and SKILL_CONTRACT.md first
```

## Output

The full path of the guide (`docs/LE_ONBOARDING.md`) and a one-paragraph
summary of the first-60-minutes plan:

- Read `AGENTS.md` end-to-end.
- Read `docs/SKILL_CONTRACT.md` end-to-end.
- Skim `docs/LE_ROADMAP.md` to see what has been done.
- Run `/doctor`, `/self-audit`, and the test suite to confirm health.
- Read the three top-level command files (`plan-loop`, `develop-product`,
  `loop-engine`) to understand the chain.
- Read `manifests/agents.json` to understand the responsibility matrix.
- Pick a small contribution from "Common First-Contribution Tasks" in the
  guide and ship it.

## Continuation

The contributor is now ready to ship a first PR. The chain's audit
(`/self-audit`, `python scripts/skill_audit.py`, `python scripts/agent_registry.py`)
is the safety net; the contributor's review is the second.

## Guide contents (merged from contributor-onboarding)

description: Print or open the Loop Engineer contributor onboarding guide for new or returning maintainers. Routes to `docs/LE_ONBOARDING.md` and `docs/SKILL_CONTRACT.md`.
Inherits `docs/SKILL_CONTRACT.md`. Risk and approval: this skill is
read-only; it does not modify the chain. It points new contributors at the
60-minute plan, the contract, and the audit triad.
`contributor-onboarding` is the entry point for new contributors. It prints or
opens the 60-minute guide (`docs/LE_ONBOARDING.md`) and the canonical contract
every skill must follow (`docs/SKILL_CONTRACT.md`). It does not modify the
chain; it prepares the contributor to do so.
1. **Confirm the contributor is starting fresh.** If the contributor has
   shipped a PR before, point them at `/doctor` and the audit triad instead.
2. **Print or open the guide.** The full path is `docs/LE_ONBOARDING.md`. The
   guide is self-contained; the command does not need to inline it.
3. **Point to the contract first.** `docs/SKILL_CONTRACT.md` is the rule every
   skill inherits; reading it before any skill edit prevents the most common
4. **Hand off to the audit triad.** `/self-audit`, `scripts/skill_audit.py`,
   and `scripts/agent_registry.py` are the safety net; the contributor's
- The full path of the guide and a one-paragraph first-60-minutes plan:
  - Read `plan-loop`, `develop-product`, `loop-engine` to understand the chain.
- **Inlining the onboarding guide into the command.** The guide is a living
  document; the command should reference it, not duplicate it.
- **Skipping `docs/SKILL_CONTRACT.md`.** The contract is the first thing every
- **Pointing new contributors at deep architecture docs.** The chain's
  architecture is in the contracts; start there.
- `chain-meta` (the introspection surface every contributor must learn)
- `doctor` (runtime health check for fresh workspaces)
- `revise-skill` (the first PR most contributors will land)
