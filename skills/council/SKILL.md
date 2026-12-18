---
name: council
description: Convene a four-voice council for ambiguous decisions, tradeoffs, and go/no-go calls. Use when multiple valid paths exist and you need structured disagreement before choosing.
metadata:
  origin: "Loop Engineer; adapted from pstack principle-exhaust-the-design-space (MIT, Lauren Tan)"
---
# Council

Inherits `docs/SKILL_CONTRACT.md` and `docs/shared/loop-engineer-integration.md`.

Four advisors for a decision under ambiguity: the in-context host-agent voice plus
Skeptic, Pragmatist and Critic subagents. Not for code review, implementation planning,
or architecture design.

## When to use

Use council when:
- a decision has multiple credible paths and no obvious winner
- you need explicit tradeoff surfacing
- the user asks for second opinions, dissent, or multiple perspectives
- conversational anchoring is a real risk
- a go / no-go call would benefit from adversarial challenge

Examples:
- monorepo vs polyrepo
- ship now vs hold for polish
- feature flag vs full rollout
- simplify scope vs keep strategic breadth
### When not to use

| Instead of council | Use |
| --- | --- |
| A fork you can build or measure | spike mode in `skills/arena/SKILL.md`, or a measurement |
| Verifying whether output is correct | `santa-method` |
| Breaking a feature into implementation steps | `implementation-planner` |
| Designing system architecture | `codebase-design`, recorded through `architecture-decision-records` |
| Reviewing code for bugs or security | `code-reviewer` or `santa-method` |
| Straight factual questions | just answer directly |
| Obvious execution tasks | just do the task |

## Failure modes

### Anti-patterns

- feeding the subagents the entire conversation transcript
- hiding disagreement in the final verdict
- persisting every decision as a note regardless of importance
## Related Skills

`santa-method`; `architecture-decision-records` - formalize the outcome when the decision becomes long-lived system policy.

## Required Reads

1. `AGENTS.md`
2. `plan/main_plan.md`
3. the active `plan/step_*.md` or feature `spec.md`
4. The doubt, and the decisions, evidence and gate it rests on, by id (`loop entry <ID>`)

### Anti-Anchoring Rule

Each of the four voices (Architect, Skeptic, Pragmatist, Critic) receives
**only** the question and the relevant context. The full conversation
history is intentionally withheld. A voice that already saw the conversation
cannot participate.

## Loop

```text
EXTRACT the real question -> GATHER compact context -> FORM the Architect position first -> LAUNCH three independent voices in parallel -> SYNTHESIZE with bias guardrails -> EMIT locked schema
```

### Roles

| Voice | Lens |
| --- | --- |
| Architect | correctness, maintainability, long-term implications |
| Skeptic | premise challenge, simplification, assumption breaking |
| Pragmatist | shipping speed, user impact, operational reality |
| Critic | edge cases, downside risk, failure modes |

### Constructive mode

`skills/dev-team/SKILL.md` is this skill's constructive mode: PM, architect, developer and
QA voices under the same anti-anchoring rule, for a feature design rather than a
contested choice. Run the adversarial council when a doubt records `Options:`; run the
constructive mode when there are no options yet, only a design to strengthen.

### 1. Extract the real question

Reduce the decision to one explicit prompt:
- what are we deciding?
- what constraints matter?
- what counts as success?

If the question is vague, ask one clarifying question before convening the council.

### 2. Gather only the necessary context

If the decision is codebase-specific:
- collect the relevant files, snippets, issue text, or metrics
- keep it compact
- include only the context needed to make the decision

If the decision is strategic/general:
- skip repo snippets unless they materially change the answer

### 3. Form the Architect position first

Before reading other voices, write down:
- your initial position
- the three strongest reasons for it
- the main risk in your preferred path

Do this first so the synthesis does not simply mirror the external voices.

### 4. Launch three independent voices in parallel

Each subagent gets the decision question, compact context if needed, a strict role, and no
conversation history. Prompt shape:

```text
You are the [ROLE] on a four-voice decision council.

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

When `loop.config.yml` names `council.command`, run one of the voices on that provider
with `loop review --role council --question "<the decision>"`.

### 5. Synthesize with bias guardrails

You are both a participant and the synthesizer, so use these rules:
- do not dismiss an external view without explaining why
- if an external voice changed your recommendation, say so explicitly
- always include the strongest dissent, even if you reject it
- if two voices align against your initial position, treat that as a real signal
- keep the raw positions visible before the verdict

### 6. Present a compact verdict

Emit the shape `## Output` defines, and keep it scannable on a phone screen.

Worked example, persistence rule and multi-round follow-up: `skills/council/references/details.md`.

## Output

````markdown
## Council: <short decision title>

**Architect:** <1-2 sentence position>
<1 line on why>

**Skeptic:** <1-2 sentence position>
<1 line on why>

**Pragmatist:** <1-2 sentence position>
<1 line on why>

**Critic:** <1-2 sentence position>
<1 line on why>

### Verdict
- **Consensus:** <where they align>
- **Strongest dissent:** <most important disagreement>
- **Premise check:** <did the Skeptic challenge the question itself?>
- **Recommendation:** <the synthesized path>
````

## Continuation

`proceed` or `proceed with constraints` → chain continues.
`block and ask user` or `kill / rethink` → Stop Condition written into
`HANDOFF.md` with multiple-choice options.
