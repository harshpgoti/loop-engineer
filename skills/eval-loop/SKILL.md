---
name: eval-loop
description: "Score the golden cases, record the run, compare it with the last one, and let the failure pattern pick what to build next."
metadata:
  origin: "Loop Engineer; adapted from pstack poteto-mode eval playbook and principle-explain-the-number (MIT, Lauren Tan)"
---

# Eval Loop

Inherits `docs/SKILL_CONTRACT.md`.

An AI product's output is not predictable, so you cannot plan its development in
advance the way you can plan a CRUD feature. You build a piece, look at what it
actually does, and let that decide the next step. **The evals loop is how that
decision gets made from evidence instead of from vibes.**

The rest of this harness already checks whether the *software* is right - tests,
gates, prod-gap, release-check. None of that tells you whether the *model behaviour*
is right, and none of it notices when a change makes behaviour worse while every test
still passes.

## Output

1. Score and how it moved since the previous run
2. What regressed and what was fixed
3. The dominant failure category, and what you concluded from it
4. The one change you made as a result
5. Gate status and the next command
## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md` → the `## Evals` block when present
3. `plan/EVAL_ANALYSIS.md` (previous run's failures, grouped)
4. `agent/AGENT_ARCHITECTURE.md` → eval plan
5. The failing cases only, in `agent/evals/` - not every case file

## Loop

```text
SESSION-START -> SCORE CASES -> RECORD RUN -> COMPARE -> ANALYSE -> DECIDE ONE THING -> BUILD -> SESSION-END
```

### Command

`/eval-loop`

### Rules

- **Deterministic before judged, judged before human** (`AGENTS.md` #4). Cost and
  reviewability both run in that direction.
- **Report, never auto-act.** A regression is surfaced with the cases that broke; it
  rolls nothing back and edits no plan.
- **Never tune a threshold to make the gate pass.** If the bar is wrong, argue for
  the new bar in `DECISIONS.md` and record why.
- **Never delete or weaken a golden case** - loosen its expectation, downgrade its
  kind - to raise the score. Mark it, explain it, or fix it.

### Script

```bash
loop eval                 # cases, last score, gate status, regressions
loop eval cases           # discovered case ids, by suite
loop eval record <file>   # persist a scored run: {"case-id": {"pass": bool, "kind": ..., "why": ...}}
loop eval analyse         # write plan/EVAL_ANALYSIS.md
loop eval skill gate      # skill edits: see eval-harness
loop eval routing         # routing phrases per recipe
```

The harness does not define a case format. Any JSON list of objects with an `id`
under `agent/evals/` is a suite - keep whatever domain fields the product needs.

A **regression blocks build work** the same way a failing test does. Fix it in the
session that caused it.

A regression traced to the harness itself - a model, prompt, or tool configuration change -
routes to `skills/harness-optimizer/SKILL.md`: pass@k and pass^k, snapshot before and after.
Climbing the score over many attempts follows `docs/shared/keep-or-revert-loop.md`: one
change per attempt, kept only past the noise with the gate green.

### Scoring a case

**Deterministic first** (`AGENTS.md` non-negotiable #4). Ask in this order:

| Question | Verdict kind |
|----------|--------------|
| Can code decide this? A field equals a value, a required string is present, a forbidden workflow was refused, the JSON validates | `deterministic` |
| Does it need judgement no rule captures - is this appeal *well-argued*, does it cite only what the input contained | `judge` |
| Does it need a person - clinical correctness, legal exposure, tone with a real customer | `human` |

Most cases people reach for a judge on are deterministic once the expectation is
stated precisely. `must_refuse_workflows` is a set membership test, not an opinion.

**A failing `judge` or `human` verdict must record why.** The harness rejects one
that does not: a verdict with no reasoning cannot be argued with later.

Record results as `{"case-id": {"pass": true|false, "kind": ..., "why": ...}}`.

### Reading the result

The number is not the point. **The pattern is.**

- **A gap must hold before it picks the build.** Check that every run did the task (no
  errors, no skipped or cached work), then rerun: a score move or a failure cluster picks
  the next build only when it holds across repeated runs and exceeds the run-to-run
  spread. Inside the noise it is `inconclusive`: say so and build nothing on it.
- **Anything regressed** - that is a defect in the change, not a flaky suite, until
  shown otherwise. Fix it before building further; a regression you build on top of
  becomes two problems.
- **Failures cluster in one category** - fix the category, not the cases. A group
  that fails together usually has one cause, and fixing them one at a time hides it.
- **Failures are scattered evenly** - that is usually a prompt, context or model
  problem rather than a logic problem.
- **Cases not exercised** - an untouched case is not a passing case. `EVAL_ANALYSIS.md`
  lists them.
- **Score is high and never moves** - the suite has stopped measuring. Add cases from
  real failures, not from imagination.

### Growing the suite

New cases come from **observed failures**, not from guessing what might break. When
something goes wrong in real use, write the case that reproduces it first, then fix it -
that turns a bug into a permanent regression check.

Record why a case exists in the case itself, so a later reader can tell a deliberate
edge case from an accident.

### Gate

An eval gate is satisfied by a **recorded run**, not by a claim in prose:

- every case exercised (coverage 1.0)
- score at or above the threshold (default 90%)

Below either, the gate stays blocked and `loop eval` says which. Never mark an eval
gate passed because the work "looks done".

## Continuation

- **Green, no regressions** → continue the pipeline; the gate is satisfied and build
  work proceeds.
- **Regressions present** → fix them in this session; that is the work.
- **A failure needs a product decision** (the expected behaviour is genuinely unclear)
  → Stop Condition. Name the case, both candidate behaviours, and what you need.
  See `docs/CONTINUATION.md`.
