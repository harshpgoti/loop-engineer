---
name: autonomous-loops
description: "Patterns for autonomous agent loops, from sequential pipelines to RFC-driven multi-agent DAGs. Compatibility only; prefer continuous-agent-loop for new work."
metadata:
  origin: Loop Engineer
user-invocable: false
---

# Autonomous Loops Skill

> Compatibility note (v1.8.0): `autonomous-loops` is retained for one release.
> The canonical skill name is now `continuous-agent-loop`. New loop guidance
> should be authored there, while this skill remains available to avoid
> breaking existing workflows.

Patterns, architectures, and reference implementations for running agent harness autonomously in loops. Covers everything from simple `claude -p` pipelines to full RFC-driven multi-agent DAG orchestration.

## Loop Engineer integration

See `docs/shared/loop-engineer-integration.md` (single copy - do not paste here).

Inherits `docs/SKILL_CONTRACT.md`.

## When to use

- Setting up autonomous development workflows that run without human intervention
- Choosing the right loop architecture for your problem (simple vs complex)
- Building CI/CD-style continuous development pipelines
- Running parallel agents with merge coordination
- Implementing context persistence across loop iterations
- Adding quality gates and cleanup passes to autonomous workflows
### Loop Pattern Spectrum

Detail: `skills/autonomous-loops/references/details.md` - section "Loop Pattern Spectrum".

## 1. Sequential Pipeline (`claude -p`)

**The simplest loop.** Break daily development into a sequence of non-interactive `claude -p` calls. Each call is a focused step with a clear prompt.

### Core Insight

Detail: `skills/autonomous-loops/references/details.md` - section "Core Insight".

### Key Design Principles

Detail: `skills/autonomous-loops/references/details.md` - section "Key Design Principles".

### Variations

Detail: `skills/autonomous-loops/references/details.md` - section "Variations".

## 2. NanoClaw REPL

**Loop Engineer's built-in persistent loop.** A session-aware REPL that calls `claude -p` synchronously with full conversation history.

```bash
# Start the default session
node <product-root>/scripts/claw.js

# Named session with skill context
CLAW_SESSION=my-project CLAW_SKILLS=tdd-workflow,security-review node <product-root>/scripts/claw.js
```

### How It Works

1. Loads conversation history from `<agent-config-root>/claw/{session}.md`
2. Each user message is sent to `claude -p` with full history as context
3. Responses are appended to the session file (Markdown-as-database)
4. Sessions persist across restarts

### When NanoClaw vs Sequential Pipeline

Detail: `skills/autonomous-loops/references/details.md` - section "When NanoClaw vs Sequential Pipeline".

## 3. Infinite Agentic Loop

**A two-prompt system** that orchestrates parallel sub-agents for specification-driven generation.

### Architecture: Two-Prompt System

Detail: `skills/autonomous-loops/references/details.md` - section "Architecture: Two-Prompt System".

### The Pattern

Detail: `skills/autonomous-loops/references/details.md` - section "The Pattern".

### Implementation via agent harness Commands

Detail: `skills/autonomous-loops/references/details.md` - section "Implementation via agent harness Commands".

### Batching Strategy

| Count | Strategy |
|-------|----------|
| 1-5 | All agents simultaneously |
| 6-20 | Batches of 5 |
| infinite | Waves of 3-5, progressive sophistication |

### Key Insight: Uniqueness via Assignment

Don't rely on agents to self-differentiate. The orchestrator **assigns** each agent a specific creative direction and iteration number. This prevents duplicate concepts across parallel agents.

---

## 4. Continuous Claude PR Loop

**A production-grade shell script** that runs agent harness in a continuous loop, creating PRs, waiting for CI, and merging automatically.

### Core Loop

Detail: `skills/autonomous-loops/references/details.md` - section "Core Loop".

### Installation

> **Warning:** Install continuous-claude from its repository after reviewing the code. Do not pipe external scripts directly to bash.

### Usage

