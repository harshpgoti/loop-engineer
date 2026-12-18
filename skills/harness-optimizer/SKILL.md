---
name: harness-optimizer
description: "Tune a harness against pass@k and pass^k with a snapshot before and after each change; blocked on security-sensitive diffs."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack poteto-mode eval and hillclimb playbooks and principle-explain-the-number (MIT, Lauren Tan) and gbrain skill-optimizer (MIT, Garry Tan)"
---

# Harness Optimizer

Inherits `docs/SKILL_CONTRACT.md`.

A small, deterministic discipline for tuning the chain's harness
(agent configuration: model, prompt, tool definitions, skills) via
`pass@k` and `pass^k` metrics against a golden-case suite. The skill
is read-first, change-second, and **BLOCKED** on security-sensitive
diffs (auth, RBAC, secrets, exfiltration).

## When to use

- A model is switched (Opus → Sonnet, or a vendor change) and the
  impact on the chain's golden cases is unknown.
- A prompt or tool definition is changed and the regression
  surface is large.
- A skill is added to the DAILY set and the auto-load cost may have
  changed.
- A golden case fails and the cause is in the harness, not the
  code.

### When not to use

| Instead of this skill | Use |
|---|---|
| A real-time eval dashboard | `eval-loop` |
| A model switch decision | `benchmark` (the market-research-style comparison) |
| A code-level change | `/develop-product` |

## Output

- Before and after snapshots per case.
- The metrics deltas (pass@1, pass@3, pass^3).
- The cost delta (token spend, wall-clock).
- A one-paragraph decision: keep, revert, or run another iteration.

A before/after pair of snapshots, the metrics deltas, the cost delta, and
a one-paragraph decision.

### Validation

- **Before and after snapshots are recorded** in the commit message.
- **The harness is frozen and proven sensitive.** Before the first
  change, a deliberate known-bad change must move the metrics; after
  that, no case, grader or threshold changes until the run ends. The
  procedure is `docs/shared/keep-or-revert-loop.md`.
- **The harness is the only variable** (no code change, no
  config change outside the harness).
- **The metrics are reproducible** (the same harness produces the
  same metrics within 1%).

### Security-Sensitive Diffs (BLOCKED)

The skill is **BLOCKED** on changes that touch:

- Auth, RBAC, or session management.
- Secret rotation or exfiltration.
- Skill activation paths that the user has flagged as
  security-sensitive.
- Tool definitions that accept untrusted input and surface it in a
  higher-trust context.

A security-sensitive diff is escalated to the user; the chain does
not auto-apply it. **Never adopt a safety regression:** a candidate
that drops or weakens a confirm-before-send, spend or delete rule, a
secrets rule, or a data boundary is refused whatever its score, and
the refusal is reported. This is the **E3** discipline applied to
harness changes: the user is the final reviewer for the chain's
security surface.

## Failure modes

### Anti-patterns

- **A "fix" without a snapshot.** A change without a before-snapshot
  is a guess; cite the snapshot or do not claim the fix.
- **A fix that batches changes.** Two changes at once hide which
  one helped; per-change snapshots expose the cause.
- **A fix that breaks critical paths.** `pass^3` regressions on
  release-critical paths are Stop Conditions; revert immediately.
- **A fix that hides the cost.** A model switch that raises `pass@1`
  but doubles the cost is a regression for cost-sensitive users. Cite
  the cost.

### Stop conditions and rollback

A candidate that fails the GUARD gate is reverted in full. See
`docs/shared/stop-rollback.md` (single copy - do not paste here).

## Approval Criteria (E5)

- **Approve** — the GUARD gate passed, the cost delta is acceptable,
  and the snapshots are recorded.
- **Warning** — `pass@k` improved but `pass^k` held; the change is
  probabilistic, not deterministic; suggest a second iteration.
- **Block** — `pass^k` regressed on a release-critical path, the
  diff is security-sensitive, or the cost delta is unacceptable.

## Related Skills

`eval-loop`; `agent-eval` - the head-to-head agent comparison; `agent-evaluator` (role) - the role that owns the eval discipline.

## Required Reads

1. `AGENTS.md`
2. the active workspace's eval suite
3. the active workspace's golden-case files

## Loop

```text
SNAPSHOT before (pass@1, pass@3, pass^3) -> MAKE one harness change -> SNAPSHOT after -> COMPARE the deltas -> DECIDE (keep, revert, iterate)
```

### The Metrics

| Metric | Meaning | Target |
|---|---|---|
| **`pass@1`** | First-try success rate on a single run | > 80% on the golden suite |
| **`pass@3`** | Success rate within 3 attempts | > 95% |
| **`pass^3`** | Three consecutive successes | > 90% on critical paths |

`pass@k` is what most eval suites report; `pass^k` is the higher bar
the chain holds for release-critical paths. The harness optimizer
tunes the harness to raise `pass^3` because three consecutive
successes is the signal of a stable configuration.

1. **Snapshot before.** Run the golden-case suite; record
   `pass@1`, `pass@3`, `pass^3` per case.
2. **Make one change.** Model, prompt, tool definition, or skill set.
   One change at a time; batching hides the cause.
3. **Snapshot after.** Re-run the golden-case suite; record the same
   three metrics per case.
4. **Compare.** `pass@1`, `pass@3`, `pass^3` deltas per case; overall
   deltas; the cost delta (if the change is a model switch).
5. **Decide through the GUARD gate.** Adopt the change only when it
   beats the baseline past the noise band (median of 3 runs) and no
   guarded metric regresses: a case already passing `pass^3` keeps
   passing, and cost and latency stay within budget. Anything else is
   reverted in full.
## Continuation

The chain halts on any `pass^k` regression on a release-critical path.
Security-sensitive diffs are BLOCKED; the user is the final reviewer.
