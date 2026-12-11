# Refactor protocol

Reference for `skills/code-simplifier/SKILL.md`. The structure changes; the behaviour does
not. Use it only inside an explicit refactor task - one whose scope names the restructure -
never as a drive-by inside a feature or a fix (`AGENTS.md` #9). If the work turns up a
missing feature or a real bug, split it out: land the structural change first, against the
pin, and route the rest to its own task.

## 1. Pin the behaviour first

Before any structure moves, write a characterization test, snapshot or equivalence harness
that captures what the code does today, including its odd cases. A typecheck or a lint run
is not a pin: both pass on code that now does something else. A characterization test is a
new test, never an edit to an existing one (`AGENTS.md` #10).

## 2. Name the missing structure

Say what the code lacks - a state machine instead of synced flags, a lookup table instead of
a repeated switch, a typed model instead of loose parameters - and what the module layout
would be if built today. The reshape must delete branches or invalid states; one that only
adds indirection is not worth making. Clear, local, boring code stays as it is.

## 3. Subtract before you add

Delete dead code, collapse one-caller wrappers, drop redundant validation and remove orphan
references before introducing the new shape. Then make the smallest change that reaches the
target shape. A speculative cleanup that "might help" is reverted.

## 4. Migrate callers and delete the old API in one wave

- **Internal** (every caller is in this repo): move every caller to the new API and delete
  the old one in the same change. No alias, shim, re-export or parallel old-and-new path.
  Search strings, docs, config and back-references too: renames miss them silently.
- **External or published**: deprecate per `skills/api-design/SKILL.md`; never delete here.
- **Tests**: update tests to assert the new contract. A test that pinned only the old
  internals is deleted only when the task's `files:` names it, and never to reach green.
- **Workaround comments** that `comment-analyzer` flagged: reshape the code (rename,
  extract, a type) so the comment is no longer needed, then delete it. Fix the root cause in
  scope; never add a guard that hides the symptom. A constraint comment is encoded as its
  cheapest check - a type, an assertion, a test or a lint - and the check is reported.

## 5. Prove equivalence

Run the pin on the real artifact, not "it compiles". For a larger reshape, add an
equivalence check: a script that diffs old and new outputs over the same inputs, or a
recorded baseline replayed against the new code.

## 6. Keep it only if reader load dropped

Re-run the 30-second test from the skill's Loop step 2. If no layer or piece of state went
away, revert the reshape in full: success is lower reader load, not a different shape.

Order the work as subtraction, then the reshape, then any follow-on cleanup, each step green
before the next.

## Report

The structure that changed, the pin it was held against, the equivalence proof, the
reader-load delta (layers and state removed), and what was reverted. No new behaviour.

Adapted from pstack/skills/poteto-mode/playbooks/refactoring.md, pstack/skills/principle-migrate-callers-then-delete-legacy-apis/SKILL.md, pstack/skills/principle-minimize-reader-load/SKILL.md and pstack/skills/no-comments/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
