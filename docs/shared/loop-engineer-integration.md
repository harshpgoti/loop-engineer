# Loop Engineer Integration (shared)

Single copy. Imported capability skills reference this file instead of pasting the
block into every `SKILL.md`, where it stood in 22 copies. `scripts/import_agent_development_skills.py`
emits the reference, not the text.

Inherits `docs/SKILL_CONTRACT.md`.

## Routing and artifacts

This capability is selected by `scripts/agent_skill_router.py` and executed through
`skills/agent-development/SKILL.md`. Record its concrete decisions and outputs in
the appropriate `agent/` artifact (`AGENT_ARCHITECTURE.md`, `HARNESS.md`,
`ORCHESTRATION.md`, `MEMORY.md`, `OPERATIONS.md`, or `evals/`) and reconcile tasks,
gates, decisions, and handoff before closeout.

## Provider examples are adapters, not dependencies

Loop Engineer rules override provider-specific examples in a skill body. Examples
naming a particular model, CLI, hook system, scheduler, MCP server, or agent host
are adapters, not mandatory dependencies. Prefer deterministic local mechanisms
already present in the active product.

Installing software, transferring context to another provider, enabling background
execution, spending money, or changing external state requires the authorization
that action normally requires. Never place secrets or sensitive data in prompts,
traces, fixtures, memory, or reports.

## Approval, rollback, validation

**Approval:** obtain it immediately before any high-risk external action.
**Rollback:** record how generated state, schedules, configuration, or code can be
reverted before mutation. **Validation:** verify the capability through its public
interface and required artifacts rather than by inspecting its internals.

See `docs/shared/stop-rollback.md` for when to stop a step and when to escalate.
