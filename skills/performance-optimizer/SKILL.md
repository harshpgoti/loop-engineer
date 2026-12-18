---
name: performance-optimizer
description: "Fix algorithmic complexity, Core Web Vitals, and bundle-size regressions. Use for 'profile this', a slow hot path, or a breached page-load budget."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack benchmark-checklist, principle-explain-the-number and the perf-issue, trace-forensics and hillclimb playbooks (MIT, Lauren Tan)"
---

# Performance Optimizer

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for finding and fixing performance
problems. The skill targets three layers: algorithmic complexity
(the code), Core Web Vitals (the browser), and bundle size (the
build). The skill profiles before and after; a "fix" without a
profile is a guess.

## When to use

- A hot path is slow: a request handler, a query, a render.
- A Core Web Vital exceeds the budget (LCP > 2.5s, CLS > 0.1, INP >
  200ms).
- A bundle-size alert fires (a 5%+ delta is a regression).
- A new feature is on the table; the perf impact must be measured
  before the merge.

### When not to use

| Instead of this skill | Use |
|---|---|
| A latency-critical system design | `latency-critical-systems` |
| A code-level smell | `code-simplifier` |
| A code review | `code-reviewer` |
| A type design | `type-design-analyzer` |

## Output

- The before and after profiles.
- The bottleneck identified (the limiter), with the evidence that names it.
- The change made, and the mantra rung it used.
- The verdict: faster, slower, no measurable difference, or inconclusive,
  with the run count and range.
- The new budget met (yes / no).
- The CI test that will catch a regression.

### Validation

- **Before profile** is recorded in the commit message.
- **After profile** is recorded in the commit message.
- **The budget is met.** The test in CI fails if the budget is
  breached.
- **Web Vitals** are measured on a real page, not a synthetic
  fixture.
- **Bundle size** is measured on the production build, not the
  dev build.

## Failure modes

### Anti-patterns

- **A "performance fix" without a profile.** A change without a
  profile is a guess; cite the profile or do not claim the fix.
- **A fix that targets the wrong layer.** The browser is slow because
  the code is slow; fixing the code is the right layer. The code
  is slow because the data structure is wrong; fixing the data
  structure is the right layer. Cite the layer.
- **A fix that breaks correctness.** Faster code that returns the
  wrong answer is not a fix. The tests must pass before and after.
- **A fix that breaks readability.** A one-liner that needs three
  comments to understand is not a fix. Performance is a goal;
  clarity is a goal; the change must serve both.

### Stop conditions and rollback

- **Stop** when the budget is met, or when the earliest mantra rung
  meets the target; later rungs cost more and buy nothing.
- **Stop and revert** a change whose verdict is not "faster" past the
  run-to-run range, or that turns a test red. One change per commit,
  so the rollback is reverting that one commit.
- **Stop and report** when the limiter cannot be named: the verdict is
  inconclusive, not a win.

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## Approval Criteria (E5)

- **Approve** — the budget is met, the tests pass, the diff is
  small and named, and the after-profile is recorded.
- **Warning** — the budget is met but the diff is large; suggest a
  follow-up to refactor the speed-up into a smaller change.
- **Block** — the budget is not met, a test fails, or the
  after-profile was not recorded.

## Related Skills

`latency-critical-systems` - the p99 budget discipline; this skill is the per-fix profiler; `code-simplifier` - the per-fix refactorer; `operations-reviewer` (role) - the role that owns this discipline in production.

## Required Reads

1. `AGENTS.md`
2. the active workspace's source tree
3. the project's profiling tools (cProfile, Lighthouse, bundle analyzer)

## Loop

```text
STATE the budget (p99 < 10ms, LCP < 2.5s, etc.) -> PROFILE the hot path -> CHANGE one thing at a time -> RE-PROFILE -> RECORD the before/after in the commit
```

### The Three Layers

| Layer | Tool | Budget |
|---|---|---|
| **Algorithmic** | `cProfile`, `py-spy`, `chrome://tracing` | p99 < budget, hot path < 10ms |
| **Web Vitals** | `web-vitals` library, Lighthouse, RUM | LCP < 2.5s, CLS < 0.1, INP < 200ms |
| **Bundle** | `webpack-bundle-analyzer`, `rollup-plugin-visualizer` | initial < budget, no chunk > budget |

Each layer has a profile tool and a budget. The skill measures
before and after; the change is shipped only if the budget is met.

1. **State the budget** explicitly. p99 < 10ms is a budget; "fast"
   is not. A budget without a number is a budget that does not
   exist.
2. **Profile the hot path** before any change. The profile is the
   only proof the change targets the bottleneck.
3. **Climb the mantras, cheapest rung first**, and stop at the first
   rung that meets the budget:
   1. Don't do it: drop work whose result nothing uses.
   2. Don't do it again: cache or memoize.
   3. Do less of it.
   4. Do it later.
   5. Do it when they're not looking.
   6. Do it concurrently.
   7. Do it cheaper.
4. **Change one thing at a time.** Batching changes hides which one
   helped; per-change profiles expose the cause.
5. **Profile after the change.** The after-profile is the only
   proof the change worked. A before-and-after pair without the
   after is a guess.
6. **Vet every number before reporting it** with
   `skills/performance-optimizer/benchmark-checklist.md`: the claim,
   the limiter, tuning parity, errors, repeat runs, and whether the
   work happened.
7. **Track the budget in CI.** A profile test that fails the build
   is a regression. A profile test that no one runs is a lie.

For sustained climbing of one metric against a target, rather than
a one-off fix, run `docs/shared/keep-or-revert-loop.md`.

## Continuation

The chain halts on any test failure or budget regression. The next
`/latency-critical-systems` run verifies the system-wide budgets.
