# Wrong claim

Reference for `skills/revise-plan/SKILL.md` when the user disputes something the agent
said ("that's wrong", "where did you get that", "I never said that") rather than
correcting the plan itself. The plan edit, if one follows, runs through the normal Loop.

## 1. Answer before anything else

1. Acknowledge it without defending: "You're right, I got that wrong." No explanation
   comes before the acknowledgement.
2. Quote the wrong claim exactly as it was said, so the user sees which one you mean.
3. State the correct fact in the user's words.

"Noted, I'll remember that" is not a correction. The error came from somewhere; find it.

## 2. Trace the store that held it

Search with the claim's distinctive terms (`git grep -n "<terms>"` for exact tokens, then
`loop session "<terms>"` for past sessions), in this order:

1. Memory and state: `memories/MEMORY.md`, and the progress, decisions and doubts of the
   record (`loop entry --find "<terms>"`; `HANDOFF.md`, `CURRENT_STATE.md`, `DECISIONS.md`
   and `DOUBTS.md` in an older workspace).
2. Always-loaded files: the workspace `AGENTS.md`, adapters such as `CLAUDE.md`, and
   `CONTEXT.md`. A vague line here reaches every session and seeds the same error again.
3. Plan and spec files, tasks, gates and evidence: `plan/`, the active feature's `spec.md`,
   and the tasks, gates and findings of the record (`loop entry --find "<terms>"`).
4. The product code and its git history, when the claim was about what is built.
5. None of the above: a hallucination. Name the partial signal it was built from - a
   similar name, a stale session summary, another sub-product's file.

## 3. Classify the origin

| Origin | What it means | Where the fix lands |
|---|---|---|
| MEMORY | The wrong fact is in memory or state | Edit that line; note the date and "user correction" |
| CONTEXT-FILE | A misleading line in an always-loaded file | Its source. A generated or installed copy (skill routers, `.agents/skills/` from `loop update`) is fixed where it is generated; a hand edit there is lost on the next install |
| PLAN | Wrong in a plan, spec, decision or task file | The normal Loop via `skills/revise-plan/routing.md`, with `loop record decision` |
| STALE | It was true and no longer is | Update the source; supersede the old decision, or retire it with `loop plan-reconcile retire` |
| CROSS-SCOPE | A fact about one sub-product applied to another | Both scopes under `plan/products/` |
| HALLUCINATION | No store holds it | Nothing to edit; record an observation (section 5) |

## 4. Fix at the source, then look for copies

- The fix lands in the store that held the error. Correcting only the chat answer, or
  only memory when the plan holds the error, brings it back next session.
- Grep the whole workspace for the claim's exact terms and fix every copy, not the first
  one found. When a plan file changed, run `loop plan-reconcile check`.
- If the correction shows a fact missing from memory or an always-loaded file, add it
  there, so the next session does not re-derive it wrong.
- Enumerative claims ("all tasks are done", "we have three agents") are never made from
  session memory. Read the owning file (`TASKS.yml`, `plan/PRODUCT_MAP.md`) and count.
- For tasks, `loop entry --open --kind tasks` lists the ones not done and counts them.

## 5. A hallucination becomes an observation

There is no source to fix, so the lesson goes to `skills/learn-curator/SKILL.md`: record
an observation (`observe()` in `scripts/learning_candidates.py`) with the pattern, the
seed signal, one verbatim example and the session id. It becomes a standing rule only
through the curator's gate (three or more sessions, then a person's approval). Never
write a standing rule from one hallucination.

## 6. Record the correction

Every wrong claim, a hallucination included, is one line in the correction log:

```bash
loop correct "<the wrong claim, in one line>" --class <slug> --source revise-plan --evidence <path:line>
```

Name the class for the kind of mistake, not the topic (`stale-decision`, `cross-scope-fact`),
and reuse a class already in `.loop/corrections.jsonl` when it fits. Leave out `--evidence`
when no store held the claim. When the class has been seen twice and no check covers it, the
command says so: hand it to `skills/hookify-rules/enforcement-ladder.md`, which turns it into
a check where a command can catch it (`docs/FACTORY.md`).

## 7. Report

```text
Error: <the wrong claim, quoted>
Root cause: <MEMORY | CONTEXT-FILE | PLAN | STALE | CROSS-SCOPE | HALLUCINATION>
Source: <path:line, or "no source - built from <partial signal>">
Fixed: <what changed, where>
Propagation: <other copies fixed, or "none found">
Recorded: <the C- id loop correct printed>
```

Adapted from gbrain skills/correction-pipeline/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
