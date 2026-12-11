# Build gate

Reference for `skills/skill-scout/SKILL.md`: the last check before the scout recommends
**Write**. A new skill costs routing, an audit entry, a tier and a description every
session pays for, so it has to earn them.

## Three questions

Build a new skill only if all three answers are yes:

1. **Needed twice.** The need has come up at least twice: two sessions, two requests, or
   one request plus a known recurring job. One-off work is not a skill.
2. **More than 20 lines of logic.** The method has real steps, branches or checks, more
   than a paragraph of guidance. A trivial helper does not need a skill around it.
3. **A real trigger.** A phrase a user would actually say, or a chain stage that would
   select it. If you cannot write three to five example requests in different words,
   there is no trigger yet.

## Any "no": not a skill

| The answer | It becomes |
|---|---|
| Needed once | The work itself. At most a memory note at session end |
| 20 lines of logic or fewer | A rule of a line or two in the skill that owns the area, through `/revise-skill` |
| Reference material with no trigger | A sibling file of the owning skill, or a `docs/shared/` doc, behind one pointer line |
| Deterministic logic | A script or a check under `scripts/`, with a test |
| Not concrete yet | The scout's **Defer**: a `DOUBTS.md` entry |

## When all three are yes

- One skill is one family of triggers. A target with several intents a user would ask
  for separately is split; build the first one.
- Overlap with an existing skill means extending it (the scout's **Extend**), not a
  second skill. If both are kept, the new skill states the difference in one sentence.
- Write three to five example requests worded unlike the triggers; they go into the
  routing test.
- Rules two skills both need go in one shared file that both point at, never pasted
  twice.
- A new skill starts at `library` tier. One proposed from learned patterns also needs
  the curator's measured eval uplift (`skills/learn-curator/SKILL.md`).
- It stays a draft until it has run end to end once
  (`skills/revise-skill/skill-quality.md`).
- Retire a skill unused for 30 days only with a person's agreement.

Adapted from gbrain skills/skill-creator/SKILL.md and skills/skillify/SKILL.md, and pstack skills/poteto-mode/playbooks/authoring-a-skill.md (gbrain and pstack, MIT); see THIRD_PARTY_NOTICES.md.
