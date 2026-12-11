# Enforcement ladder

Reference for step 2 of `skills/hookify-rules/SKILL.md`. Read it before designing a
rule, and when sweeping a repo for the mistakes agents keep making. A rule file is one
rung of this ladder, and rarely the highest one that works.

## Assume every contributor is an agent

An agent sees only the files it opened, copies the nearest example, and takes the
shortest path that compiles. Shape the repo so that a change which looks right from one
file is right for the whole repo. A rule the agent never loads protects nothing.

## Find the mistake classes

Read recent commits, reverts, review comments, the agent instruction files and the
comments that explain workarounds. Group the mistakes into classes. A class counts once
it has happened twice; one occurrence is a note, not a rule.

## Fix at the highest level that works

| Level | What it does |
|---|---|
| 1. Architecture | Removes the way to make the mistake: one owner per piece of state, one supported way per task, internals hidden so the wrong import fails, one source of truth instead of hand-synced lists, old ways deleted so nobody copies them |
| 2. Types | The bad state cannot be written |
| 3. A check whose error names the fix | A lint, a CI check or a blocking hook from this skill; the message names the file, type or function to use instead |
| 4. Behaviour test | Fails when the behaviour breaks, passes when only internals change |
| 5. Docs, rules or a warn-only hook | Last, and only for judgment calls: nothing fails when an agent skips them |

Record the level picked and why each higher one did not work.

## Prove and ratchet

- Show each new check failing on a real past mistake (the commit or transcript where it
  happened) before trusting it. This is the skill's positive case, on real history.
- Run the same command locally and in CI.
- Ratchet: when the pattern is already common, fail only when a change adds another.
  The list of existing sites may only shrink.
- An exception sits on the offending line with a reason, an expiry date and a person's
  approval. An agent never approves its own exception.

## Keep the rule-to-enforcer table

Keep one table, in the rules location from step 3 of the skill, that pairs each rule
with what enforces it:

| Rule | Enforcer | Level | Proven on |
|---|---|---|---|
| <one-line rule> | <path of the hook, lint, test or type> | <1-5> | <commit or transcript> |

- A repeat of a rule that is written down but not enforced escalates: fix it one level
  higher in the same change.
- Once a check enforces a rule, delete the prose that stated it; the check is the
  documentation. Keep a security, operational or policy rule in prose until its check
  exists and passes.
- A lesson that needs judgment stays prose: make it prominent and pair it with an example
  of the failure.
- Drop the row once the mistake can no longer happen.

## Weak existing tests

A test that still passes when the behaviour it checks breaks, or fails when only the
internals change, is a finding for `skills/pr-test-analyzer/SKILL.md`. This pass never
edits or deletes an existing test (`AGENTS.md` #10).

Adapted from pstack/skills/correct/SKILL.md, pstack/skills/principle-encode-lessons-in-structure/SKILL.md and pstack/skills/no-prose/SKILL.md (pstack, MIT); see THIRD_PARTY_NOTICES.md.
