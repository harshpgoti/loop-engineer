---
name: diagnose-loop
description: "Build a feedback loop that goes red on the bug, then hypothesise against it: debug this, it throws, it is flaky, it got slower."
metadata:
  origin: "Loop Engineer; adapted from pstack benny reproduce-and-fix-issues, the bug-fix and runtime-forensics playbooks, principle-fix-root-causes and principle-attack-the-premise (MIT, Lauren Tan) and gbrain measure-before-you-fix (MIT, Garry Tan)"
---

# Diagnose Loop

Inherits `docs/SKILL_CONTRACT.md`.

A discipline for bugs that did not fall to the first read of the code. Skip a phase only with
a stated reason.

## Approval Criteria (E5)

See `docs/shared/approval-criteria.md` (single copy - do not paste here).

## Required Reads

1. `AGENTS.md` - #6 sensitive data governs every command and log this skill produces
2. `CONTEXT.md` - the module vocabulary, so the report names things the way the repo does
3. The decisions in the area you are about to change, by id (`loop entry <ID>`)
4. `plan/BUILD_CONTEXT.md` when a task is active
5. The failing output itself - not the whole test suite

## Loop

```text
SESSION-START -> BUILD A RED LOOP -> REPRODUCE -> MINIMISE -> HYPOTHESISE -> INSTRUMENT -> FIX + REGRESSION TEST -> CLEAN UP -> SESSION-END
```

### Redact first

This skill has you show commands, output, and captured artifacts; `AGENTS.md` #6 applies to
all of them. Replace secrets with `<REDACTED>`, build loops against environment variables so
credentials stay in the environment, and quote only the signal-carrying lines of a trace -
captured requests carry auth headers. If the redacted output is not enough to diagnose the
bug, say so and ask.

### Phase 1 - Build a loop that goes red

**This phase is the skill.** Everything after it just consumes the signal. Spend
disproportionate effort here; without a loop that goes red, reading code will not save you.
`skills/diagnose-loop/red-loops.md` is the menu of ways to build one - read it when a
failing test at the seam does not reach the bug.

**Done when** you can name **one command** you have already run, showing the invocation and
its redacted output, that is:

- **Red-capable** - it drives the real code path and asserts the reported symptom, so it can
  go red on this bug and green once fixed. Not "runs without erroring".
- **Deterministic** - same verdict every run, or a pinned high reproduction rate.
- **Fast** - seconds.
- **Runnable unattended.**

Reading code to build a theory before that command exists is the exact failure this skill
prevents. No red-capable command, no Phase 2.

**Cannot build one?** Say so, list what you tried, and ask for an environment that
reproduces it, a redacted artifact, or permission to instrument. Record it with
`loop doubts add` so it does not evaporate.

### Phase 2 - Reproduce, then minimise

Run the loop and watch it go red. Confirm it produces the symptom *reported*, not a
different failure nearby - the wrong bug gets the wrong fix - that it repeats, and capture
the exact symptom so later phases can check the fix addresses it.

Reports and unattended fixes clear `skills/diagnose-loop/repro-and-verify.md` first: the
repro bar, the ownership gate, and verify-existing-fix mode for `skills/issue-triage/SKILL.md`.

Then shrink: cut inputs, callers, config, data and steps one at a time, re-running after
each. Done when every remaining element is load-bearing - removing any one turns the loop
green. The minimal repro shrinks Phase 3's hypothesis space and becomes Phase 5's
regression test.

### Phase 3 - Hypothesise

Generate **three to five ranked hypotheses before testing any of them** - generating one
anchors you on the first plausible idea. Each must be falsifiable: "if X is the cause, then
Y makes the bug disappear." A hypothesis with no prediction is a vibe.

Show the ranked list before testing. Domain knowledge re-ranks it instantly ("we deployed a
change to #3 yesterday") - cheap checkpoint, large saving. Do not block on it; proceed with
your ranking if nobody answers.

### Phase 4 - Instrument

Every probe maps to a prediction from Phase 3, one variable at a time. Prefer a debugger or
REPL - one breakpoint beats ten logs; otherwise put targeted logs at the boundaries that
distinguish the hypotheses, never log-everything-and-grep. Tag each with a unique prefix
(`[DEBUG-a4f2]`) so cleanup is one search; untagged logs survive forever.

**Performance regressions branch here.** Logs are the wrong tool: establish a baseline - a
timing harness, a profiler, a query plan - then bisect. Measure first, fix second.

### Phase 5 - Fix, with a regression test

Write the regression test **before** the fix, if there is a correct seam for it. The fix
follows `skills/diagnose-loop/fix-discipline.md`: when a guard is a fix, every site,
failed premises, refuted hypotheses, and measuring slow alerts first.

A correct seam exercises the bug where it actually occurs. A single-caller unit test for a
bug that needs two callers interacting gives false confidence.

No correct seam is **the finding**: the architecture is preventing the bug from being locked
down. Record it as a doubt or a note for the next architecture pass rather than writing a
test that cannot fail.

Otherwise: turn the minimised repro into a failing test, watch it fail, fix, watch it pass,
then re-run the Phase 1 loop against the original un-minimised scenario. `skills/tdd/SKILL.md`
is the bar the test clears.

### Phase 6 - Close out

- The original repro no longer reproduces - re-run the Phase 1 loop.
- The regression test passes, or the missing seam is recorded.
- Every `[DEBUG-...]` probe is removed - search the prefix.
- Throwaway harnesses are deleted, or moved somewhere clearly marked.
- **The correct hypothesis is written down** - commit message and `loop record memory` -
  so the next person inherits the finding instead of repeating the diagnosis.

## Continuation

Fixed and green -> the active task resumes; `loop session-end` carries the finding. No loop
buildable without access, an environment, or a captured artifact -> Stop Condition: say what
you tried and what you need, recorded with `loop doubts add` (`docs/CONTINUATION.md`).

## Output

1. The loop - the one command, and its output going red
2. The minimised repro
3. The ranked hypotheses, and which survived
4. The fix, and the regression test that failed before it
5. Confirmation the probes are gone and the original repro is dead
