---
name: dev-team
description: "Four independent analysis-only voices - PM, architect, developer, QA - pressure-test a feature design constructively. Council is the adversarial counterpart."
disable-model-invocation: true
---

# Dev Team

Inherits `docs/SKILL_CONTRACT.md`.

A preset four-persona review that runs as **analysis-only** parallel subagents. Each
persona gets only the question and the relevant context - never the conversation
history. That is the anti-anchoring rule, and `council` uses the same one.

**This is council's constructive mode.** Same mechanism - the anti-anchoring rule, the
second provider when `loop.config.yml` names one (`loop review --role council`), the
same record in `DECISIONS.md` - with a different stance. The plan router selects
council for a decision with recorded options; use this mode when the question is a
feature design rather than a choice between options.

Where `council` is adversarial (Architect / Skeptic / Pragmatist / Critic push against
each other), `dev-team` is collaborative: each voice answers on its declared domain and
surfaces tensions constructively. The synthesis names agreements and tensions
explicitly; it never papers over disagreement.

## When to use

- a new feature is being designed and the build benefits from four lenses at once;
- an initiative needs an early sanity check before significant work begins;
- the user asks for "PM + Arch + Dev + QA look at this";
- council has run once and the next decision needs a constructive reframe rather than
  another adversarial round.

### When not to use

| Instead of dev-team | Use |
|---|---|
| Verifying whether output is correct | `santa-method` |
| A single decision with explicit dissent | `council` |
| Breaking a feature into implementation steps | `implementation-planner` |
| Reviewing code for bugs or security | `code-reviewer`, `security-compliance` |
| Designing system architecture | `codebase-design` |

## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md`
3. active `plan/step_*.md` or feature `spec.md`
4. What is open (`loop entry --open`), and the decisions and evidence the question rests on,
   by id (`loop entry <ID>`)

## Loop

```text
RESOLVE QUESTION -> BUILD CONTEXT BUNDLE -> FAN-OUT (anti-anchored)
  -> COLLECT POSITIONS -> SYNTHESIZE (agreements + tensions) -> LOCK OUTPUT SCHEMA
```

### 1. Extract the question

Reduce the decision to one explicit prompt. If it is vague, ask one clarifying question
before convening the team.

### 2. Gather context

Codebase-specific decision: collect the relevant files, snippets, issue text, metrics -
keep it compact. Strategic decision: skip repo snippets unless they change the answer.

**Anti-anchoring.** Each persona receives only the decision question, that compact
context, and a strict role prompt. The conversation history is withheld deliberately; a
persona that has already seen it cannot participate, so re-issue the question.

### 3. Launch four parallel voices

Roster: PM (ICP, workflow, scope, acceptance criteria), Architect (data model,
integrations, scalability, build/buy), Developer (seams, tests, error handling,
complexity), QA (test plan, regressions, golden cases, release confidence). All four are
analysis-only - Read, Grep, Glob, no writes. A "this needs a code change" conclusion
becomes a task in `TASKS.yml`, never a write from this skill.

Send all four in one message and wait for all four:

```text
You are the [ROLE] on a four-persona review team.

Question:
[decision question]

Context:
[only the relevant snippets or constraints]

Respond with:
1. Position - 1-2 sentences
2. Reasoning - 3 concise bullets
3. Risk - biggest risk in your recommendation
4. Surprise - one thing the other voices may miss

Be direct. No hedging. Keep it under 300 words.
```

### 4. Synthesize

Name the agreements. Name the tensions without picking a winner to please everyone.
Recommend one concrete next step. Note which persona argued hardest against the
synthesis, and why.

A review that ends with "they mostly agreed" is broken - the four should disagree on
something, and the synthesis is where that disagreement gets resolved.

## Output

Written to `plan/DEV_TEAM.md`:

````markdown
## Dev Team: <short decision title>

**PM:** <1-2 sentence position>
**Architect:** <1-2 sentence position>
**Developer:** <1-2 sentence position>
**QA:** <1-2 sentence position>

### Agreements
- <where all four aligned>

### Tensions
- <PM vs Architect on X>: <reason>
- <Developer vs QA on Y>: <reason>

### Recommendation
<the synthesised path; one concrete next step>

### Confidence
- per-persona: low | medium | high
- overall: low | medium | high
````

## Failure modes

- using dev-team for code review (use `code-reviewer` or `santa-method`);
- using it for one-shot implementation work (use `develop-product`);
- feeding the personas the whole conversation transcript;
- hiding disagreement in the final verdict;
- treating the output as gospel - the personas lack context the user has.

## Continuation

`Recommendation` lands as a concrete next step: a task in `TASKS.yml` for code changes,
an ADR via `architecture-decision-records` for long-lived system policy, or a doubt in
`DOUBTS.md` for a question only the user can settle. The chain continues from there -
never end a turn telling the user to run the next stage.

## Related Skills

`council` (adversarial review), `implementation-planner` (feature planning),
`codebase-design` (module and seam design), `code-reviewer` (two-axis review),
`santa-method` (dual-reviewer verification), `architecture-decision-records` (formalize a
lasting outcome).
