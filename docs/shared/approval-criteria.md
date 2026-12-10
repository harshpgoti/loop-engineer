# Approval Criteria (shared)

Single copy. Assurance-class skills reference this file instead of pasting the
block into every `SKILL.md`, where it stood in 18 identical copies.

A `## Approval Criteria` block declares the three outcomes an assurance skill can
return. Every assurance skill must surface one of these three verdicts at the end
of its output.

- **Approve** — the work passes the skill's checks. No blocking findings.
- **Warning** — the work passes with non-blocking risk. Findings are recorded but
  do not gate the chain.
- **Block** — the work does not pass. Outside a work chain, work halts; the
  maintainer resolves before continuing. Inside one, the stage halts: the finding
  is fixed and the stage re-runs, and a stage that fails on more than 2 sources is
  Stop Condition 5 (`skills/loop-engine/chain.md`).

The verdict is the last line of the skill's output. Findings are listed above it.
The verdict is a contract: the chain can block on Block, warn on Warning, and
proceed on Approve.

## When a skill defines its own criteria instead

These three outcomes are the default wording, not a requirement to be generic. A
skill that can say something sharper about what Approve, Warning and Block mean
for *its* work should say it, in its own `## Approval Criteria (E5)` block, and
not reference this file. Eleven skills already do — `code-simplifier` blocks on a
silently changed public API, `eval-harness` blocks when `pass^k` regresses on a
release-critical path.

The contract that must hold either way is the last line: one of Approve, Warning
or Block, so the chain can act on it without parsing prose.
