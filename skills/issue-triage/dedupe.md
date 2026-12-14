# Dedupe: search and match bands

Step 4 of `skills/issue-triage/SKILL.md`.

First: is this report already linked to an issue or an earlier verdict in `plan/TRIAGE.md`?
Then search the tracker by signature, area, trigger, symptom, version window and suspect
commit.

Band the best match, and write the band to the verdict line's `dedupe=` field:

- **confident** (a confident duplicate): the same signature, or the same area, trigger and
  symptom. It gets a drafted recurrence note.
- **possible** (possibly related): named as uncertain in the reply; nothing is drafted.
- **weak**: a loose match, named in the reply.
- **none**: no match.

A long-closed issue is a regression lead, not a live duplicate.
