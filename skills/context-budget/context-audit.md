# Context audit

The content half of `skills/context-budget/SKILL.md`. The budget counts tokens; this audit
judges what the always-loaded instruction files say. It is report-only: it never edits a
file, and each finding names where its fix belongs.

## Scope

Every file that loads into each session: `AGENTS.md`, the tool adapter (`CLAUDE.md` and the
others), user-level instruction files, rules files, memory indexes, and the frontmatter of
installed skills. Read each in full. Give a token figure for each file. When the host
reports an exact count, use it; otherwise estimate and state the divisor you used.

## Dimensions, in order

1. **Contradictions.** Two instructions that cannot both be followed, such as "always ask
   first" against "never stop to ask". These come first because the agent obeys one at random.
2. **Redundancy.** The same rule in two loaded files, or a shared doc pasted back into a
   file that should point to it.
3. **Staleness.** A rule for a command, file, flag or skill that no longer exists, or a
   count that is no longer true. Check each against the repo before you flag it.
4. **Skill-worthiness.** A long procedure that loads every session but runs rarely. It
   belongs in a skill that loads on demand.
5. **Clarity.** A rule that two careful readers would apply differently.

## Each finding

```markdown
- [red] AGENTS.md:41 vs CLAUDE.md:12 - contradiction: <both rules, quoted, at most 20 words each>
  Fix lives in: AGENTS.md (source)  | Saves: ~<n> tokens
```

- **Risk:** red means an instruction is broken or ignored now; yellow means it costs tokens
  or causes confusion; green means it is worth noting only.
- **Fix lives in:** the file a person edits. For a generated or rendered file, name the
  generator or template, not the output. Other homes are a memory store, a new skill, or a
  shared doc under `docs/shared/`.

## Report and drift

- Lead with the totals: files read, tokens loaded each session, and findings by risk.
- When kept, save the report as `plan/CONTEXT_AUDIT.md`. On the next run, read the last
  report first and give the drift: findings fixed, findings new, findings still open.
- A finding the user declined is listed once as declined and not raised again, unless the
  file it cites has changed.
- Apply nothing. Fixes go through the skill that owns the file, after the user approves.

## Routing-table compression

A routing table with many rows (one per skill or intent) costs tokens in every session and
gets harder to route as it grows. Compress it into 12 to 15 area dispatchers:

```markdown
- **Planning**: plan, roadmap, PRD, scope -> `plan-loop` (dispatcher for: grill, spec-clarify, ultraplan-loop, resolve-doubts)
```

- Each row names the area's triggers, one dispatcher, and the skills it dispatches to. The
  "(dispatcher for: ...)" clause carries the routing. Without it, a model cannot tell which
  skills sit behind a dispatcher, and requests for them misroute.
- Keep each always-on gate (session start and end, safety checks) as its own row.
- Where a code router already groups skills (the stages in `manifests/chains.json`), reuse
  its areas rather than invent new ones.
- **Run the routing eval first.** Write 20 to 30 real prompts, each with its expected skill.
  Score them against the current table, then against the compressed one. For the CLI router,
  `loop skills chain --text "<prompt>" --json` routes without writing anything. For a table
  only the model reads, run each prompt in a fresh session and note the skill it picks.
  Propose the compression only when it routes at least as well as the current table.

Adapted from gbrain/skills/context-audit/SKILL.md and gbrain/skills/functional-area-resolver/SKILL.md (gbrain, MIT); see THIRD_PARTY_NOTICES.md.
