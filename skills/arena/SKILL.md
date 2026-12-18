---
name: arena
description: "Settle a design or build fork by trying several independent variants, judging them on a rubric written first, then keeping the best."
disable-model-invocation: true
user-invocable: false
metadata:
  origin: "Loop Engineer; adapted from pstack arena, the prototype playbook and principle-exhaust-the-design-space (MIT, Lauren Tan)"
---

# Arena

Inherits `docs/SKILL_CONTRACT.md`.

Some forks are cheaper to settle by building than by debating. Arena settles them with
observed evidence, in one of two modes:

- **Spike mode** answers a question with throwaway variants. Its output is a decision,
  never code.
- **Build mode** produces an artifact from independent candidates. The best becomes the
  base; the others donate parts.

## When to use

- A doubt or council question is empirical: running something would settle it.
- A novel interaction or one-way-door design has no precedent in the codebase.
- One attempt at a non-trivial artifact would lock in the wrong shape.

| Instead of arena | Use |
|---|---|
| A preference no experiment can settle | ask the user (`skills/resolve-doubts/SKILL.md`) |
| Recorded options and nothing to build | `skills/council/SKILL.md` |
| Two interface shapes for one module | `skills/codebase-design/SKILL.md` |
| Building the chosen design | `skills/develop-product/SKILL.md` |

## Required Reads

1. `AGENTS.md`
2. the doubt, decision or task that names the fork
3. `loop providers` output

## Loop

```text
FRAME -> CONSENT (one prompt) -> SPIKE or BUILD -> VERIFY -> RECORD -> CLOSEOUT
```

**One consent prompt per run, in both modes.** Before anything runs, name the mode, N,
the providers for the candidates and the judge, and a cost estimate; wait for a yes. A
no, or silence, ends the run with nothing spent. An unattended run cannot get consent,
so the fork stays a recorded doubt.

- Runners come from `loop providers`. This skill names no model.
- Synthetic data only.
- A spike never deploys, publishes or spends. Build mode spends only what the user
  agreed to, and neither mode deploys, publishes or pushes.

## Spike mode

1. **Scope the decision.** Name the one question and the observation that would answer
   it. No decision means no spike: send the work to the feature flow.
2. **Timebox it.** State the limit first (default 30 minutes) and stop at it.
3. **Build throwaway, in scratch,** outside the product source tree, in the lightest
   stack that shows the idea. No tests, no abstractions.
4. **One switch, every variant.** 2-3 labelled variants behind a single switch (a flag,
   a key press, an argument), run on the same input.
5. **Observe; do not assert.** Watch the render, print the output, log the timing. The
   observation is the evidence.
6. **Record** the evidence (`loop record evidence`) and the choice
   (`loop record decision`), each naming the scratch path.

The feature flow rebuilds the winner test-first. Spike code is never promoted or committed
as it is.

## Build mode

1. **Frame.** Name the artifact. Write 3-6 gradeable rubric criteria and keep them from
   the candidates, who all get the same task prompt and nothing else.
2. **Fan out.** N = 3 candidates in parallel, each in its own git worktree, each
   returning the artifact and a short rationale naming what it rejected. A candidate
   that returns nothing is a dropout: say so and continue.
3. **Judge.** With a second provider configured, a read-only judge there scores each
   candidate by label (never by model name), criterion by criterion, and recommends a
   base. With one provider, label the run `single-provider` and get diversity from
   deliberately different design directions in each prompt.
4. **Pick a base.** Read every candidate end to end and score it against the rubric
   criterion by criterion, not by overall feel. Prefer the base easiest to extend without
   breaking invariants; a tie goes to the smaller API. Where you and the judge disagree,
   reread both rationales: the rubric may be ambiguous.
5. **Graft** one or two parts from each losing candidate into the base, by hand, so the
   result keeps one mental model. Candidates that converge are strong agreement: keep
   that shape. Candidates that diverge wildly mean the frame was under-specified:
   reframe and rerun. Never average them.
6. **Verify** like any other change (`loop test`), then write the synthesis note. A
   problem found here means a bad frame (reframe) or a missed graft (back to step 5).

## Output

- **Spike mode:** the variants tried, the evidence (screenshots, or observed output and
  timing), the tradeoffs, the decision, and the scratch path, marked throwaway.
- **Build mode:** the synthesized artifact and a synthesis note: the base and why, the
  judge's verdict or `single-provider`, each graft and its source, what was rejected and
  why, convergence or dropouts, and the verification result.

Validation before closeout: the rubric predates the candidates, the consent prompt and
its answer are on record, and every claim cites the run that produced it.

## Continuation

Closeout: record the decision and resolve the doubt that asked the question
(`loop doubts resolve <id> "<answer>"`). A one-way-door outcome also gets an ADR through
`skills/architecture-decision-records/SKILL.md`. The chosen direction enters the feature
flow as a task, and the chain continues there.
