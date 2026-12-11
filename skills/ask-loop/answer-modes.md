# Answer modes

Reference for `skills/ask-loop/SKILL.md`. Pick the mode from the shape of the question.
Every mode is read-only, and every claim in it is cited.

| The question is... | Mode | Main source |
|---|---|---|
| "how does X work", "where does this live", "which layer owns it" | How | product code, through a read-only subagent |
| "why does the code do X", "why did this change" | Why (code) | git history |
| "why did we pick X" | Why (plan) | `DECISIONS.md` and the step files, as SKILL.md describes |
| "explain X to me", "help me understand X" | Explain | How and Why, combined |
| "should we do X or Y", "are we sure about X" | Investigation | code and plan, with a tradeoffs table |
| "how did X evolve", "when did we change our mind on X" | Lineage | decisions, retirements, session history, git log |

## How: a read-only subagent

- If only the scope is unclear, state your reading in one line and proceed. The user can
  redirect.
- When the answer needs more than a few files of product code, hand the exploration to
  one read-only subagent where the host has them, with this brief: explain the area so a
  senior engineer new to it could start working in it confidently - its architecture,
  its runtime flow, and where things live. Without subagents, do the same reading inline.
- Present its answer with light edits only. Open any file it cites before you repeat a
  `path:line` detail from it.
- This mode also covers placement, ownership and layering questions.

## Why from git history

For a code-level why, answer from the record, not from reading the code:

- `git log -S "<identifier>" --oneline`, `git log --follow -p -- <path>` and
  `git blame -L <start>,<end> <path>` find the commit that introduced the code and each
  later change. Read their messages, and the PR or issue discussion when it is reachable.
- Cite commits by short hash. Name people only in the chat answer, never in a saved
  answer file.
- Mark your own inferences as inferences, and say what the record does not answer.
- When a commit message and `DECISIONS.md` disagree, report both: that is drift.

## Explain

- Start with a plain definition of the thing, then tie it to this product.
- Give the smallest complete answer first, a sentence or two, then stop. Add layers when
  the user asks.
- For three or more moving parts, build the picture in steps: A to B, then redraw with C
  added, rather than one diagram holding everything.
- No quizzes, no pacing theatre, no framing labels such as "the key insight".
- Keep the hedges from Why intact. They are findings, not style.

## Investigation

Shape the answer as Overview, Key concepts, How it works, Where things live, Gotchas. When
the question is a choice, add a tradeoffs table (option, gains, costs, evidence) and give
your recommendation with its reasons. Push back when the premise is wrong. If the
investigation leads to a change, hand back: the change belongs to `/revise-plan` or
`/develop-product`.

## Lineage

Trace one idea through seven buckets. Each is cited, or labelled as a gap:

1. First mention: quote it exactly, with its session or file.
2. Best articulation: the clearest statement of it.
3. The current live version, with a confidence of high, medium or low.
4. Reversals: the `Supersedes:` chain in `DECISIONS.md`
   (`skills/recursive-decision-ledger/SKILL.md`).
5. Contradictions: two live sources that disagree now. Keep these apart from ordinary
   change over time.
6. Abandoned branches: `plan/RETIRED.md`.
7. Related ideas.

Sources: `loop session "<term>"`, `loop recall --query "<term>"`, `DECISIONS.md`,
`plan/RETIRED.md` and `git log`. A missing step is labelled as a gap, never filled with
a plausible story.

## Source precedence and absence

- For what was decided, when sources conflict: what the user said > compiled records
  (`DECISIONS.md`, plan files) > the timeline (session history, `EVIDENCE_LOG.md`, git
  log) > external sources. For how it works now, the built code wins. Cite both sides of
  a conflict; never pick one silently.
- An empty search is not proof of absence. Before saying "the plan never mentions X",
  try synonyms, the product's own terms (`loop glossary`), the exact identifier, and a
  second store. A failed or capped search says nothing: say "showing the first N" and
  narrow the query.
- Open the source before asserting a detail. A non-trivial detail about a decision, a
  component or a number comes from a file opened for this answer, not from memory or an
  earlier summary. Say "let me check", then read: the pointer first, then the whole file,
  then its linked neighbours, and stop as soon as the question is answered.

Adapted from pstack skills/how, skills/why, skills/teach and skills/poteto-mode/playbooks/investigation.md, and gbrain skills/idea-lineage, skills/query and recipes/retrieval-reflex.md (pstack and gbrain, MIT); see THIRD_PARTY_NOTICES.md.
