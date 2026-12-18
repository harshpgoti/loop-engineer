---
name: blast-radius
description: "Find what a change could break beyond its diff, and prove the one fact it is safe because of by running real code."
disable-model-invocation: true
metadata:
  origin: "Loop Engineer; adapted from pstack blast-radius and interrogate (MIT, Lauren Tan)"
user-invocable: false
---

# Blast Radius

Inherits `docs/SKILL_CONTRACT.md`.

The job is the breakage grep will not show; listing callers is not the job. Most changes
that look risky are safe because of one fact, such as "this call only evicts expired
entries". Find that fact and prove it by running real code: a convincing write-up is not
evidence.

## When to use

- `code-reviewer` sends a diff that crosses a contract, schema, wire format or flag.
- "What could this break", "blast radius of X", or a small diff nobody trusts yet, such
  as a scheduled run's draft PR.

## Required Reads

1. The diff from the merge base with the base branch, and its commits.
2. The intent: the task's acceptance list, or the PR description.
3. The pinned version (lock file) and any local patch of each library the diff calls.
4. `docs/shared/pre-report-gate.md`.

## Loop

```text
READ -> NAME the safety fact -> LOOK past grep -> SORT -> PROVE -> EMIT
```

1. **Read the change**, including what it now does that the diff does not spell out.
2. **Name the one fact it is safe because of.** If it holds, most risks clear at once.
   Spend the time here, not on a long list of maybes.
3. **Look where grep stops**: library source at the pinned version and local patches;
   timing and teardown; JSON shapes; database columns; wire formats; another language
   reading the same bytes; feature flags; code three hops downstream.
4. **Sort.** Each risk gets a likelihood, a cost and a real `file:line`. Confirmed ones go
   in Risks; what you checked and found fine goes in Cleared. An empty search is an
   answer. Never invent a caller or an API.
5. **Prove the fact** with the smallest probe, usually one script that calls the exact
   library function the app ships. Probes live in a scratch directory outside the tracked
   tree and run only against local or test environments, never production or shared
   services. Redact credential values and personal data from anything leaving the machine.

### The evidence ladder

Push each fact as far down as is cheap; say where it stopped:

1. Said so - worth nothing alone.
2. Cited a real `file:line`, or the library's own source.
3. Walked through the failure step by step; it does not reach.
4. Ran a probe or test that calls the real code and fails loudly if you are wrong.
5. Reproduced it in the running app.

A safety fact below rung 4 is reported as unproven.

## Escalation: interrogate

For a wide change, a fact you cannot prove alone, or "interrogate" / "tear this apart":

1. Scope is the branch diff from its merge base, plus uncommitted edits to tracked files.
2. Restate the intent in your own words first; ask when it is unclear.
3. Run two or more adversaries - independent subagents - each in its own worktree with
   tracked changes only (untracked files can carry secrets). Brief: break this change;
   prove each finding with a run; give a title, the exact command, its output, and the
   output the intent requires; leave out anything not run. No findings is valid.
4. Re-run every command. Keep a finding when its output shows a failure that breaks
   the intent; merge shared root causes. Keep the union of verified findings, and
   count dropped findings per adversary, with why.
5. Report only; never fix.

This step never calls another provider itself. A multi-model pass hands off to
`skills/arena/SKILL.md` or `skills/council-multi-model/SKILL.md`, which both ask consent,
naming the providers and the cost.

## Output

```text
## Blast radius
What it does:  <what changed, including the part that is not obvious>
Safety fact:   <the fact> - rung <1-5> - <command and output> | unproven
Risks (worst first):
  <severity> <how it breaks> - <file:line> - <likelihood, cost> - <how to check>
Cleared:
  <what was checked> - <why it is fine: file:line, probe, or the empty search>
Before you merge: <the cheapest check that catches the real bug, with the probe>
```

An escalation adds the intent, each verified finding with its command and output, and the
dropped counts. In a review the block goes into `plan/CODE_REVIEW.md` above the verdict
line; alone, it is the reply.

## Failure modes

Every HIGH or CRITICAL Risk clears `docs/shared/pre-report-gate.md` ("cite it exactly"
means a real `file:line` or pinned library source); on rung 1 or 2 evidence it drops to
LOW. An empty Risks list is a valid result. Report-only, so rollback is N/A. When a probe
would need production, a shared service or a real credential, stop and name the check for
a person.

## Related Skills

`code-reviewer` - the review this feeds; `diagnose-loop` - a Risk that is a live bug;
`santa-method` - two reviewers must both pass; `skills/arena/SKILL.md` - settle a design
fork by building it.
