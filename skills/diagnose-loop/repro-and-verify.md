# Repro and verify

Reference for `skills/diagnose-loop/SKILL.md` Phases 2 and 5, and for the
verify-existing-fix mode that `skills/issue-triage/SKILL.md` hands over to. A bug that
came from a user report, or that will be fixed unattended, clears this bar before any fix
is written. With no confirmed repro, no fix is written.

## Gates before any work

Re-read the report and its thread just before starting.

- **Ownership.** A person has claimed the fix, given a concrete plan, or asked someone to
  implement it: stop, and do not race them. A bot that summarises, looks up logs or posts
  a hypothesis is evidence, not an owner. Judge the action asked for, not who is present.
- **Existing fix.** An open PR or a commit that plausibly fixes the report switches the
  run to verify-existing-fix mode (below). A claim with no commit or PR behind it is not a
  fix.

## The repro bar

1. Name the correct end state and the broken end state before acting. An expected dialog,
   a loading state or a setup step is not the bug; the end state that tells correct from
   broken is.
2. Confirm you are driving the right app, workspace, account, data set and build, by a
   stable marker rather than a familiar title.
3. Drive the reported path through the real interface (UI, CLI or API) to where the two
   end states diverge, and observe the broken one.
4. Reset enough state that the second attempt is independent, repeat the same path, and
   see the same broken end state again. Seen once is not reproduced.
5. Cross-check one real state value read-only: a row, a file, an API response.
6. Never inject or force the symptom. Fixtures and flags may arrange the preconditions;
   the symptom itself comes from the real path. Inspecting state confirms, never creates.

Keep the steps, a capture of the broken end state, and the state value. Redact before
anything leaves the machine (`AGENTS.md` #6) and keep captures out of source control.

| Outcome | Meaning | Next |
|---|---|---|
| Reproduced | The bar held twice | The fix may start (Phase 5) |
| Could not reproduce | The path ran within the repro budget without the broken end state | Report the steps tried; no fix |
| Blocked | A capability is missing: an environment, an account, data, a way to drive the interface | Name the missing capability, `loop doubts add`; no fix |

No confirmed repro means no authored fix: not a guard, not a speculative patch.

**Translated evidence.** When the reported environment cannot be reached (another OS,
device or tier), restate the defect without platform nouns and reproduce that. Label the
result translated evidence, never "exact repro", and say what differs.

## After-evidence

After-evidence comes from the running app on the patched build: the same path, twice, the
broken end state gone and the correct one in its place, and the same state value
cross-checked. A compile, a passing unit test, a review or a plausible diff is not
after-evidence. Then smoke the area around the change: nearby states, inputs, permissions
and failure paths.

## Verify-existing-fix mode

Used when an open PR or a commit may already fix the bug, including when issue-triage
hands one over. The existing artifact owns the fix: verify it, never edit it, never write
a competing patch, never open a replacement PR.

1. Choose one artifact: an open PR whose code addresses the symptom, a merged PR, or a
   merged commit. With several, take the one linked from the report or tracker, else the
   closest to the affected code, and say why.
2. Work in an isolated worktree (`git worktree add <temp-dir> <revision>`), never over the
   user's changes. Record the baseline revision, the patched revision, the PR or commit,
   and the build and environment inputs both runs share.
3. Baseline: the PR's base branch, or for a merged fix the revision just before it. Show
   the bug twice there with the repro bar. Not twice: there is no baseline, and no claim
   about the fix is made.
4. Patched build, same environment and data, same path: the bug is absent twice and the
   correct end state appears both times, observed in the running build.

| Outcome | When | Report |
|---|---|---|
| Confirmed | Bug twice on the baseline, absent twice on the patched build | Link the artifact with before and after; no new PR |
| Insufficient | The bug appears on both builds | Link the artifact and say it did not resolve the symptom; no competing patch |
| Inconclusive | No baseline repro, the patched build will not run, or the evidence misses the end state | Name the half that could not be measured; claim nothing |

Clean up: stop both builds, then `git worktree remove <temp-dir>` (never `--force`; if it
refuses, report it). The user's work is never discarded.

Adapted from pstack/automations/benny/skills/reproduce-and-fix-issues/SKILL.md and pstack/automations/benny/skills/reproduce-and-fix-issues/references/verify-existing-fix.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