Detail: `skills/autonomous-loops/references/details.md` - section "Usage".

### Cross-Iteration Context: SHARED_TASK_NOTES.md

Detail: `skills/autonomous-loops/references/details.md` - section "Cross-Iteration Context: SHARED_TASK_NOTES.md".

### CI Failure Recovery

Detail: `skills/autonomous-loops/references/details.md` - section "CI Failure Recovery".

### Completion Signal

Detail: `skills/autonomous-loops/references/details.md` - section "Completion Signal".

### Key Configuration

Detail: `skills/autonomous-loops/references/details.md` - section "Key Configuration".

## 5. The De-Sloppify Pattern

**An add-on pattern for any loop.** Add a dedicated cleanup/refactor step after each Implementer step.

### The Problem

Detail: `skills/autonomous-loops/references/details.md` - section "The Problem".

### Why Not Negative Instructions?

Adding "don't test type systems" or "don't add unnecessary checks" to the Implementer prompt has downstream effects:
- The model becomes hesitant about ALL testing
- It skips legitimate edge case tests
- Quality degrades unpredictably

### The Solution: Separate Pass

Detail: `skills/autonomous-loops/references/details.md` - section "The Solution: Separate Pass".

### In a Loop Context

Detail: `skills/autonomous-loops/references/details.md` - section "In a Loop Context".

### Key Insight

> Rather than adding negative instructions which have downstream quality effects, add a separate de-sloppify pass. Two focused agents outperform one constrained agent.

---

## 6. Ralphinho / RFC-Driven DAG Orchestration

**The most sophisticated pattern.** An RFC-driven, multi-agent pipeline that decomposes a spec into a dependency DAG, runs each unit through a tiered quality pipeline, and lands them via an agent-driven merge queue.

### Architecture Overview

Detail: `skills/autonomous-loops/references/details.md` - section "Architecture Overview".

### RFC Decomposition

Detail: `skills/autonomous-loops/references/details.md` - section "RFC Decomposition".

### Complexity Tiers

Detail: `skills/autonomous-loops/references/details.md` - section "Complexity Tiers".

### Separate Context Windows (Author-Bias Elimination)

Detail: `skills/autonomous-loops/references/details.md` - section "Separate Context Windows (Author-Bias Elimination)".

### Merge Queue with Eviction

Detail: `skills/autonomous-loops/references/details.md` - section "Merge Queue with Eviction".

### Data Flow Between Stages

```
research.contextFilePath ──────────────────→ plan
plan.implementationSteps ──────────────────→ implement
implement.{filesCreated, whatWasDone} ─────→ test, reviews
test.failingSummary ───────────────────────→ reviews, implement (next pass)
reviews.{feedback, issues} ────────────────→ review-fix → implement (next pass)
final-review.reasoning ────────────────────→ implement (next pass)
evictionContext ───────────────────────────→ implement (after merge conflict)
```

### Worktree Isolation

Every unit runs in an isolated worktree (uses jj/Jujutsu, not git):
```
/tmp/workflow-wt-{unit-id}/
```

Pipeline stages for the same unit **share** a worktree, preserving state (context files, plan files, code changes) across research → plan → implement → test → review.

### Key Design Principles

Detail: `skills/autonomous-loops/references/details.md` - section "Key Design Principles".

### When to Use Ralphinho vs Simpler Patterns

Detail: `skills/autonomous-loops/references/details.md` - section "When to Use Ralphinho vs Simpler Patterns".

## Choosing the Right Pattern

### Decision Matrix

Detail: `skills/autonomous-loops/references/details.md` - section "Decision Matrix".

### Combining Patterns

Detail: `skills/autonomous-loops/references/details.md` - section "Combining Patterns".

## Failure modes

### Anti-patterns

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
### Common Mistakes

Detail: `skills/autonomous-loops/references/details.md` - section "Common Mistakes".

### References

- Loop Engineer provides a built-in autonomous loop harness in `skills/continuous-agent-loop/` and related.
