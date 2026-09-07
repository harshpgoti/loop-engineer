---
name: dynamic-workflow-mode
description: Design a task-local harness for a non-trivial recurring task using the {Objective, Inputs, Loop, Eval, Handoff} template. Decide whether the task stays inline, becomes a local harness, becomes a new skill, or needs a control pane and human gate. Use when the same multi-step work keeps recurring without an obvious skill or command to attach to.
---

# Dynamic Workflow Mode

Inherits `docs/SKILL_CONTRACT.md`.

Some tasks are too big to inline once and too specific to deserve a permanent skill. They
live in the middle ground: repeated multi-step work that needs structure, evaluation, and
a handoff but is not a product feature. This skill designs the harness for that
middle-ground task.

## How To Interpret

If the user types `/dynamic-workflow`, or asks for a repeatable harness around a
recurring multi-step task, execute this file directly.

## Required Reads

1. `AGENTS.md`
2. `skills/dynamic-workflow-mode/SKILL.md` (this file)
3. the task the harness is for - its current ad-hoc steps

## Loop

```text
NAME THE TASK -> FILL {Objective, Inputs, Loop, Exit} -> PLACE THE HARNESS
  -> RUN IT ONCE -> KEEP OR DISCARD
```

See `## Workflow` below for the step detail.

## When to use

- the same multi-step work recurs across sessions without a clear skill or command;
- the work has a clear input shape, an observable success state, and a clear next step;
- the work benefits from a deterministic shell (loop + eval + handoff) but not from a
  full product feature spec;
- the user wants to formalise a recurring exploration without committing to a permanent
  skill yet.

## When NOT to use

| Instead of dynamic-workflow | Use |
|---|---|
| A one-shot exploration | just do the work |
| A feature that ships to users | `feature-workflow` / `feature-new` |
| A permanent skill candidate (already known) | promote to a skill |
| Cross-team coordination | `team-builder` or `team-agent-orchestration` |

## The Harness Template

Every dynamic workflow has six fields. Fill each one explicitly; do not leave any blank.

```yaml
objective: <one sentence - what "done" means for one run>
inputs: <what this run needs to start; concrete files, queries, decisions>
loop: <the deterministic steps; numbered, each with success criterion>
eval: <how a run is scored; pass@k, pass^k, or a fixed rubric>
handoff: <what the run produces; the next consumer, file, or command>
human_gate: <if any, what blocks the chain from continuing automatically>
```

If any field cannot be filled, the work is not yet a workflow - it is still a one-shot.
Keep the work inline until the structure sharpens.

Before locking the design, run the five-failure-mode review in
`skills/loop-design-check/SKILL.md` - a harness that cannot fail, fall back, or anchor
itself to something external is not a loop yet.

## Decision Tree: where the harness lives

```
Is the task a single focused change?
  +-- Yes -> do it inline; no harness
  +-- No  -> is there a written spec or RFC?
            +-- Yes -> is parallel implementation valuable?
                      +-- Yes -> ralphinho-rfc-pipeline / team-agent-orchestration
                      +-- No  -> continuous-agent-loop / develop-product
            +-- No  -> do many variations of the same thing matter?
                      +-- Yes -> infinite-loop with eval gate
                      +-- No  -> sequential with a de-sloppify pass
```

The decision tree above decides **which** harness, not **whether** to use one. This
skill is the place that picks the harness and writes the harness file. Use it before
the work recurs a third time.

## Workflow

### 1. Identify the recurring task

The candidate tasks for a dynamic workflow have three properties:
- they recur (at least twice in `state.db` or in session notes);
- they have a measurable output (file, decision, scored run);
- they have a clear handoff to a downstream consumer.

If the task has not recurred, **stop** and do the work inline. The workflow is premature
at this stage.

### 2. Fill the template

For each candidate, write the six fields explicitly. Empty fields fail the harness check.

### 3. Pick the harness shape

Use the decision tree above. Each shape has an associated LE capability and existing skill:

| Shape | LE capability | Existing skill to invoke |
|---|---|---|
| One-shot inline | none | | direct execution |
| RFC DAG | `agent-systems` | `ralphinho-rfc-pipeline` |
| Sequential with de-sloppify | `quality` | `continuous-agent-loop` |
| Parallel Kanban | `agent-systems` | `team-agent-orchestration` |
| Eval-gated loop | `quality` | `eval-harness` |
| Adversarial closed loop | `quality` | `gan-style-harness` |

### 4. Write the harness file

The harness file lives at `<workspace>/.loop/harnesses/<name>.md` (never inside the app
repo). It contains the filled template + the picked shape + the link to the existing
skill that executes it.

### 5. Decide stop conditions

A harness that runs forever is a bug. Name:
- max iterations (typical: 5 for adversarial, 20 for sequential);
- max cost in tokens or dollars;
- max wall-clock duration;
- a **completion signal** - what observable event declares "done";
- a **fail signal** - what observable event declares "stop, escalate to user."

A harness without stop conditions cannot be promoted to a skill later.

## Output

- A filled `{Objective, Inputs, Loop, Eval, Handoff, Human_gate}` template.
- The picked harness shape and the existing LE skill that runs it.
- Stop conditions with named observable signals.
- The path of the harness file (typically `<workspace>/.loop/harnesses/<name>.md`).

## Anti-Patterns

- A harness that describes *what the agent should think* rather than what it should *do*.
  A harness is operational, not aspirational.
- Empty fields. Every field is filled or the harness does not exist.
- Implicit stop conditions. "Run until good" is not a stop condition.
- A harness that depends on a tool or MCP server that is not in `capabilities.json`. The
  harness fails open the first time it runs.
- A harness that bypasses the chain. The harness is a stage inside an existing chain, not a
  replacement for `/plan-loop` or `/develop-product`.

## Related Skills

- `continuous-agent-loop` - the canonical loop-pattern catalog;
- `ralphinho-rfc-pipeline` - DAG decomposition for spec-driven work;
- `eval-harness` - capability vs regression evals with `pass@k / pass^k`;
- `team-agent-orchestration` - parallel Kanban for multi-agent work;
- `gan-style-harness` - adversarial closed loop;
- `team-builder` - interactive picker for composing ad-hoc teams.

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Invocation (merged from /dynamic-workflow)

description: "Design a task-local harness for a recurring multi-step task using the {Objective, Inputs, Loop, Eval, Handoff, Human_gate} template. Invoke when the user types /dynamic-workflow or asks for this workflow."
Design a task-local harness for a recurring multi-step task using the
If the user says `/dynamic-workflow`, `design a harness`, `recurring workflow`, or asks
to formalise a multi-step task that keeps recurring without an obvious skill, execute
2. `skills/dynamic-workflow-mode/SKILL.md`
3. `state.db` (search for prior invocations of the same task)
4. `plan/main_plan.md` (project context)
5. `TASKS.yml` (existing tasks)
6. `capabilities.json` (what tools are reachable)
DETECT RECURRING TASK -> FILL TEMPLATE -> PICK HARNESS SHAPE -> DECIDE STOP CONDITIONS -> WRITE HARNESS FILE
- `max_iterations` (typical: 5 adversarial, 20 sequential);
- `max_duration` in wall-clock;
- `completion_signal` - the observable event declaring "done";
- `fail_signal` - the observable event declaring "escalate to user."
2. The picked harness shape and the LE skill that executes it
3. Stop conditions with named observable signals
4. The path of the harness file (typically `<workspace>/.loop/harnesses/<name>.md`)
If the harness recurs a third time, promote it to a permanent skill in `skills/`. If the
work becomes a product feature, route through `/feature-new` instead.
