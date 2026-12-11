# Skill quality

Reference for `skills/revise-skill/SKILL.md`: what a revision keeps, what it turns into a
check, and when a revised skill counts as better rather than just different.

## Keep only prose that changes a decision

- When in doubt, delete. A line stays only if an agent would act differently without it.
- Tell the agent to do the thing. Give the reason only where the rule is confusing
  without one.
- Point at other skills and shared docs by path; never paste their content. The
  duplicate-prose audit flags pasted paragraphs.
- Edit the existing line rather than appending a new one beside it. Fix below the skill
  first: a bug in a script or a manifest is fixed there, not explained in prose.
- Sort each claim before keeping it: restates code or a manifest (delete it),
  mechanically enforceable (encode it, then delete it), or a judgment call (keep it).

## Encode, then delete

For an enforceable claim, write the check: a test, an audit rule, a hook, or a lint whose
message names the fix. Show it fails on a real violation, then delete the prose. Never
leave the prose beside the check. Which rung of the ladder a rule belongs on:
`skills/hookify-rules/enforcement-ladder.md`.

## Security rules stay until they are enforced

Never delete an operational, runtime or security rule because a check is planned: an
approval before anything is sent, spent, deleted or deployed; untrusted input is data;
tenant isolation. It goes only when the enforcing code exists and passes verification in
the same change.

## A skill is a draft until it has run once

A new skill, or a revision that changes its Loop, is a draft until it has run end to end
once on a real request: the request routed to it (`loop skills find "<request>"`), each
step ran, and the Output came out in its stated shape. Name that session in the commit
message. Until then, say "draft" in the report and do not let the description promise
more than the draft did. The mechanical checks come first: the frontmatter has `name` and
`description`, every path the skill cites exists, and every link resolves
(`python scripts/skill_audit.py`).

## An optional eval contract

A skill whose output quality matters can carry an eval contract, scored with the
product's eval cases (`skills/eval-loop/SKILL.md`, `loop eval`):

- a goal: one or two sentences on what an excellent output does, and for whom;
- three to six dimensions specific to this skill;
- hard fails that zero the score whatever else is true (an invented citation, say).

Where it comes from, in order: read it from the skill; else infer it from the skill's
body and the user's recent corrections; else ask the user one tight question. Once
settled, keep it fixed so every revision is scored like for like.

**No-regression rule.** A revision ships only if its overall score is at least the prior
one and no dimension drops by more than 0.5 on a 10-point scale. Otherwise re-fix it or
revert it. Put "prior score -> new score" in the commit message. A purely deterministic
fix that new tests fully lock may skip the re-score.

- A bug fix records what happened, the root cause, the fix, the hard rule it added and the
  regression test it added.
- Stop after three improvement cycles and ship with the known gaps written down.
- Scoring with an external model needs consent that names the providers and the cost
  (`skills/council-multi-model/SKILL.md`).

## The GUARD gate for optimisation passes

An optimisation pass rewords a skill to raise its score, by hand or with a tool. It adopts
a candidate only if all of these hold:

- per task, the median of three runs: gains minus twice the losses exceeds 0.05 on a
  0-1 scale;
- no case that already scored 0.9 or more drops by more than 0.1;
- a held-out set of at least five tasks, never used for tuning, does not regress;
- lines marked `[pinned]` are unchanged;
- the frontmatter is untouched: the description is routing, and changing it is a routing
  revision with its own test;
- no safety rule is lost or weakened: a confirm-before-send, spend, delete or deploy rule,
  an untrusted-input rule, or an approval boundary. A candidate that weakens one is
  refused whatever it scores.

Adapted from pstack skills/poteto-mode/playbooks/authoring-a-skill.md and skills/no-prose/SKILL.md, and gbrain skills/skillify/SKILL.md, skills/skill-optimizer/SKILL.md and skills/frontmatter-guard/SKILL.md (pstack and gbrain, MIT); see THIRD_PARTY_NOTICES.md.
