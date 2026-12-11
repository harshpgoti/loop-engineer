# Eval harness: mining cases from corrections

Used by `skills/eval-harness/SKILL.md`. A case mined from a real correction tests what users
actually asked for and what actually went wrong; a case written from the spec tests only
what the skill promised.

## 1. Find the windows

- Source: the Corrections bucket of `skills/conversation-analyzer/SKILL.md`, or a
  correction the user just made in this session. Mine the active workspace only.
- For each hit, take the window: the user's ask, the agent's output, and the two turns
  after it. Corrections live in those two turns.
- **A user correction is the gold signal.** It is a real, observed failure.
- No correction found: say so, with the sources checked and the number of windows scanned,
  and stop. Never invent "typical" cases. A case written from the spec alone is labelled
  `spec-derived`; a mined case is labelled `history-backed` and cites its window.

## 2. Write the case

Each correction becomes one hard-fail case:

```markdown
### case-<n> [history-backed: <session or date>]
input: <the ask, rewritten onto placeholder names>
expected_behavior: <what the user said it should have done, stated so a check can decide it>
failure_mode_to_catch: <the mistake the correction named>
hard_fail: true
```

Rewrite every person, company and record onto placeholders before the case is added. A case
keeps its shape and its failure mode, never its real entities.

## 3. Add it and report it; never add it silently

Add each de-identified case to the suite (`.agents/evals/<feature>.md`), and list it in the
report with its source window: the session or date, and the turns it came from. No case is
added without that line. Mining never edits a SKILL.md, a prompt or a threshold.

## 4. Tag every failure

Tag each mined failure by its cheapest durable fix:

| Tag | Signal | Durable fix |
|---|---|---|
| `codifiable` | the model keeps handling the same input shape (a date, a slug, a parse) | deterministic code plus a permanent test; the model stops being the fix |
| `prompt-fixable` | tone, format, or an omission the skill or prompt could state | an eval case, then one prompt change through `skills/harness-optimizer/SKILL.md` |
| `spec gap` | users keep asking for something the spec never promised | a doubt or a plan revision for the user, not a case |
| `routing miss` | the skill fired on the wrong request, or failed to fire | a routing case and a signal change in `manifests/skill_triggers.json`, not a behaviour case |

Every fixed failure becomes a permanent check, so the deterministic share of the suite rises
over time. A mined failure is logged and tagged, never dropped.

Adapted from gbrain/skills/skill-autobench/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
