---
name: agent-eval
description: "Compare coding agents or configurations head-to-head on a YAML task suite in isolated worktrees: pass rate, cost, time, consistency."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack poteto-mode eval playbook and no-prose (MIT, Lauren Tan)"
---

# Agent Eval

Inherits `docs/SKILL_CONTRACT.md`.

A small CLI for running the same task suite against multiple agent
configurations and producing a comparison report. The eval is a tool
for **measuring** the impact of a change, not a benchmark for vanity.

## When to use

- A model is being switched (Opus -> Sonnet, or a vendor change) and
  the impact on the product's golden cases is unknown.
- A prompt or tool definition is being changed and the regression
  surface is large.
- Two agent providers are being evaluated (Claude Code vs Codex vs
  Aider) on the same task suite.
- A claim about a new release ("X% improvement") needs evidence.

### When not to use

| Instead of this eval | Use |
|---|---|
| A one-off test of a single agent | run the test once |
| An ongoing quality gate | `/release-check` + `qa-validation` |
| A benchmark for marketing | a real benchmark suite, not this |

## Output

```text
# Agent Eval Report: <suite id>

`evals/reports/<suite-id>-<date>.md` with:

- Per-task scores per agent
- Aggregate table (pass rate, median time, cost, consistency)
- Recommendation (one paragraph)
## Per-task
- <task-id>: <agent> pass-rate <n> | <details>

## Aggregate
| Agent | Pass rate | Median time | Cost | Consistency |
|-------|-----------|-------------|------|-------------|
...

## Recommendation
<one paragraph - which agent wins on this suite, with the evidence>
```

The report is committed under `evals/reports/<suite-id>-<date>.md`. A
report older than 30 days is stale; rerun before relying on it.

## Failure modes

### Anti-patterns

- **A task suite that is the test suite.** The eval suite is not the
  CI test suite; it is a smaller, focused set that measures agent
  capability. Reuse the test suite only as a sanity check.
- **A model-based grader on a fact.** If the answer is verifiable, use
  a code grader. Model graders hallucinate; do not use them where a
  deterministic check is possible.
- **A eval run on a polluted worktree.** The worktree must be clean
  before each run. `git status` clean is the precondition.
- **A single run as evidence.** Pass rate is one number; consistency is
  another. A 90% pass rate that drops to 50% on the second run is a
  50% pass rate.
- **A eval that takes longer than the work it is measuring.** The eval
  is a tool; a 4-hour eval on a 5-minute task is misuse.

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
## Related Skills

`eval-loop` - the per-feature eval discipline; `qa-validation` - the test suite the eval can borrow; `agent-architecture-audit` - the diagnostic when the eval reveals a regression; `team-builder` - the picker when the eval result is "none of these alone is good enough; compose them."

## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md`
2. `evals/suites/<suite>.yaml` (the task suite)
3. the baseline git state

## Loop

```text
FOR each agent in agents[]: CREATE worktree -> RUN task suite -> SCORE per grader -> RECORD run -> REMOVE worktree
```

Design the experiment before the first run - preregistration, control and negative-control
arms, ablation, k of 2 or more, blinding, judge rules and the `inconclusive within noise`
verdict: `skills/agent-eval/eval-design.md`. Adopting a winning configuration follows
`docs/shared/keep-or-revert-loop.md`.

### Task Suite Format

A task suite is a YAML file under `evals/suites/`:

```yaml
suite:
  id: <name>
  description: <one sentence>
  task_count: <n>
  tasks:
    - id: <task-id>
      prompt: |
        <the task in plain language>
      acceptance:
        - <criterion 1>
        - <criterion 2>
      graders:
        - kind: code
          command: "<test command>"
          exit_code: 0
        - kind: code
          command: "<lint command>"
          exit_code: 0
        - kind: model
          rubric: "<5-point rubric, see below>"
        - kind: human
          notes: "<flag for manual review>"
```

Three grader kinds:

- **code** - runs a shell command; checks exit code.
- **model** - LLM-as-judge with a 1-5 rubric (Accuracy, Completeness,
  Clarity, Actionability, Conciseness).
- **human** - flags for manual review; the eval records the flag but does
  not score it.

A task's `pass_rate` is the fraction of graders that passed.

### Worktree Isolation

Each agent run executes in a **fresh git worktree** branched from the
baseline. The worktree is created with `git worktree add`, the agent runs
inside it, the diff is captured, the worktree is removed.

Why worktree isolation:

- the agent cannot pollute the working tree;
- multiple runs (different agents) are reproducible against the same
  baseline;
- the diff is the unit of evidence; it is the ground truth of what
  the agent did.

### Comparison

Multiple agents (or agent configurations) run the same suite. The report
is a side-by-side table:

```text
| Agent | Pass rate | Median time | Cost (USD) | Consistency |
|-------|-----------|-------------|------------|-------------|
| A     | 0.78      | 12m         | 1.42       | 0.85        |
| B     | 0.65      | 8m          | 0.91       | 0.79        |
```

`Consistency` is the pass rate across multiple runs of the same agent on
the same task; high consistency is a stability signal.

## Continuation

A report older than 30 days is stale. Re-run before relying on it. The eval is
a tool for **measuring** change, not a benchmark for vanity.
