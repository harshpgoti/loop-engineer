---
name: continuous-learning-v2
description: "Observe sessions via hooks, create atomic project-scoped instincts with confidence scores, and evolve them into skills, commands, or agents. Use to capture a session's lessons."
disable-model-invocation: true
metadata:
  version: 2.1.0
  origin: "Loop Engineer; adapted from gbrain signal-detector (MIT, Garry Tan)"
user-invocable: false
---

# Continuous Learning v2.1 - Instinct-Based Architecture

A learning system that turns agent-harness sessions into reusable knowledge through atomic
"instincts" - small learned behaviours with confidence scoring.

**v2.1** adds **project-scoped instincts**: React patterns stay in the React project,
Python conventions in the Python project, and universal patterns are shared globally.

## When to use

- Setting up automatic learning from agent harness sessions
- Configuring instinct-based behavior extraction via hooks
- Tuning confidence thresholds for learned behaviors
- Reviewing, exporting, or importing instinct libraries
- Evolving instincts into full skills, commands, or agents
- Managing project-scoped vs global instincts
- Promoting instincts from project to global scope

**Properties:**
- **Atomic** -- one trigger, one action
- **Confidence-weighted** -- 0.3 = tentative, 0.9 = near certain
- **Domain-tagged** -- code-style, testing, git, debugging, workflow, etc.
- **Evidence-backed** -- tracks what observations created it
- **Scope-aware** -- `project` (default) or `global`

### How It Works

Detail: `skills/continuous-learning-v2/references/details.md` - section "How It Works".

## Project Detection

The system automatically detects your current project:

1. **`CLAUDE_PROJECT_DIR` env var** (highest priority) -- honored as an explicit override even when the directory is not a git repo (hashed by its absolute path)
2. **`git remote get-url origin`** -- hashed to create a portable project ID (same repo on different machines gets the same ID)
3. **`git rev-parse --show-toplevel`** -- fallback using repo path (machine-specific)
4. **Global fallback** -- if no project is detected, instincts go to global scope

Each project gets a 12-character hash ID (e.g., `a1b2c3d4e5f6`). A registry file at `${XDG_DATA_HOME:-~/.local/share}/loop-engineer-instinct-store/projects.json` maps IDs to human-readable names.

### Data Directory

Continuous-learning-v2 stores observer data outside `<agent-config-root>` so agent harness's sensitive-path guard does not block background instinct writes:

1. `CLV2_INSTINCT_STORE_DIR` (formerly `CLV2_HOMUNCULUS_DIR`, kept as a legacy alias) when set to an absolute path
2. `$XDG_DATA_HOME/loop-engineer-instinct-store`
3. `$HOME/.local/share/loop-engineer-instinct-store`

Existing users with data at `<agent-config-root>/instinct-store` can migrate once:

```bash
bash skills/continuous-learning-v2/scripts/migrate-homunculus.sh
```

## Quick Start

### 1. Enable Observation Hooks

Detail: `skills/continuous-learning-v2/references/details.md` - section "1. Enable Observation Hooks".

### 2. Initialize Directory Structure

The system creates directories automatically on first use, but you can also create them manually:

```bash
# Global directories
mkdir -p "${XDG_DATA_HOME:-$HOME/.local/share}/loop-engineer-instinct-store"/{instincts/{personal,inherited},evolved/{agents,skills,commands},projects}

# Project directories are auto-created when the hook first runs in a git repo
```

### 3. Use the Instinct Commands

```bash
/instinct-status     # Show learned instincts (project + global)
/evolve              # Cluster related instincts into skills/commands
/instinct-export     # Export instincts to file
/instinct-import     # Import instincts from others
/promote             # Promote project instincts to global scope
/projects            # List all known projects and their instinct counts
```

## Loop

### Command

Detail: `skills/continuous-learning-v2/references/details.md` - section "Command".

### Loop Engineer integration

See `docs/shared/loop-engineer-integration.md` (single copy - do not paste here).

Inherits `docs/SKILL_CONTRACT.md`.

## Configuration

Edit `config.json` to control the background observer:

```json
{
  "version": "2.1",
  "observer": {
    "enabled": false,
    "run_interval_minutes": 5,
    "min_observations_to_analyze": 20
  }
}
```

### What's New in v2.1

Detail: `skills/continuous-learning-v2/references/details.md` - section "What's New in v2.1".

### What's New in v2 (vs v1)

| Feature | v1 | v2 |
|---------|----|----|
| Observation | Stop hook (session end) | PreToolUse/PostToolUse (100% reliable) |
| Analysis | Main context | Background agent (Haiku) |
| Granularity | Full skills | Atomic "instincts" |
| Confidence | None | 0.3-0.9 weighted |
| Evolution | Direct to skill | Instincts -> cluster -> skill/command/agent |
| Sharing | None | Export/import instincts |

### The Instinct Model

Detail: `skills/continuous-learning-v2/references/details.md` - section "The Instinct Model".

### Observer platform support

Detail: `skills/continuous-learning-v2/references/details.md` - section "Observer platform support".

### File Structure

Detail: `skills/continuous-learning-v2/references/details.md` - section "File Structure".

### Scope Decision Guide

Detail: `skills/continuous-learning-v2/references/details.md` - section "Scope Decision Guide".

### Instinct Promotion (Project -> Global)

When the same instinct appears in multiple projects with high confidence, it's a candidate for promotion to global scope.

**Auto-promotion criteria:**
- Same instinct ID in 2+ projects
- Average confidence >= 0.8

**How to promote:**

```bash
# Promote a specific instinct
python3 instinct-cli.py promote prefer-explicit-errors

# Auto-promote all qualifying instincts
python3 instinct-cli.py promote

# Preview without changes
python3 instinct-cli.py promote --dry-run
```

The `/evolve` command also suggests promotion candidates.

### Confidence Scoring

Detail: `skills/continuous-learning-v2/references/details.md` - section "Confidence Scoring".

### Why Hooks vs Skills for Observation?

> "v1 relied on skills to observe. Skills are probabilistic -- they fire ~50-80% of the time based on the agent's judgment."

Hooks fire **100% of the time**, deterministically. This means:
- Every tool call is observed
- No patterns are missed
- Learning is comprehensive

### Backward Compatibility

v2.1 is fully compatible with v2.0 and v1:
- Existing global instincts can be migrated from `<agent-config-root>/instinct-store/instincts/` with `skills/continuous-learning-v2/scripts/migrate-homunculus.sh`
- Existing `<agent-config-root>/skills/learned/` skills from v1 still work
- Stop hook still runs (but now also feeds into v2)
- Gradual migration: run both in parallel

### Privacy

- Ambient capture is **opt-in**; announcing it is not consent. Capture the user's words verbatim and never block the reply.
- Observations stay **local** on your machine
- Project-scoped instincts are isolated per project
- Only **instincts** (patterns) can be exported — not raw observations
- No actual code or conversation content is shared
- You control what gets exported and promoted

### Related

- Loop Engineer's own continuous learning system, refined over multiple rounds.

---

*Instinct-based learning: building durable patterns into the chain, one observation at a time.*

## Failure modes

### Stop conditions and rollback

See `docs/shared/stop-rollback.md` (single copy - do not paste here).
