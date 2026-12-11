# Fan-out

Reference for step 4 of `skills/parallel-execution-optimizer/SKILL.md`. Read it before
handing a batch to several agents: subagents, worktree workers or `loop worker spawn`
runs.

## A script first

A deterministic script beats fan-out. For a sweep of similar edits or checks, write the
codemod, generator or rerunnable check instead: do the first unit by hand, prove the
script on that unit, then run it on the rest. Fan out only when the units need judgment.
When you do, every worker follows one recipe and one verification contract it cannot
edit.

## Frame

Write these down before spawning anything:

- **Done predicate:** the result or report that ends the fan-out.
- **Shape:** slices (the work partitioned), a race (several workers on one brief), or both.
- **Race rule**, declared up front: first pass, rank all, or best-of. It does not change
  after the results arrive.
- **One output per worker:** its own file, worktree, branch or state directory (Decision
  Rule step 0). The coordinator merges where the results are read.
- **Pinned inputs:** the exact commit SHAs each worker builds on or measures, and for a
  measurement the method (sample count, what one sample is, run order).

## Brief

Each brief stands alone: the goal, the scope, the exact slice or race arm, how to verify,
and what to report. The bar in the brief is the whole bar. With no bar stated, the change
must be no worse than its base and pass its own tests.

| Result | Meaning |
|---|---|
| PASS | The slice meets the predicate |
| ISSUES | Every defect the worker can prove, not only the first |
| BLOCKED | What stopped it and what it needs |

Every result carries evidence: the SHAs and method the brief named, plus the command
output or file that shows the result.

Workers never ask a person and never push, merge, deploy or open a pull request. A choice
a worker can undo, it makes and reports. Anything else it writes as a doubt in its own
result and returns BLOCKED for that slice; the coordinator records it with
`loop doubts add`, so no two workers write `DOUBTS.md`.

## Aggregate

- Drop a result that lacks the evidence its brief named, and respawn that worker once.
  A second miss is a gap.
- A gap is not a pass. Coverage needs a result for every slice.
- A worker that drops out: carry on with the rest and say so.
- Judge the artifact, not the worker's report of it. A result that passed too easily
  gets its observation checked first.
- One coordinator integrates the outputs. Merging a worker run is a person's call:
  `loop worker merge-local` parks it until `loop pending approve <id>`. In a scheduled run
  it is refused, and the merge waits for a person as a parked note that approves nothing
  (`skills/loop-engine/unattended.md`).

## Report

One table (slice or arm, result, evidence, one line per issue), then the gaps, the
dropouts and the race rule if one was used. No raw worker output.

## Where workers run

Locally by default, each in its own worktree. Cloud or hosted agents spend money and
send code off the machine: use them only with the user's approval, naming the provider
and the cost.

Adapted from pstack/skills/swarm/SKILL.md, pstack/skills/poteto-mode/worker.md, pstack/skills/principle-separate-before-serializing-shared-state/SKILL.md and pstack/skills/principle-build-the-lever/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
