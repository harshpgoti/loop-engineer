---
name: resolve-doubts
description: "Clear every open doubt and blocker across the whole plan interactively, record the decisions, then give a go/no-go for development. Plan-wide, not one feature spec."
metadata:
  origin: "Loop Engineer; adapted from gbrain ask-user and resolve-before-asking (MIT, Garry Tan)"
---

# resolve-doubts

Inherits `docs/SKILL_CONTRACT.md`.
Interactively clear every open doubt and blocker across the plan, then give a
go/no-go for development. Plan-wide (not one feature spec), write-enabled (records
decisions), and interactive (drives to green).

## Required Reads

`loop doubts list --all-scopes --verbose`, `loop entry --open --kind gates` for the gates not passed,
the decisions, evidence and tasks a question names (`loop entry <ID>`), `plan/main_plan.md`,
active feature’s Spec section / the Clarifications section, `plan/PROD-GAP.md` when
present. See `skills/plan-loop/phases/resolve-doubts.md`.

### Wired From

- `/plan-loop` - terminal readiness phase before `/develop-product`.
- `/status`, `/ask-loop`, `/revise-plan` - point here when open doubts or blocked
  pre-development gates are detected.

## Loop

```text
GATHER OPEN ITEMS (`loop doubts ask --all-scopes` + specs + blocked gates + weak evidence)
-> CLASSIFY blocking vs deferrable -> WALK blocking items with the user
-> RECORD resolutions (`loop doubts resolve`, `loop record`, the spec) -> RE-CHECK gates
-> GO / NO-GO
```

Walk each item in the format of `docs/shared/choice-gate.md`. Look the answer up
first, then ask with a hypothesis: "Searched X. Found Y. Is Z right? Confirm, Correct
or Skip." High confidence resolves it and tells the user (an approval is always
asked); medium asks with the hypothesis; low asks openly. A safe, reversible default is still applied without
asking, and said. No `TBD` survives into a compiled spec or `TASKS.yml`.

## Continuation

Terminus: **tasks compiled + go/no-go for build.** On **GO**, continue into
`task-compiler` if tasks aren't compiled yet (and, under `/loop-engine`, into
`/develop-product` when build gates pass). On **NO-GO**, stopping is correct -
that is a Stop Condition. See `docs/CONTINUATION.md`.

## Failure modes

### Stop conditions

- Blocking doubts remain that need user answers - report each question, not a
  command to run.
- A doubt is a strategic pivot - route to `skills/plan-loop/phases/council.md`.
- Sensitive/regulated data before `G-SENSITIVE-DATA` passes.
## Output

1. Resolved this session (and where recorded)
2. Gates moved to pass
3. Remaining blockers (if any)
4. Verdict: GO (clear to run `/develop-product`) or NO-GO (blockers remain)
5. Next command
