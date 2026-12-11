# Fix discipline

Reference for `skills/diagnose-loop/SKILL.md` Phases 3 to 6: the rules that keep a fix
tied to evidence once the loop is red. Every shipped line traces to something observed at
runtime. A change that "might help" is a hypothesis, and hypotheses do not ship.

## Root cause, not the surface

- The root cause is the first place the system made a wrong decision, or failed to handle a
  state it should handle - not where the symptom surfaced. Ask why until the answer is a
  decision in the code.
- **A guard is a fix only when the state it handles is legitimate.** If the state should
  exist, handle it where the code broke. If it should never exist, a check at the symptom
  hides the bug: find what produced the state. Guards, retries, swallowed errors, clamped
  values and discarded state are the usual disguises.
- **Fix the pattern at every site.** Search for every place with the same fault and fix
  them in the same change, or list the ones left and why.

## When fixes keep failing

- **Two fixes on one premise failed the same gate: test the premise.** Write down the one
  sentence every failed fix assumed. Before the next fix, make an observation that would
  come out differently if that sentence were false. Look at how the failures are
  distributed, not only at their size. If one part always lands on the losing side, change
  what puts it there rather than adding a mechanism that cleans up after it.
- **Revert what a refuted hypothesis motivated.** When evidence kills a hypothesis, every
  change made because of it comes out, defensive extras included. What ships is the
  smallest change the surviving evidence justifies.
- **A repro on the wrong surface is not a pass.** Verify on the surface the bug was
  reported on: the same interface, build and environment. Inconclusive, or green somewhere
  else, is reported as that, never as fixed. A unit test shows branch behaviour, not that
  the bug is gone; `skills/diagnose-loop/repro-and-verify.md` sets the after-evidence bar.

## Artifact-first forensics

For a spinning process, a leak, a hang or a visual glitch, capture the live process
instead of theorising from source:

1. Capture a real artifact on the matching surface: a CPU profile, a heap snapshot, a
   trace, a query plan.
2. Reduce it to the smoking gun: the hot function, the retainer chain to a root, the loop
   that fires with no input. Parse a large artifact with a script (into sqlite or a
   dataframe) rather than reading it whole.
3. Prove the mechanism cheaply before believing it, with targeted instrumentation on the
   running process, one variable at a time.
4. Map it back to source: file, symbol, and the line that allocates or schedules.

The deliverable is a cited diagnosis. The fix follows in Phase 5.

## Slow, stale or timed out: measure first

An alert that says something is slow, stale, wedged, behind or timing out gets one
stopwatch measurement of the specific step it names before any code change. Measure that
one entity, not the aggregate, which hides the slow member.

- Compare the measured duration with its budget, including every call-site timeout
  override, not only the helper's default.
- Check the alert line against the authoritative threshold. A monitor may act early but
  should speak at the authoritative warn line (alert = max(act, warn)); a mismatch is a
  finding in itself.
- Tell "needs more time" from "wedged" by whether progress is moving. They have opposite
  fixes, and a raised timeout on a hung step only hangs longer.
- You are theorising when you have a root cause but no measured duration, or have revised
  the theory twice with no new measurement between.

Give a verdict before proposing a fix: the alert, its claim, the command and the measured
duration, the budget (file:line), the two thresholds, and one of false alarm on a healthy
system, needs more time, wedged, or genuine regression.

## Close out with a signal

When the deciding fact took a deep dig, propose the cheap, always-on signal that would have
shown it at first look: an assertion, a log line at the boundary, a health check, a lint
or a hook. Make it a rule through `skills/hookify-rules/SKILL.md` when the same class of
mistake has happened before; otherwise record the proposal with the finding.

Adapted from pstack/skills/poteto-mode/playbooks/bug-fix.md, pstack/skills/poteto-mode/playbooks/runtime-forensics.md, pstack/skills/principle-fix-root-causes/SKILL.md, pstack/skills/principle-attack-the-premise/SKILL.md (pstack, MIT) and gbrain/skills/measure-before-you-fix/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
