---
name: agent-builder
description: Design and scaffold an AI agent (or agentic/dynamic workflow) as the product itself - architecture, tool/skill authoring convention, model provider, guardrails, and evals. Auto-activates during /plan-loop and /develop-product when agent-development signals are present; also runs for /agent-builder directly.
---

# Agent builder

Inherits `docs/SKILL_CONTRACT.md`.

Loop Engineer helps build **any product**; this skill activates when that product is, or includes, an AI agent - a chatbot, autonomous workflow, tool-using assistant, multi-agent system, or dynamic/branching automation. It is not about Loop Engineer's own operational skills (`skills/` at repo root) - it is about the agent **the user is building**.

## When this activates

Auto-detected by `scripts/agent_skill_router.py` from `TASKS.yml`, `plan/`, `HANDOFF.md`, `DECISIONS.md`, and the current user message. Signals: "AI agent," "agentic," "workflow automation," "dynamic workflow," "chatbot," "copilot," "multi-agent," "tool-use," "RAG," "cron agent," and similar. See `plan/AUTO_AGENT_SKILLS.md` after running `loop auto-agent-skills --write`.

Also runs directly on `/agent-builder`.

## Read first

1. `plan/AUTO_AGENT_SKILLS.md` (if present)
2. `skills/agent-development/SKILL.md`
3. `agent/AGENT_ARCHITECTURE.md` (if present - reuse decisions already recorded)
4. `DECISIONS.md`
5. `skills/research-search/SKILL.md`
6. `skills/qa-validation/SKILL.md`

## Workflow

1. Run `loop auto-agent-skills --write` (usually already done by `/plan-loop` or `/develop-product`) and read `plan/AUTO_AGENT_SKILLS.md` for the detected agent shape.
2. If `agent/AGENT_ARCHITECTURE.md` does not exist yet, run `loop agent scaffold` - creates `agent/AGENT_ARCHITECTURE.md`, `agent/skills/`, `agent/tools/`, `agent/evals/` from `templates/agent_architecture.template.md` and `templates/agent_skill.template.md`.
3. Execute the ordered capability chain in `plan/AUTO_AGENT_SKILLS.md`; load only selected capability guidance from `skills/agent-development/references/capability-catalog.md`.
4. Fill `agent/AGENT_ARCHITECTURE.md`: agent type (single/multi/workflow), trigger, tools, memory, guardrails, model provider, eval plan. Reuse anything already answered in `DECISIONS.md` - don't re-ask.
5. Choose the agent product's model provider and model - record the choice in `agent/AGENT_ARCHITECTURE.md` and `DECISIONS.md`. This is a product decision; the coding agent's own model runs the loop.
6. For each distinct capability the agent needs, author a skill under `agent/skills/<name>/SKILL.md` (copy `agent/skills/_template/SKILL.md`). One skill = one trigger + one job - don't build a mega-skill.
7. For any tool the agent can call, document it under `agent/tools/` with its JSON schema and whether it is destructive. Destructive/high-risk tools require human approval per **AGENTS.md rule 5** - say so explicitly.
8. When a design choice is non-obvious (an eval methodology, a safety pattern, a memory architecture), ground it with `skills/research-search/SKILL.md` (arXiv / Research Square) and cite the source in `EVIDENCE_LOG.md` - don't assert it from vibes.
9. Optionally research comparable skill patterns in the agent skill hubs listed in `tools/registry.md` via `WebFetch` - **read-only reference, never vendor or install their packages.** Loop Engineer's own agent-skill format (SKILL.md frontmatter) is deliberately a portable shape so patterns transfer without a dependency.
10. Wire evals with `skills/eval-loop/SKILL.md` - golden cases under `agent/evals/`, tied into `skills/qa-validation/SKILL.md` - an agent PR should not merge on code review alone if agent *behavior* is what changed.
11. Update `TASKS.yml`, `DECISIONS.md`, `HANDOFF.md` with what was decided/built.

## Rules

