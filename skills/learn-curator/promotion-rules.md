# Promotion rules

Reference for `skills/learn-curator/SKILL.md`: how an eligible candidate is written up,
filtered and triaged, and what is checked before it can become a workspace skill. The
promotion gate itself (three sessions, 0.8 confidence, no sensitive data, a general
pattern) is unchanged.

## The learned-pattern record

Write each candidate up in this shape, in the digest (`plan/LEARN_DIGEST.md`) and in the
Stop Condition that surfaces it:

```markdown
### <short pattern name>

- Confidence: candidate | recurring | strong
- Applies when: <conditions that must all be true>
- Does not apply when: <risk boundaries: security, privacy, data, billing, migrations>
- Example signal: <a verbatim span from an observation that identifies the pattern>
- Source: <observation fingerprints and session ids; never a person's name>
- Destination: decision | doubt | CONTEXT.md convention | memory | skill
```

- `candidate`: one or two observations. Not surfaced yet.
- `recurring`: passes the curator's promotion gate. Surfaced.
- `strong`: recurring, narrow, low-risk, and confirmed again after it was promoted.

## The six-month filter

A candidate that passed the gate is surfaced only if all three also hold:

1. It will still hold in six months. Hashes, versions, counts and one-off dates drift.
2. It would change what a future agent does. Read the destination first and drop what
   it already says clearly.
3. It routes to something in use: a skill the sessions ran, a file the plan owns, or a
   convention in `CONTEXT.md`.

A candidate that fails stays an observation. Nothing is deleted.

## Accepted, Rejected and Backlog

Triage the candidates of one run into three lists in the digest:

- **Accepted**: the problem, the proposal and the destination. Staged as SKILL.md
  describes and applied only after the user approves, through `/memory-review` or the
  command that owns the destination.
- **Rejected**: each with its reason (already said, a one-off, drifts, a per-product
  fact, sensitive). The reason stays in the digest, so the next run does not surface the
  candidate again without new evidence.
- **Backlog**: anything a lint, hook, test or script could enforce. It goes to
  `skills/hookify-rules/SKILL.md` or a `TASKS.yml` entry, not into prose.

No skill, rule or memory file changes before approval. This skill never pushes and never
opens a PR.

## Quotes are verbatim substrings

- Quotation marks go only around text that appears exactly in the observation's
  `evidence` or in the cited session. Check it mechanically: after collapsing whitespace,
  the quoted span is a substring of its source.
- A span you cannot reproduce exactly is paraphrased without quotation marks.
- Never tidy a quoted user correction. Its wording is the evidence.

## Merge only on one shared mechanism

Two candidates, or a candidate and an existing rule, merge only when they describe one
mechanism: the same cause and the same fix. A shared topic, similar wording or the same
file is not enough. Ask whether the second adds a new mechanism, example or boundary:

- yes: keep both, and state the difference in one sentence;
- no: fold its evidence into the first and keep one record. List the merged
  fingerprints under Source, so the history stays traceable.

## Privacy lint before a workspace skill

Before a candidate is proposed as a skill, or copied into anything shared:

1. Replace real names of people, companies, customers and deals with roles or
   placeholders (`the user`, `the reviewer`, `acme-example`).
2. Remove private paths, internal URLs, channel names, emails and phone numbers,
   including in examples and trigger phrases.
3. Run the secret pre-check (`SECRET_PATTERN` in `scripts/learning_candidates.py`) over
   the whole draft.
4. Read the draft once by hand. A regex misses proper nouns.

A draft that fails stays in `.loop/pending/` and is not proposed. The skill bar is
unchanged: a person's approval plus two recorded eval runs that show an uplift.

Adapted from pstack skills/poteto-mode/references/bugbot-triage.md (learned-pattern format) and skills/reflect/SKILL.md, and gbrain skills/concept-synthesis/SKILL.md, skills/skillpack-harvest/SKILL.md and skills/maintain/SKILL.md (pstack and gbrain, MIT); see THIRD_PARTY_NOTICES.md.
