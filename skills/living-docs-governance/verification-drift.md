# Verification drift

Reference for `skills/living-docs-governance/SKILL.md`. Read it when a verification
artifact may no longer describe the code: a contract test, golden case, eval suite,
schema check, runbook check or formal model. A check that keeps passing on code that no
longer exists is the dangerous case, because it looks like proof.

## Edit scope

Edit only the verification artifact. Never change product code in this pass: a broken
promise is a finding, filed as a task or a doubt. An update to an existing test follows
`AGENTS.md` #10: it is made because the code changed shape or the promise changed on
purpose, never to reach green, and it is reported.

## Pass

1. **Run it as it is.** Run each check once before changing anything and record the
   result. A pass says the old description still holds, not that the code is right. A
   failure can be drift or a bug; do not decide yet.
2. **Read every change to the covered code** since the check was last confirmed (its
   recorded sync commit, or the last commit that touched the check: say which). Include
   code that moved or was renamed, and new code that writes the state the check guards.
   Classify each change:

   | Class | Meaning | What changes |
   |---|---|---|
   | No effect | Formatting, comments, paths the check does not cover; judged against the check, not the commit message | Nothing |
   | Shape drift | A step split in two, a branch added, a new path to guarded state, a value range changed | The check's model, harness or fixtures |
   | Promise changed on purpose | A doc comment, test, changelog, commit message or `DECISIONS.md` entry says so | The property; record old wording, new wording and the evidence |
   | Promise may be broken | The code changed and nothing says the promise did | Nothing yet: a bug candidate |

3. **Update from the code, not from the result.** Write the update from reading the code,
   before rerunning, so a passing run cannot shape it. Keep bounds and thresholds unless
   the change makes them wrong; report any bound you reduce.
4. **Prove it can still fail.** After a pass, break the code in a scratch change the way
   the property guards against (drop the new check, reorder the new step), confirm the
   check goes red, then revert the break.
5. **Judge each failure.** Replay it against the real code step by step. A step that
   cannot happen means the check is wrong: fix it and say what was wrong. If every step
   can happen, it is a bug: name the commit that introduced it, state the harm in one
   sentence, and file it. Never weaken a property, loosen a threshold or drop a golden
   case to make a check pass.
6. **Record.** Update the check's sync commit, command and assumptions. Leave the sync
   commit of a blocked check where it was.

For a check that drives the product live (an end-to-end or golden run): a wrong
description is doc drift (fix it), working behaviour the harness cannot drive is a
harness gap (fix the harness), and broken behaviour is a product gap (report it). Keep
the evidence of each drive where cleanup cannot remove it.

## Report

One outcome per check: **in sync**, **updated**, **bug** or **blocked** (a check can be
both updated and bug). For each: the commits read, what changed in the check and why,
the break that showed it can still fail, each bug in plain words, and what the check
still does not cover. A check that passed before the update and fails after was passing
on a stale description; say so. Verification updates ship in their own change, separate
from any product fix.

Adapted from pstack/skills/maintain-formal-verification-skill/SKILL.md and pstack/skills/maintain-verification-skill/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
