# Loop Engineer - Data Layout

Loop Engineer separates **updatable app code** from **durable product state** -
the tool runtime is never a write target for product memory.

Works the same on Windows, macOS, and Linux.

## One workspace: the folder you run in

```text
my-product/                   # <-- run the agent here; this folder IS the workspace
├── src/                      # your product code
├── plan/                     # main_plan.md + step plans
├── memories/                 # MEMORY.md, USER.md, SOUL.md
├── skills/                   # product-specific procedural skills
├── state.db                  # session search (SQLite FTS5)
├── .loop/                    # session.json, pending/, active-feature.json
├── .ai/                      # SESSION_LOG.md
├── DOUBTS.md, TASKS.yml, GATES.yml, DECISIONS.md, EVIDENCE_LOG.md, HANDOFF.md
└── ...
```

No detection, no registry, no global fallback: `loop session-start` uses the
current working directory, or an explicit `--workspace <path>`. Sub-products
are **scopes** inside this workspace (`plan/products/<slug>/`) - including one
whose code lives in another repo. There is no second workspace and nothing to
sync. See [`docs/SCOPES.md`](docs/SCOPES.md).

```text
my-product/
├── plan/products/auth/      one sub-product: prd, steps, features, TASKS, GATES, DOUBTS
├── services/auth/           its code (or another repo entirely - scope.json says where)
└── apps/portal/
```

## Tool runtime: `~/.loop-engineer/`

```text
~/.loop-engineer/
├── app/                     # updatable tool runtime (git clone)
└── bin/loop                 # internal bridge used by coding-agent skills
```

Product state never lives in the app dir. Use `/upgrade-loop-engineer` to
update deliberately and `/doctor` to check the runtime and active workspace.
The coding agent invokes the internal runtime operations.

> `CURRENT_STATE.md` is a **scope-level** file. At the workspace root it duplicated
> `HANDOFF.md` (50% of its sentences verbatim) and is retired to
> `plan/archive/CURRENT_STATE_LOG.md`; root sessions write `HANDOFF.md` only.

## Environment variables

| Variable | Purpose |
|----------|---------|
| `LOOP_ENGINEER_HOME` | Override home (default `~/.loop-engineer`) - `app/`, `bin/`, and `data/` all live under this |
| `LOOP_HOME` | Alias for `LOOP_ENGINEER_HOME` |

## Updates

Use `/upgrade-loop-engineer` to update deliberately and `/doctor` to check the runtime
and active workspace. The coding agent invokes the internal runtime operations.

Data (global `data/` or local `.loop-engineer/`) is never touched by a runtime update.

## Migrating from the old flat layout

If you have an existing install predating the `app/data` and `.loop-engineer/`
split (files sitting loose directly in `~/.loop-engineer/` or your product
folder root), run `/migrate-import` and ask it to migrate the legacy layout. It previews
the move before applying it.

Dry-run by default. Only moves an explicit allowlist of Loop-Engineer-owned
paths - never touches your actual product code. For local mode, `docs/` and
`skills/` are flagged rather than auto-moved (a real product may have its own),
except the three known Loop-Engineer-generated files under `docs/`.

## Session bootstrap read order

1. `plan/SESSION_MANIFEST.md` (after `loop session-start`) - core reads first,
   on-demand reads on their triggers, inline `## Recall` + `## Last session`
2. `memories/SOUL.md`
3. `memories/USER.md`
4. `memories/MEMORY.md`
5. `CONTEXT.md`
6. `plan/main_plan.md`, `HANDOFF.md`, active feature `spec.md` / `tasks.md` (when set)
7. `plan/products/<slug>/` for the active sub-product
8. Auto-selected skills are named in the manifest's `## Auto-selected` block -
   read `skills/<name>/SKILL.md` for the ones that match

All paths above are relative to the workspace: the folder you run in
(or an explicit `--workspace <path>`).

Feature specs: `plan/features/` - see `docs/FEATURE_WORKFLOW.md`

Always-on lifecycle: `docs/SESSION_LIFECYCLE.md`

The active skill refreshes the manifest automatically through session lifecycle.
