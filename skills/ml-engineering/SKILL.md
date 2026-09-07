---
name: ml-engineering
description: Designs and validates ML datasets, training, evaluation, model registry, inference, monitoring, and rollback. Use when a product trains, selects, serves, or monitors learned models.
---

# ML Engineering

Inherits `docs/SKILL_CONTRACT.md`.

## Required method

1. Version dataset, code, configuration, environment, seed, and artifact provenance.
2. Separate train, validation, and test data; detect leakage and duplicated entities.
3. Define baseline, task and slice metrics, thresholds, and failure costs before training.
4. Record reproducibility limits and distinguish measured evidence from inference.
5. Stage deployment with shadow or canary evaluation, monitoring, and tested rollback.
6. Require human approval for high-impact decisions and sensitive-data use.

## Validation

- Frozen-dataset evaluation or a documented nondeterminism budget
- Leakage, drift, subgroup, robustness, latency, and cost checks where relevant
- Model-card, provenance, online/offline agreement, and rollback evidence

## Output

Return experiment identity, metrics versus baseline, slice results, provenance, validation
evidence, structured findings, deployment decision, and rollback conditions.

## Pre-Report Gate

Each HIGH or CRITICAL must clear four questions before it ships. Drop or downgrade if
any answer is "no":

1. Can I name the exact experiment id, dataset version, model checkpoint, and slice?
2. Can I describe the user-visible failure mode - which decision goes wrong, for whom, in
   what slice, at what threshold?
3. Have I confirmed the rule still applies after the current model/prompt/dataset change,
   not against a stale baseline?
4. Is the severity defensible at this stage of the product, not just in principle?

A clean run is a valid outcome. Stating "no findings" beats manufacturing one to look
thorough.

## Common False Positives

Skip these unless the ML system or stage of work shows otherwise. Each is a pattern the
LLM reviewer will reach for; in this codebase or stage, it is almost always wrong.

- "Use accuracy" on an imbalanced task. Accuracy on 99% class-A data is 99% trivial; cite the
  class distribution and the cost matrix that justify the metric.
- "Add more data" without naming the failure mode. More data fixes coverage gaps, not label
  noise, not spec ambiguity, not the wrong loss function.
- "Fine-tune the model" when a prompt change or retrieval fix solves the same problem at 1/100
  the cost. Fine-tune is the last lever, not the first.
- "Switch to a larger model" without a measurement of latency and cost. Larger models can
  regress both; cite the score, the cost, and the latency budget.
- "Add cross-validation" on a dataset that is temporal or has entity-level leakage. K-fold
  here hides leakage; time-based or group-based split is the right answer.
- "Drop the rare class" because it is small. Rare is a feature of the world; downsampling to
  inflate a metric is selection bias.
- "Use F1" without naming which class is the positive. F1 of class A and F1 of class B are
  different metrics; "the F1" of a multi-class problem is a category error.
- "Train longer" without a learning-curve diagnostic. Training past the optimum overfits;
  cite the validation curve.
- "Normalize the features" on a tree-based model. Trees are scale-invariant; the reviewer
  missed the model type.
- "Add a regularization term" without a measured overfitting gap. Regularization fixes
  variance, not bias; cite the gap.
- "Set the random seed for reproducibility" when the upstream library is non-deterministic
  on the chosen hardware (some GPU ops). Cite the determinism budget, not just the seed.
- "Use the latest model checkpoint" - the reviewer missed the registry policy. The registry
  decides; do not bypass it.
- "Online eval disagreeing with offline" - the reviewer named the gap but not the cause. Name
  the slice, the population shift, and the time window before calling this a finding.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation

Run the ML engineering review: dataset versioning, training, evaluation, model
registry, inference, monitoring, rollback. Use when a product trains, selects,
serves, or monitors learned models. The skill is wired into the chain; this
command is for direct invocation.

## How To Interpret

If the user says `/ml-engineering`, `ML review`, `model check`, `eval set
review`, or asks for an ML pass, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/ml-engineering/SKILL.md`
3. `GATES.yml`, `DOUBTS.md`
4. the model registry, eval set, monitoring dashboards

## Loop

```text
READ dataset + model + eval state -> VERIFY versioning, leakage, baseline, threshold -> VERIFY shadow/canary + rollback -> EMIT findings
```

<!-- merged from the /ml-engineering command -->

### Output (invocation)

- Experiment identity
- Metrics versus baseline
- Slice results
- Provenance
- Validation evidence (frozen-dataset, leakage, drift, subgroup, robustness, latency, cost)
- Model-card, online/offline agreement, rollback evidence
- Deployment decision and rollback conditions
- Findings (with the Pre-Report Gate applied)

## Continuation

A model deployment requires shadow or canary evaluation plus tested
rollback before the model is allowed to take traffic. A model without
provenance is not deployable.
