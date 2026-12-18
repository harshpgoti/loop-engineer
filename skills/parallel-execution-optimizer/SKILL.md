---
name: parallel-execution-optimizer
description: "Decide whether a run with several independent steps should go sequential or parallel, and how to parallelise it safely."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack swarm, the poteto-mode worker brief, principle-separate-before-serializing-shared-state and principle-build-the-lever (MIT, Lauren Tan)"
---

# Parallel Execution Optimizer

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for deciding the run mode of a
multi-step task. The chain's default is sequential; this skill
identifies when parallel is safe, when it is not, and how to
parallelise without race conditions.

## When to use

- A chain run has more than 2-3 independent steps.
- The runtime is bottlenecked by serial tool calls (each tool waits
  for the previous).
- Multiple sub-tasks can be parallelised, but the user is unsure
  whether the chain's handoff discipline supports it.
- The user asks "can this run in parallel?" or "what's the fastest
  way to do X."

### When not to use

| Instead of this skill | Use |
|---|---|
| A single tool call | run it |
| A chain run with dependencies between every step | run sequentially |
| A real production workload with strict latency SLAs | the harness's parallel runtime, not this skill |
| One model call per item over many items (extract, classify, enrich) | `skills/data-engineering/agentic-batch.md` |

## Output

A single plan emitted at `<workspace>/plan/PARALLEL_PLAN.md`:

```markdown
# Parallel Plan

A single Markdown file with the steps, the dependency graph, the parallel
batches, and notes on any synthesis overhead. The plan is the input to
the chain's run mode (sequential vs parallel).
## Steps
1. <step 1>
2. <step 2>
3. <step 3>
4. <step 4>

## Dependency graph
- 1 -> 3
- 2 -> 4

## Batches
- Batch 1: [1, 2]
- Batch 2: [3, 4]

## Notes
- <any reason a batch could not be further parallelised>
```

## Failure modes

### Anti-patterns

- **A "parallel" run that serialises anyway.** A chain that
  pretends to parallelise but waits for each step in order is
  slower than a clean sequential run. The plan must be honest.
- **A plan that hides the cost of synthesis.** Two parallel steps
  save wall-clock time only if the synthesis is fast. If the
  synthesis is the bottleneck, parallel does not help.
- **A plan that races on the same file.** Two steps both writing
  `plan/MAIN_PLAN.md` is a race; the second write wins. The
  dependency check must catch this.
## Related Skills

`dynamic-workflow-mode` - the harness design template; this skill is the runtime check that the plan is actually parallelisable; `plan-orchestrate` - the multi-plan DAG; this skill is the intra-plan parallelism check.

## Required Reads

1. `AGENTS.md`
2. the active task list or step plan

## Loop

```text
IDENTIFY steps -> BUILD dependency graph -> COMPUTE parallel batches -> EMIT plan/PARALLEL_PLAN.md
```

### The Decision Rule

0. **Separate before you serialise.** When two steps would write the same
   file, key or state, first remove the sharing: each worker gets its own
   file, key, worktree or state directory, merged where the result is read.
   One `state.json` with a field per worker is still shared mutation, and a
   prompt instruction is not concurrency control. Serialise (one writer, a
   lockfile, sequential phases) only when one shared target is a real
   invariant.

The chain's parallelism is **safe** when:

1. **Independent inputs** — the parallel steps do not read or write
   the same file or state.
2. **No shared workspace mutation** — the steps do not both run
   `git add` or `git commit` against the same workspace.
3. **No shared harness state** — the steps do not both invoke
   the same tool with conflicting arguments.
4. **Deterministic merge** — the post-step synthesis can combine
   the results without ambiguity.

When all four hold, the chain runs the steps in parallel. When
one still fails after step 0, the chain runs sequentially and
surfaces the dependency in `HANDOFF.md`.

### 1. Identify the steps

The chain parses the active task into a list of steps. Each step
is a tool call, a script invocation, or a sub-command.

### 2. Build the dependency graph

For each pair of steps, the chain checks:

- Does step B read a file that step A writes?
- Does step B invoke a tool that step A holds in a particular
  state?
- Does step B depend on the output of step A?

If yes to any, the edge is added to the graph.

### 3. Find the independent sets

The chain computes the topological order and groups steps that have
no edges between them. Each group is a parallel batch.

### 4. Run the batches

The chain runs each batch in parallel, then the next batch after
the previous one completes. The result is a serial-of-parallel
execution: as fast as possible given the dependencies. A batch
handed to several agents is framed, briefed and aggregated with
`skills/parallel-execution-optimizer/fan-out.md`.

## Continuation

A plan that is honestly parallel saves wall-clock time. A plan that
hides the synthesis cost does not help. The chain's run mode reads
`plan/PARALLEL_PLAN.md` (when present) and executes the batches.
