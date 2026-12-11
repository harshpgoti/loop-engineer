# Agent eval: experiment design

Read this before the first run of `skills/agent-eval/SKILL.md`. Scale the design to the
change: a mechanical fix needs no eval, and a run needs only the controls that could change
the decision.

## 1. Preregister

Before anything runs, write down and freeze:

- **the hypothesis:** what the variant should change, and on which tasks;
- **the decision rule:** the result that adopts the variant, the result that rejects it, and
  the noise floor below which a gap is `inconclusive within noise`;
- **the setup:** the variants, the tasks, the graders, and the exclusion rule (which runs
  count).

Pilot the control once to rule out a ceiling or a floor: a suite every arm passes, or every
arm fails, cannot separate them.

## 2. Arms

- **Control arm:** the unmodified configuration, on the same (task, model) cells as the
  variant.
- **Negative control:** a task the change should not touch. Add it when the change could
  over-trigger or bloat unrelated work. It must not move.
- **Ablation:** for a change with several parts, also run a minimal subset or leave one part
  out at a time, so a clause that does nothing cannot ride along with one that works.
- **k of 2 or more** independent runs per cell whenever run-to-run variance could flip the
  verdict. Report the spread, or pass^k, beside the mean.

## 3. Blind the candidate

- No eval, test, judge, rubric, score, benchmark or candidate words in any directory, file
  name or prompt the candidate sees.
- The prompt reads like a real user request: the goal, never the measurement.
- Do not ask the candidate which skills or rules it applied. Grade from what it did and what
  its run log shows it read, never from its own report.
- Never tell a candidate that other candidates exist.
- Synthetic, project-shaped names and data only.

## 4. Grade

1. **Deterministic graders first:** tests, exit codes, schema checks, string and set
   membership. When they decide the outcome, stop there.
2. **A judge only for what no rule captures,** scored on a 3-6 criterion rubric written
   before the runs and kept from the candidates. The judge sees outputs by neutral label,
   never by model name, and one judge scores both arms in one pass on one scale.
3. **An other-provider judge only behind consent:** one prompt naming the provider and the
   cost estimate, as in `skills/council-multi-model/SKILL.md`. With no consent, or no second
   provider, label the result `single-provider judge`.
4. **Swap the order.** Judge each pair as A/B and again as B/A; a verdict that flips with
   the order counts as a tie. Check whether the winners are simply longer (verbosity bias).
5. **Count every assigned run.** Report totals over all assigned runs, dropouts and runs
   that ignored the variant included, before any subset.

## 5. Read every output

Read each candidate's output end to end yourself and compare it with the judge's verdict.
Disagreement means a biased judge or an ambiguous rubric: fix that before trusting either.
Where quality is prose or judgement, show the user a few blinded control-versus-variant
pairs.

## Verdicts

`adopt`, `reject` or `inconclusive within noise`. The last is a valid result, not a failure:
report it, keep the control, and say what a sharper test would need. Adopting a change
follows `docs/shared/keep-or-revert-loop.md`.

Adapted from pstack/skills/poteto-mode/playbooks/eval.md and pstack/skills/no-prose/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
