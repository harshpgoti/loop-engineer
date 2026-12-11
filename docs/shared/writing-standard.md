# Writing standard (shared)

Single copy. It covers prose a person reads: docs, reports, handoffs, PR bodies and commit
messages. Chat replies follow `docs/shared/concise-output.md`.

## One mode per doc

Split a doc that mixes modes, and link the parts.

- **Tutorial:** learning by doing. Every step shows a visible result.
- **How-to:** steps to one goal, for a competent reader.
- **Reference:** facts for lookup. Dry and complete.
- **Explanation:** why: context, constraints, alternatives. Opinion belongs here only.

## Sentences

- Write one instruction per sentence. Split an instruction past about 20 words, and other
  sentences past about 25.
- Put the condition or warning before the step it guards.
- Write to "you", in the present tense and the active voice.
- Use the real file, flag, command or symbol name.

## Global English

- Keep "only" and "not" next to the word they change.
- Make each "it", "this" and "they" point at one thing.
- Give each thing one name, and use that name everywhere.
- Avoid idioms, Latin abbreviations and metaphors.
- End sentences with periods. Do not join them with semicolons or em dashes.

## AI tells to cut

- Filler words: additionally, crucial, delve, enhance, foster, landscape, pivotal, showcase,
  testament, underscore, leverage, utilize.
- "Not just X, but Y", lists forced into threes, and "serves as" where "is" works.
- Vague attribution such as "experts say". Name the source or delete the claim.
- More than one hedge on a claim, and a closing paragraph with no specific fact or plan.
- Trailing "-ing" phrases, abstract nouns (paradigm, north star), decorative emoji, and
  chatbot openers or closers.

## A PR body is a briefing

A reviewer reads it in under a minute. Link logs and metric tables instead of pasting them.

- **Why:** the problem, in one or two sentences.
- **What changed:** the behaviour, not the file list.
- **Scope:** what is in, and what is deliberately out.
- **Tradeoffs:** what was given up, and why.
- **Blast Radius:** what outside the diff could break, and how you checked it.
- **Verification:** the commands you ran and their results.

## Counts

A count of files, tests, skills or words must be true at the commit that lands it. Give the
command that regenerates it, for example "<N> skills (`python scripts/skill_audit.py`)".

Adapted from pstack/skills/technical-writing/SKILL.md, pstack/skills/unslop/SKILL.md and gbrain/skills/reports/SKILL.md (pstack and gbrain, MIT); see THIRD_PARTY_NOTICES.md.
