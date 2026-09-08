---
name: eval-loop
description: "Score the golden cases, record the run, and let the failure pattern pick what to build next. Use for 'did that make it worse' or a blocked eval gate."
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

## Command

`/eval-loop`

## The loop

```text
SCORE THE CASES -> RECORD THE RUN -> COMPARE -> ANALYSE THE FAILURES -> DECIDE ONE THING -> BUILD IT
```

```bash
loop eval                 # cases, last score, gate, regressions
loop eval cases           # case ids by suite
loop eval record <file>   # persist a scored run
loop eval analyse         # write plan/EVAL_ANALYSIS.md
```

A regression traced to the harness itself - a model, prompt, or tool configuration change -
routes to `skills/harness-optimizer/SKILL.md`: pass@k and pass^k, snapshot before and after.

## Scoring a case

**Deterministic first** (`AGENTS.md` non-negotiable #4). Ask in this order:

| Question | Verdict kind |
|----------|--------------|
| Can code decide this? A field equals a value, a required string is present, a forbidden workflow was refused, the JSON validates | `deterministic` |
| Does it need judgement no rule captures - is this appeal *well-argued*, does it cite only what the input contained | `judge` |
| Does it need a person - clinical correctness, legal exposure, tone with a real customer | `human` |

Most cases people reach for a judge on are deterministic once the expectation is
stated precisely. `must_refuse_workflows` is a set membership test, not an opinion.

**A failing `judge` or `human` verdict must record why.** The harness rejects one
that does not. A verdict with no reasoning cannot be argued with later, and it will
be argued with - by you, in a month, when the score moves.

Record results as `{"case-id": {"pass": true|false, "kind": ..., "why": ...}}`.

## Reading the result

The number is not the point. **The pattern is.**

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

## Growing the suite

New cases come from **observed failures**, not from guessing what might break. When
something goes wrong in real use, the first move is a case that reproduces it - then
fix it. That converts a bug into a permanent regression check.

Record the reason a case exists in the case itself, so a later reader can tell a
deliberate edge case from an accident.

## Gate

An eval gate is satisfied by a **recorded run**, not by a claim in prose:

- every case exercised (coverage 1.0)
- score at or above the threshold (default 90%)

Below either, the gate stays blocked and `loop eval` says which. Never mark an eval
gate passed because the work "looks done" - that is exactly the thing evals exist to
replace.

## Rules

- **Deterministic before judged, judged before human.** Cost and reviewability both
  run in that direction.
- **Report, never auto-act.** A regression is surfaced with the cases that broke. It
  does not roll anything back or edit the plan.
- **Do not tune the threshold to make the gate pass.** If the bar is wrong, argue for
  the new bar in `DECISIONS.md` and record why.
- **Do not delete a failing case** to raise the score. Mark it, explain it, or fix it.

- Deterministic checks before LLM-as-judge, judged before human (`AGENTS.md` #4).
- A failing judged or human verdict must record **why** - the harness rejects one
  that does not.
- New cases come from observed failures, not from imagination.
- Never raise a score by deleting a failing case or moving the threshold. If the bar
  is wrong, change it in `DECISIONS.md` with the reason.
## Continue automatically

- **Green, no regressions** → continue the pipeline; the gate is satisfied and build
  work proceeds.
- **Regressions present** → fix them in this session; that is the work.
- **A failure needs a product decision** (the expected behaviour is genuinely unclear)
  → Stop Condition. Name the case, both candidate behaviours, and what you need.
  See `docs/CONTINUATION.md`.

## Output

- Score, and how it moved
- What regressed, what was fixed
- The dominant failure category and what you concluded from it
- The one thing you changed as a result
- Gate status

1. Score and how it moved since the previous run
2. What regressed and what was fixed
3. The dominant failure category, and what you concluded from it
4. The one change you made as a result
5. Gate status and the next command
## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

Read command/skill files from the tool app (`~/.loop-engineer/app/` or your clone).
Read and write product-state files in the **active workspace**.

1. `AGENTS.md`
2. `plan/SESSION_MANIFEST.md` → the `## Evals` block when present
3. `plan/EVAL_ANALYSIS.md` (previous run's failures, grouped)
4. `agent/AGENT_ARCHITECTURE.md` → eval plan
5. The failing cases only - not every case file

6. `plan/SESSION_MANIFEST.md` - the **`## Evals`** block when present
7. `plan/EVAL_ANALYSIS.md` - what failed last run, grouped
8. `agent/AGENT_ARCHITECTURE.md` → eval plan
9. The failing cases themselves, in `agent/evals/`

Do not read every case file. Read the failing ones.
## Loop

```text
SESSION-START -> SCORE CASES -> RECORD RUN -> COMPARE -> ANALYSE -> DECIDE ONE THING -> BUILD -> SESSION-END
```

## Script

```bash
loop eval                 # cases, last score, gate status, regressions
loop eval cases           # discovered case ids, by suite
loop eval record <file>   # persist a scored run: {"case-id": {"pass": bool, "kind": ..., "why": ...}}
loop eval analyse         # write plan/EVAL_ANALYSIS.md
```

The harness does not define a case format. Any JSON list of objects with an `id`
under `agent/evals/` is a suite - keep whatever domain fields the product needs.

## Gate Check

An eval gate is satisfied by a recorded run: every case exercised, score at or above
the threshold. Not by a claim that the work looks done.

A **regression blocks build work** the same way a failing test does. Fix it in the
session that caused it.

## Continuation

Green with no regressions → continue the pipeline. Regressions present → fixing them
is the work of this session. A failure that needs a product decision is a Stop
Condition: name the case, both candidate behaviours, and what you need. See
`docs/CONTINUATION.md`.