- **No vendoring.** Do not install, clone, or import any external agent runtime's or marketplace's packages into the product. The skill hubs in `tools/registry.md` are inspiration, not a dependency.
- **Reuse, don't re-ask.** If `agent/AGENT_ARCHITECTURE.md` or `DECISIONS.md` already answers a question (model provider, agent type, guardrails), reuse it.
- **Human approval for destructive tools** - ties directly to AGENTS.md rule 5. Never let an agent auto-approve its own high-risk action.
- **Evidence for non-obvious claims** - architecture/eval/safety claims grounded in published work go through `skills/research-search/SKILL.md` and into `EVIDENCE_LOG.md`, not asserted from memory.
- **Same skill format Loop Engineer itself uses** (SKILL.md frontmatter: `name` + `description`) - the agent being built should be able to author, discover, and load its own skills the same way this repo does.
- **Tests required** - an agent's tool-calling behavior is code; it needs the same test/eval bar as everything else in AGENTS.md rule 10.

## Output

- `agent/AGENT_ARCHITECTURE.md` status (created/updated)
- Agent type + shape (single/multi-agent, RAG, scheduled, dynamic workflow)
- Model provider chosen
- Skills authored under `agent/skills/`
- Tools documented under `agent/tools/`, flagged destructive/approval-required ones
- Eval status
- Next command

## Stop Conditions and Rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).

## How To Interpret

If the user says `/agent-builder`, `build an agent`, `build an ai agent`, `develop an agent`, `agent architecture`, or describes a product that is a chatbot/assistant/copilot/workflow-automation/multi-agent system, execute this file directly. This also auto-activates during `/plan-loop` and `/develop-product` - see `skills/agent-builder/SKILL.md`.

## Required Reads

1. `AGENTS.md`
2. `skills/agent-builder/SKILL.md`
3. `skills/agent-development/SKILL.md`
4. `skills/research-search/SKILL.md`
5. `plan/AUTO_AGENT_SKILLS.md` (if present)
6. `agent/AGENT_ARCHITECTURE.md` (if present)
7. `DECISIONS.md`

## One-shot commands

```bash
loop auto-agent-skills --write          # detect agent-development signals -> plan/AUTO_AGENT_SKILLS.md
loop agent scaffold                     # create agent/AGENT_ARCHITECTURE.md, agent/skills/, agent/tools/, agent/evals/
loop research "<topic>"                 # ground a design choice in published work
```

## Loop

```text
DETECT -> PLAN -> SCAFFOLD -> DESIGN HARNESS -> ORCHESTRATE -> EVALUATE -> AUDIT/RECOVER -> OPERATE/LEARN -> RECORD
```

<!-- merged from the /agent-builder command -->

### Rules (invocation)

- No vendoring of the external agent skill hubs listed in `tools/registry.md` - research there is a read-only reference (`WebFetch`), not a dependency.
- Reuse `agent/AGENT_ARCHITECTURE.md` / `DECISIONS.md` answers instead of re-asking.
- Destructive/high-risk tools require human approval (AGENTS.md rule 5).
- Ground non-obvious architecture/eval/safety claims via `skills/research-search/SKILL.md` and cite in `EVIDENCE_LOG.md`.

## Continuation

Terminus: **agent architecture recorded, skills/tools scaffolded, eval plan in place.**
Scaffolding is the start, not the deliverable - fill `AGENT_ARCHITECTURE.md`, author
the skills the agent needs, and write the evals in this run. Continue into the
planning terminus (tasks compiled) when invoked inside `/plan-loop`. Stop only for
product decisions only the user can make. See `docs/CONTINUATION.md`.

<!-- merged from the /agent-builder command -->

### Output (invocation)

`agent/AGENT_ARCHITECTURE.md` status, agent shape, model provider, skills/tools authored, eval status, next command.

## Handoff

Continue with `/develop-product` to build the agent's tools/skills, or `/spec-clarify` if the agent's requirements are still unclear.
