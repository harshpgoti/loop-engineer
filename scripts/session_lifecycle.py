#!/usr/bin/env python3
"""Always-on session lifecycle: start recall + end memory review (tool-agnostic)."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks
from degraded import manifest_lines as _degraded_manifest_lines  # noqa: E402

from agent_skill_router import run_router as run_agent_router
from agent_router import run_router as run_role_router
from domain_skill_router import run_router as run_domain_router
from frontend_skill_router import run_router
from feature_paths import read_active_feature
from memory_curator import apply_report, propose_updates
from memory_paths import ensure_memory_layout
from pending_writes import list_pending
from session_recall import build_query, extract_keywords
from workspace_utils import has_loop_state, normalize_command, resolve_workspace


SESSION_META = ".loop/session.json"
MANIFEST = "plan/SESSION_MANIFEST.md"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _today() -> str:
    from datetime import date

    return date.today().isoformat()


def _meta_path(workspace: Path) -> Path:
    return workspace / SESSION_META


def read_meta(workspace: Path) -> dict:
    path = _meta_path(workspace)
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}


def write_meta(workspace: Path, data: dict) -> None:
    path = _meta_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def run_recall(workspace: Path, query: str | None = None, limit: int = 5) -> list[dict]:
    """Past sessions for the manifest's Recall section, from the session history files.

    Nothing is written: a recall that logged its own query became the top hit of every
    later recall.
    """
    from session_history import recent, search

    keywords = extract_keywords(workspace)
    q = query or build_query(keywords)
    hits = search(workspace, q, limit=limit)
    if not hits:
        hits = recent(workspace, limit=limit)
    return hits


def _retire_state_db(workspace: Path) -> list[str]:
    """The one-time pass that exports a leftover `state.db` and moves it aside.

    Needed at session start because the default auto-update only pulls the app and never
    runs workspace migrations. Costs one stat when there is no database.
    """
    if not (workspace / "state.db").exists():
        return []
    try:
        from state_db_export import export

        result = export(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - the database stays in place; doctor warns
        _degraded_note("session_lifecycle._retire_state_db", _degraded_exc)
        return []
    return [result["message"]] if result.get("message") else []


# Source-of-truth files only: generated views (SESSION_*, AUTO_*, BUILD_CONTEXT,
# ULTRAPLAN_STATUS, archive, logs, db) are excluded, so writing them does not
# count as "the product changed" and trigger rescans by itself.
SOURCE_PATTERNS = (
    "DOUBTS.md",
    "DECISIONS.md",
    "EVIDENCE_LOG.md",
    "TASKS.yml",
    "GATES.yml",
    "HANDOFF.md",
    "CURRENT_STATE.md",
    "CONTEXT.md",
    "DEPLOYMENT_PLAN.md",
    "memories/*.md",
    "plan/main_plan.md",
    "plan/step_*.md",
    "plan/PLAN_*.md",
    "plan/PRODUCT_MAP.md",
    "plan/IDEA.md",
    "plan/features/**/*",
    "plan/products/**/*",
    "plan/steps/**/*",
    "plan/contracts/**/*",
    ".loop/active-feature.json",
)


# Generated files retired by earlier reforms. The tool no longer writes them
# (recall/closeout live in the manifest, review in the session.ended event) - but workspaces
# created by older versions still carry them, and stale copies mislead more
# than missing files. session-start removes them once and reports it.
RETIRED_GENERATED = (
    "plan/SESSION_RECALL.md",
    "plan/SESSION_CLOSEOUT.md",
    "plan/MEMORY_REVIEW.md",
    # A derived summary of nine state files, refreshed only on demand - 7 runs in 642
    # sessions - so it sat 8.9 days behind its sources while claiming to be current.
    # The sources cannot go stale: the manifest carries `## Last session`, HANDOFF
    # carries what the next agent needs.
    "COMPACT.md",
)

# session.json keys from retired layouts. meta.update() merges, so without
# pruning these survive forever beside the keys that replaced them.
RETIRED_META_KEYS = (
    "role",
    "sub_products",
    "open_parent_findings",
    "parent_findings_ask",
    "last_closeout",
)


def _retire_generated_files(workspace: Path) -> list[str]:
    """Delete retired generated files. Only exact-match paths the harness used
    to write - never user-authored state."""
    actions: list[str] = []
    for rel in RETIRED_GENERATED:
        path = workspace / rel
        try:
            if path.is_file():
                path.unlink()
                actions.append(f"retired {rel} (folded into the manifest and session history)")
        except OSError:
            continue
    return actions


def _sync_auto_files(
    workspace: Path,
    picks: list[tuple[list, str]],
) -> list[str]:
    """Remove stale AUTO_*.md files with no current picks.

    Routers write AUTO files on match only and never delete on no-match, so a
    one-off frontend task would advertise motion skills to every future session
    otherwise. AUTO files are generated views of router output, not hand state.
    """
    actions: list[str] = []
    for current, name in picks:
        if not current:
            path = workspace / "plan" / name
            try:
                if path.is_file():
                    path.unlink()
                    actions.append(f"removed stale {name} (no current signals)")
            except OSError:
                continue
    return actions


def _state_fingerprint(workspace: Path) -> float:
    """Max mtime over source-of-truth files (see SOURCE_PATTERNS).

    One workspace per product, so "did anything change since last time" is a
    single number. Session-start skips rescans and session-end skips the graph
    rebuild when the fingerprint is unchanged - rapid back-to-back sessions
    then cost a recall query plus a manifest render, nothing more.
    """
    latest = 0.0
    for pattern in SOURCE_PATTERNS:
        try:
            candidates = workspace.glob(pattern)
        except OSError:
            continue
        for path in candidates:
            try:
                if path.is_file():
                    latest = max(latest, path.stat().st_mtime)
            except OSError:
                continue
    return round(latest, 3)


def _collect_state(workspace: Path) -> dict:
    """Run every workspace scan once per session-start.

    session-start used to scan doubts, freshness, evidence, and the reference
    graph twice - once for maintenance actions, once for the manifest's
    attention block. Both now read this dict; a scan that finds nothing costs
    one pass, never two.
    """
    state: dict = {
        "askable": [],
        "waiting": 0,
        "delegated": 0,
        "stale": [],
        "due": 0,
        "loose_over": False,
        "graph": None,
        "dangling": 0,
        "graph_errors": [],
        "reconcile": [],
        "launch": [],
        "archive_hint": False,
    }

    # Doubts come first: an unanswered blocking question invalidates whatever would be
    # planned or built on top of it.
    try:
        import doubts as _doubts

        scope = _doubts.selected_scope(workspace)
        state["askable"] = [d.id for d in _doubts.frontier(workspace, scope=scope)]
        state["waiting"] = len(_doubts.blocked_behind(workspace, scope=scope))
        state["delegated"] = len(_doubts.delegated_doubts(workspace, scope=scope))
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    try:
        from freshness import stale_views

        state["stale"] = stale_views(workspace)
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    try:
        from evidence_review import review_due, undated

        state["due"] = len(review_due(workspace))
        state["loose_over"] = len(undated(workspace)) > 10
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    try:
        import graph_index
        import graph_schema

        graph = graph_index.build(workspace)
        state["graph"] = graph
        if graph["nodes"]:
            state["dangling"] = len(graph.get("dangling") or [])
            state["graph_errors"] = [
                f for f in graph_schema.validate(workspace, graph)
                if f["level"] == graph_schema.ERROR
            ]
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    try:  # a reform updated some plan files but not the others it touches
        from plan_reconcile import check as reconcile_check

        state["reconcile"] = [
            f for f in reconcile_check(workspace) if f.get("level") == "blocker"
        ]
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    try:  # what still stands between this build and a release
        from release_check import assess
        from source_tree_scan import find_source_root

        # Only once something is being built - a plan-stage workspace has nothing to
        # be un-ready about, and saying so every session is noise.
        if find_source_root(workspace) is not None:
            state["launch"] = assess(workspace)["blockers"]
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    try:
        from state_archive import recall_stats
        from state_archive import DECISIONS_ARCHIVE, EVIDENCE_ARCHIVE, TASKS_ARCHIVE

        archived = any((workspace / rel).is_file() for rel in (TASKS_ARCHIVE, EVIDENCE_ARCHIVE, DECISIONS_ARCHIVE))
        if archived and not recall_stats(workspace).get("searches"):
            state["archive_hint"] = True
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._collect_state", _degraded_exc)
        pass

    return state


def attention_block(workspace: Path, state: dict | None = None) -> list[str]:
    """Anything needing a decision, in the file every command reads first.

    Nobody types `loop ...`. They type a slash command, and the agent works from
    `plan/SESSION_MANIFEST.md`. A capability the manifest never mentions is a
    capability that never runs - which is how the approval queue accumulated 164
    entries nobody drained. Four checks were shipped in exactly that state
    (`loop evidence`, `loop fresh`, `loop graph`, `loop archive`), reachable only by
    someone who already knew they existed.

    So this is the surface. Each line states the condition and the command that
    answers it, and the block is absent entirely when there is nothing to do -
    a standing checklist teaches people to skim past it.
    """
    if state is None:
        state = _collect_state(workspace)
    items: list[tuple[str, str]] = []

    # Doubts come first: an unanswered blocking question invalidates whatever would be
    # planned or built on top of it. This block is the surface every command reads, and
    # doubts were the one thing it never mentioned - so a workspace could carry open
    # blocking questions through planning and into a build without ever being asked.
    askable = state.get("askable") or []
    if askable:
        head = ", ".join(askable[:3])
        items.append(
            (f"{len(askable)} blocking doubt(s) can be answered now ({head}"
             f"{', ...' if len(askable) > 3 else ''})",
             "`loop doubts ask` - one round, each with its recorded default as the "
             "recommendation; `loop doubts resolve <id> \"<answer>\"` or `loop doubts defer <id> \"<reason>\"`"))
    if state.get("waiting"):
        items.append(
            (f"{state['waiting']} doubt(s) wait on an earlier answer, so they are not asked yet",
             "answer the frontier first - they become askable on their own"))
    if state.get("delegated"):
        items.append(
            (f"{state['delegated']} doubt(s) are addressed to someone who is not here",
             "`loop doubts questionnaire` - send them out; do not guess the answer"))

    stale = state.get("stale") or []
    if stale:
        names = ", ".join(item["view"] for item in stale[:3])
        items.append(
            (f"{len(stale)} generated file(s) no longer match their sources ({names}"
             f"{', ...' if len(stale) > 3 else ''})",
             "`loop fresh` - then re-run whatever generates them"))

    if state.get("due"):
        items.append(
            (f"{state['due']} evidence entr(ies) past their validity window - uncertain, not disproved",
             "`loop evidence` - re-check, or record a fresh `Date checked`"))
    if state.get("loose_over"):
        items.append(
            ("evidence entries carry no `Date checked`, so nothing can age them",
             "`loop evidence --verbose` - add dates as you touch them"))

    if state.get("dangling"):
        items.append(
            (f"{state['dangling']} reference(s) point at an id nothing defines",
             "`loop graph dangling` - fix the id, or add the record"))
    graph_errors = state.get("graph_errors") or []
    if graph_errors:
        items.append(
            (f"{len(graph_errors)} reference-graph rule violation(s) - e.g. {graph_errors[0]['rule']}",
             "`loop graph check` - each finding names its fix"))

    reconcile_blockers = state.get("reconcile") or []
    if reconcile_blockers:
        head = reconcile_blockers[0]["message"][:100]
        items.append(
            (f"{len(reconcile_blockers)} plan-reconcile blocker(s) - live files still cite dead planning ({head}...)",
             "`loop plan-reconcile check` - fix or retire each one in the same run"))

    launch = state.get("launch") or []
    if launch:
        head = "; ".join(b.split(" - ")[0] for b in launch[:2])
        items.append(
            (f"{len(launch)} launch blocker(s) remain ({head}"
             f"{', ...' if len(launch) > 2 else ''})",
             "`loop release-check` - the full report, with warnings"))

    if state.get("archive_hint"):
        items.append(
            ("Detail has been archived but never read back, so compaction may be losing it in practice",
             "`loop archive --search \"<term>\"` when you need why a finished thing was done that way"))

    if not items:
        return []

    lines = ["", "## Needs a decision", "", "Resolve these before planning or building on top of them:", ""]
    for condition, action in items:
        lines.append(f"- {condition}")
        lines.append(f"  - {action}")
    lines.append("")
    return lines


def _scope_block(workspace: Path, command: str | None) -> list[str]:
    """The manifest's scope section: which sub-product this session is about.

    Scope-filtered on purpose. A unified workspace with ten sub-products would
    otherwise put ten plans in front of every command, which is the one way this
    layout could cost more context than the federated one it replaces. Siblings are
    listed by name only; the active scope is the one whose plan is read.
    """
    try:
        import scope_paths as sp
        import scope_state

        if sp.workspace_mode(workspace) != "unified":
            return []
        scopes = sp.list_scopes(workspace)
        if not scopes:
            return []

        res = sp.resolve(workspace, cwd=Path.cwd())
        lines = ["", "## Scope", ""]
        if res.scope is None or res.needs_confirm:
            lines.append(
                "- **Not selected.** Ask which sub-product this is about before writing anything."
            )
            if res.reason:
                lines.append(f"- {res.reason}")
            for scope in scopes:
                lines.append(f"  - `{scope.slug}` - {scope.title} ({scope.code_dir or 'no code dir yet'})")
            lines.append("  - shared platform work - root `TASKS.yml`, CI, schema, design system")
            return lines

        scope = res.scope
        lines.extend(
            [
                f"- **Active scope:** `{scope.slug}` - {scope.title} (source: {res.source})",
                f"- **Plan:** `plan/products/{scope.slug}/` - read `prd.md`, `TASKS.yml`, `GATES.yml`, `DOUBTS.md` there",
                f"- **Code:** `{scope.code_dir or '(not decided - ask during planning)'}`",
            ]
        )
        if scope.provides:
            lines.append(f"- **Provides:** {', '.join(scope.provides)}")
        if scope.consumes:
            lines.append(f"- **Consumes:** {', '.join(scope.consumes)} - see `plan/contracts/`")
        blocks = [
            b
            for b in scope_state.cross_scope_blocks(scope_state.load_tasks(workspace))
            if b["scope"] == scope.slug and not b["satisfied"]
        ]
        for block in blocks:
            lines.append(
                f"- **Blocked:** {block['task']} waits on {block['blocked_by']} in `{block['provider_scope']}`"
            )
        others = [s.slug for s in scopes if s.slug != scope.slug]
        if others:
            lines.append(f"- **Other sub-products (names only):** {', '.join(others)}")
        lines.append(
            "- A change needed in another sub-product: locate it, **ask the user**, then apply it there."
        )
        return lines
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._scope_block", _degraded_exc)
        return []


def _on_demand(chain: dict | None, selected: list[tuple[str, list[str]]], library_skills: list | None) -> list[str]:
    """The auto-selected and library picks an active chain does not list, as 'skills ...' and 'agents ...'."""
    try:
        from chain_router import chain_skills

        listed = chain_skills((chain or {}).get("chain") or {})
    except Exception as _degraded_exc:  # noqa: BLE001 - nothing is dropped as already listed
        _degraded_note("session_lifecycle._on_demand", _degraded_exc)
        listed = set()
    skills = [n for kind, names in selected if kind != "role" for n in names]
    skills += [str(item[0]) for item in library_skills or [] if item]
    agents = [n for kind, names in selected if kind == "role" for n in names]
    parts = []
    shown = [n for n in dict.fromkeys(skills) if n not in listed]
    if shown:
        parts.append("skills " + ", ".join(f"`{n}`" for n in shown))
    if agents:
        parts.append("agents " + ", ".join(f"`{n}`" for n in dict.fromkeys(agents)))
    return parts


# The copy of the unattended contract the runner places in a run's worktree (scheduled_run.RUN_BRIEF), relative
# to the workspace, as the run's prompt names it: a product's checkout holds no runtime skills of its own.
UNATTENDED_READ = ".loop/run-brief/unattended.md"
# The runtime's own file, named when a workspace is unattended and holds no run brief.
UNATTENDED_SOURCE = (Path(__file__).resolve().parents[1] / "skills" / "loop-engine" / "unattended.md").as_posix()


def _unattended_lines(workspace: Path) -> list[str]:
    """The one line an agent in a scheduled run reads first; nothing at all when someone is watching.

    Only the runner sets unattended mode (scripts/unattended.py); session start reads it, never sets it.
    """
    import unattended

    if not unattended.is_unattended(workspace):
        return []
    run = unattended.run_context(workspace)
    who = (f" {run['id']}" if run.get("id") else "") + (f" (job {run['job']})" if run.get("job") else "")
    read = UNATTENDED_READ if (Path(workspace) / UNATTENDED_READ).is_file() else UNATTENDED_SOURCE
    return ["", f"Mode: unattended run{who} - never ask; park irreversible steps; read {read}"]


def render_manifest(
    workspace: Path,
    *,
    command: str | None,
    tool: str | None,
    hits: int,
    auto_skills: list[str],
    auto_agent_skills: list[str] | None = None,
    auto_domain_skills: list[str] | None = None,
    auto_agents: list[str] | None = None,
    update_status: dict | None = None,
    state: dict | None = None,
    recall: list[dict] | None = None,
    library_skills: list | None = None,
    chain: dict | None = None,
) -> str:
    auto_agent_skills = auto_agent_skills or []
    auto_domain_skills = auto_domain_skills or []
    auto_agents = auto_agents or []
    lines = [
        "# Session Manifest",
        "",
        f"**Generated:** {_now()}",
        f"**Workspace:** `{workspace}`",
        *_unattended_lines(workspace),
        "",
        "Always-on memory bootstrap. **Every agent must read these files in order** before acting.",
        "Regenerated by `loop session-start` (any coding agent: Cursor, Claude Code, Codex, OpenCode, Grok, ...).",
        "",
        "## Lifecycle",
        "",
        "- **Start:** `loop session-start` (or `/session-start`) - you are here",
        "- **End:** `loop session-end` (or `/session-end`) before stopping",
        "",
    ]
    if command:
        lines.append(f"- **Active command:** `{command}`")
    if tool:
        lines.append(f"- **Tool hint:** `{tool}`")
    lines.append(f"- **Session recall hits:** {hits}")
    last = read_meta(workspace)
    if last.get("last_summary"):
        lines.extend(
            [
                "",
                "## Last session",
                "",
                f"- Ended `{last.get('ended_at', 'unknown')}`: {(last.get('last_summary') or '')[:200]}",
                f"- Pending writes at close: {last.get('last_pending', 0)}",
            ]
        )
    if update_status:
        if update_status.get("updated"):
            lines.append(f"- **App auto-updated:** {update_status['updated']} commit(s) pulled; routers refreshed")
        elif update_status.get("notice"):
            lines.append(f"- **App update:** {update_status['notice']}")
    lines.append("")

    lines.extend(["## Read first (core - every session)", ""])
    lines.append(f"1. `{MANIFEST}` (this file)")
    idx = 2
    from memory_paths import bootstrap_tiers

    core, on_demand = bootstrap_tiers(workspace, command)
    for path in core:
        if path.name == "SESSION_MANIFEST.md":
            continue
        try:
            rel = path.relative_to(workspace).as_posix()
        except ValueError:
            rel = str(path)
        exists = "ok" if path.exists() else "missing"
        lines.append(f"{idx}. `{rel}` ({exists})")
        idx += 1

    if on_demand:
        lines.extend(["", "## On demand (fetch when its trigger fires - not upfront)", ""])
        for path, trigger in on_demand:
            try:
                rel = path.relative_to(workspace).as_posix()
            except ValueError:
                rel = str(path)
            lines.append(f"- `{rel}` - {trigger}")

    if recall:
        # Pointers, not prose: an excerpt is a lossy summary the next session may treat as
        # the record. The id fetches the whole entry when a recalled session matters.
        lines.extend(["", "## Recall (past sessions - fetch one with `loop session --id <id>`; do not re-ask settled decisions)", ""])
        for row in recall[:5]:
            lines.append(
                f"- `{str(row.get('created_at', '?'))[:10]}` `{row.get('command', '?')}` "
                f"{row.get('title', 'session')} - `loop session --id {row.get('id', '?')}`"
            )

    # One `## Auto` section, not four, and no pointer to a generated file: the
    # skill name IS the actionable content, and `skills/<name>/SKILL.md` is where
    # it lives. Four headed sections each pointing at a file that repeated these
    # same names was the manifest's own contribution to the file sprawl.
    auto = [
        ("frontend", auto_skills),
        ("agent-development", auto_agent_skills),
        ("domain", auto_domain_skills),
        ("role", auto_agents),
    ]
    selected = [(kind, names) for kind, names in auto if names]
    # One owner: while a chain is active its stage names the skills to load, so the
    # auto-selected and library picks it does not already list become one on-demand line.
    chain_active = bool(chain and chain.get("chain"))
    on_demand = _on_demand(chain, selected, library_skills) if chain_active else []
    if selected and not chain_active:
        lines.extend(["", "## Auto-selected (read `skills/<name>/SKILL.md` on match)", ""])
        for kind, names in selected:
            lines.append(f"- **{kind}:** {', '.join(f'`{n}`' for n in names)}")

    # Library skills sit outside every session's context until something names them.
    # This is that something for the user's own words and the active task.
    try:
        from skill_triggers import manifest_block as library_block

        lines.extend(library_block([] if chain_active else library_skills or []))
        from providers import manifest_lines as provider_lines

        lines.extend(provider_lines(workspace, tool))
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
        pass

    try:
        from eval_suite import manifest_block as evals_block

        lines.extend(evals_block(workspace))
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
        pass

    try:
        from fog import manifest_block as fog_block

        lines.extend(fog_block(workspace))
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
        pass

    try:
        from glossary import manifest_block as language_block

        lines.extend(language_block(workspace))
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
        pass

    try:
        lines.extend(attention_block(workspace, state))
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
        pass

    # The work chain sits right under the decisions, so a needs-a-decision item still
    # pre-empts it, and above the plan blocks, so a plan-free chain is read before
    # anything that would send the agent off to initialize a plan. Absent without a
    # chain or a menu: an empty-text /loop-engine manifest is byte-identical to before.
    if chain_active or (chain and chain.get("menu")):
        try:
            from chain_router import manifest_block as chain_block

            lines.extend(chain_block(workspace, chain))
            if on_demand:
                lines.append("- On demand (not in the chain; load only if a stage needs it): " + "; ".join(on_demand))
        except Exception as _degraded_exc:
            _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
            chain_active = False  # no block rendered: the build phase below still guides the agent
            if on_demand:
                lines.extend(["", "## On demand", "", "- " + "; ".join(on_demand)])

    bootstrap = workspace / "plan" / "PLAN_BOOTSTRAP.md"
    if bootstrap.exists():
        lines.extend(
            [
                "",
                "## Plan bootstrap",
                "",
                f"- Read `{bootstrap.relative_to(workspace).as_posix()}` - auto scale + ultraplan route from user idea.",
            ]
        )

    # A plan-free chain is the plan for this request: a Plan phase block under it would
    # send the agent off to grill a plan nobody asked for. A plan-mode chain keeps it.
    plan_free_chain = chain_active and str(((chain or {}).get("chain") or {}).get("mode") or "") == "plan-free"
    if not plan_free_chain and (
        command in ("/plan-loop", "/ultraplan-loop", "/loop-engine", "/spec-clarify", "/spec-checklist")
        or (workspace / "plan" / "main_plan.md").exists()
    ):
        try:
            from plan_phase import render_phase_block

            lines.extend(["", render_phase_block(workspace, heading="## Plan phase")])
        except Exception as _degraded_exc:
            _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
            pass

    # The development counterpart: one phase file and its skills, instead of the
    # 32-item Read First list a build session used to work through. An active chain
    # replaces it: the chain names the stage and its skills, and in plan mode points at
    # the same develop-product phase files, so a second phase block would be a rival.
    from memory_paths import _is_build_command

    if _is_build_command(command) and (workspace / "TASKS.yml").exists() and not chain_active:
        try:
            from build_phase import render_phase_block as render_build_phase

            lines.extend(["", render_build_phase(workspace, heading="## Build phase")])
        except Exception as _degraded_exc:
            _degraded_note("session_lifecycle.render_manifest", _degraded_exc)
            pass

    lines.extend(_scope_block(workspace, command))

    active = read_active_feature(workspace)
    if active:
        lines.extend(
            [
                "",
                "## Active feature",
                "",
                f"- **ID:** `{active.get('id')}` - {active.get('title', '')}",
                f"- **Path:** `{active.get('path')}`",
                "- Read `spec.md`, `feature-plan.md`, `tasks.md` in that folder during `/develop-product`.",
            ]
        )

    lines.extend(_degraded_manifest_lines())

    lines.extend(
        [
            "",
            "## Rules",
            "",
            "- Reuse the manifest's ## Recall - do not re-ask settled decisions.",
            "- Update `HANDOFF.md`, `DOUBTS.md`, `memories/MEMORY.md` before `loop session-end`.",
            "- Memory curator writes this workspace's memory directly; only agent-authored skill writes wait for `loop pending approve`.",
            "",
        ]
    )
    return "\n".join(lines)


def _auto_maintenance(workspace: Path, state: dict, *, changed: bool) -> list[str]:
    """Chores that used to be separate commands the user had to remember.

    Only work that is deterministic, idempotent, and creates no new plan content
    belongs here - it runs on every `loop session-start`, so anything that authors
    content would author it again every session. That rules out
    `loop plan-loop decompose` (it creates a step pack per map row, including rows
    the plan has deliberately deferred) and `loop sync` (it appends dated notes to
    MEMORY.md and HANDOFF.md). Both stay explicit.

    Scans come from `_collect_state` (run once, shared with the manifest) - this
    function only acts on them. Rebuilds run only when product state changed
    since the last session-start; a repeat start with no edits costs reads only.
    """
    actions: list[str] = []

    if changed:
        try:  # was: loop plan-loop ultraplan status
            from plan_paths import product_map_file
            from ultraplan_harness import update_ultraplan_status

            if product_map_file(workspace).exists():
                update_ultraplan_status(workspace)
                actions.append("ultraplan status refreshed")
        except Exception as _degraded_exc:
            _degraded_note("session_lifecycle._auto_maintenance", _degraded_exc)
            pass

    try:  # the task-scoped slice a build session reads instead of the whole files
        from task_context import write_context

        if changed and write_context(workspace) is not None:
            actions.append("build context refreshed for the active task")
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._auto_maintenance", _degraded_exc)
        pass

    try:  # was: loop pending dedupe
        from pending_writes import dedupe_pending

        dropped = dedupe_pending(workspace)
        if dropped:
            actions.append(f"dropped {len(dropped)} duplicate pending write(s)")
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle._auto_maintenance", _degraded_exc)
        pass

    if state.get("due"):
        actions.append(
            f"{state['due']} evidence entr(ies) past their validity window - `loop evidence`"
        )

    stale = state.get("stale") or []
    if stale:
        names = ", ".join(item["view"] for item in stale[:3])
        actions.append(
            f"{len(stale)} generated file(s) out of date ({names}"
            f"{', ...' if len(stale) > 3 else ''}) - `loop fresh`"
        )

    if changed:
        try:  # the reference index, and one more day of edge history
            import graph_index

            graph = state.get("graph") or graph_index.build(workspace)
            if graph["nodes"]:
                graph_index.write(workspace, graph)
                graph_index.record_history(workspace, graph)
                broken = state.get("dangling", 0)
                if broken:
                    actions.append(f"{broken} dangling reference(s) - run `loop graph dangling`")
        except Exception as _degraded_exc:
            _degraded_note("session_lifecycle._auto_maintenance", _degraded_exc)
            pass
    elif state.get("dangling"):
        actions.append(
            f"{state['dangling']} dangling reference(s) - run `loop graph dangling`"
        )

    return actions


def _auto_update() -> dict:
    """Silent, throttled app self-update. Never raises."""
    try:
        from auto_update import maybe_auto_update, resolve_app_root
        from loop_home import global_data_home

        return maybe_auto_update(resolve_app_root(), global_data_home())
    except Exception as exc:
        return {"skip": f"error: {exc.__class__.__name__}"}


# Commands that only make sense against an existing plan.
BUILD_ONLY_COMMANDS = {"/develop-product", "/startup-build-loop"}


PLAN_BOOTSTRAP_COMMANDS = {
    "/plan-loop",
    "plan-loop",
    "/startup-discovery-loop",
    "startup-discovery-loop",
    "/loop-engine",
    "loop-engine",
    "/all-in-one",
    "all-in-one",
}


def _command_bootstraps_plan(command: str | None) -> bool:
    """Only idea-entry commands may decompose or rewrite the product map."""
    return (command or "").strip().lower() in PLAN_BOOTSTRAP_COMMANDS


def _plan_needs_bootstrap(workspace: Path) -> bool:
    """Bootstrap is initialization, never a resume mechanism.

    Passing planning text to an initialized workspace is routing context. Treating it
    as a new idea rewrites IDEA/PRODUCT_MAP and can rename or recreate step folders.
    """
    main_plan = workspace / "plan" / "main_plan.md"
    if not main_plan.exists():
        return True
    text = main_plan.read_text(encoding="utf-8", errors="ignore")
    return not text.strip() or "UNINITIALIZED" in text.upper()


# The orchestrators route free text into a work chain. Exact names, like the bootstrap
# set: `/plan-loop` text is always a product idea, never a chain request.
CHAIN_COMMANDS = {"/loop-engine", "/all-in-one"}


def _route_chain(workspace: Path, *, command: str | None, text: str, previous: object) -> dict | None:
    """The session_chain() result for an orchestrator command, or None for today's routing.

    None also when the router fails: the failure lands in the manifest's `## Degraded`
    block and the session starts exactly as it did before chains existed. A broken
    recipe file must never stop anyone from working.
    """
    if (command or "").strip().lower() not in CHAIN_COMMANDS:
        return None
    try:
        from chain_router import session_chain

        return session_chain(workspace, text=text, previous=previous if isinstance(previous, dict) else None,
                             command=command)
    except Exception as exc:  # noqa: BLE001 - routing is advice, never fatal to the session
        _degraded_note("session_lifecycle.session_start.chain", exc)
        return None


def _store_chain(meta: dict, chain: dict) -> None:
    """Keep the routed chain in session.json; a different one it replaces becomes previous_chain.

    Resuming keeps the same id, so its progress (derived from evidence, never stored)
    carries on. Menus and router failures never reach here, so the stored chain
    survives a request the router could not place.
    """
    old = meta.get("chain")
    if isinstance(old, dict) and old.get("id") != chain.get("id"):
        meta["previous_chain"] = old
    meta["chain"] = chain


def session_start(
    workspace: Path,
    *,
    command: str | None = None,
    tool: str | None = None,
    text: str = "",
    skip_recall: bool = False,
) -> dict:
    command = normalize_command(command)
    if command in BUILD_ONLY_COMMANDS and not has_loop_state(workspace):
        # Building needs a plan. Seeding memory files into a folder that has none is
        # how a second, empty product appeared at a real product's root.
        return {
            "refused": (
                f"{workspace} has no Loop state and {command} cannot start a product. "
                "Run it inside the product workspace (the folder holding plan/main_plan.md), "
                "pass --workspace, or start with /plan-loop here."
            ),
            "hits": 0, "auto_skills": [], "auto_agent_skills": [], "auto_domain_skills": [],
            "auto_agents": [], "manifest": "", "maintenance": [], "fingerprint": 0.0, "changed": False,
        }
    ensure_memory_layout(workspace)
    update_status = _auto_update()
    prev_meta = read_meta(workspace)
    fingerprint = _state_fingerprint(workspace)
    changed = fingerprint != prev_meta.get("fingerprint")
    text = text.strip()
    retired = _retire_state_db(workspace)
    hits: list[dict] = []
    if not skip_recall:
        hits = run_recall(workspace)

    # Routers detect product signals - but re-running all four on an unchanged
    # workspace with no new user text just rewrites the same AUTO files. Reuse
    # the previous picks instead. The role router only runs when domain or
    # agent skills matched, since roles review that work.
    auto_names: list[str] = []
    auto_agent_names: list[str] = []
    auto_domain_names: list[str] = []
    auto_agents: list[str] = []
    stale_auto = any(
        picks and not (workspace / "plan" / name).is_file()
        for picks, name in (
            (prev_meta.get("auto_skills"), "AUTO_SKILLS.md"),
            (prev_meta.get("auto_agent_skills"), "AUTO_AGENT_SKILLS.md"),
            (prev_meta.get("auto_domain_skills"), "AUTO_DOMAIN_SKILLS.md"),
            (prev_meta.get("auto_agents"), "AUTO_AGENTS.md"),  # noqa: E501 - kept: names the router re-runs on
        )
    )
    if text or changed or stale_auto:
        # write=False: the four AUTO_*.md files carried nothing the manifest did
        # not already carry. The manifest listed every selected skill by name and
        # then pointed at a file whose only extra content was the signal words that
        # matched - debug output for the router, not context for the agent. Four
        # files and 4.7KB per session to say what four manifest lines say.
        picks = run_router(workspace, extra=text, write=False)
        auto_names = [name for name, _ in picks]

        agent_picks = run_agent_router(workspace, extra=text, write=False)
        auto_agent_names = [name for name, _ in agent_picks]

        domain_picks = run_domain_router(workspace, extra=text, write=False)
        auto_domain_names = [name for name, _ in domain_picks]
        if auto_domain_names or auto_agent_names:
            auto_agents = run_role_router(workspace, command=command or "", text=text, domain_skills=auto_domain_names, write=False)
    else:
        auto_names = prev_meta.get("auto_skills") or []
        auto_agent_names = prev_meta.get("auto_agent_skills") or []
        auto_domain_names = prev_meta.get("auto_domain_skills") or []
        auto_agents = prev_meta.get("auto_agents") or []

    try:
        from skill_triggers import match_workspace as match_library

        library_names = match_library(workspace, extra=text)
    except Exception:  # noqa: BLE001 - a missing trigger index never blocks a session
        library_names = []

    state = _collect_state(workspace)
    maintenance = _auto_maintenance(workspace, state, changed=changed)
    # Every safe operation here writes a backup first, and nothing ever removed one:
    # 4.2MB across 63 files, 46% of the workspace, larger than every state file
    # combined. Superseded copies go; the newest few and anything recent stay.
    try:
        from workspace_gc import prune_backups

        pruned = prune_backups(workspace)
        if pruned["removed"]:
            maintenance.append(
                f"backups: {len(pruned['removed'])} superseded entry(ies) removed "
                f"({pruned['freed']:,} bytes)"
            )
    except Exception as exc:  # noqa: BLE001 - housekeeping never blocks a session
        maintenance.append(f"backups: prune skipped ({exc})")

    # Step and feature packs written as folders-of-files fold into one document each.
    # They are read together - the files cite each other 94 times, and the overview is
    # an index pointing at all six siblings - so the split cost a header and a routing
    # decision per file and returned nothing. One-time, like the record shape.
    try:
        from merge_packs import merge_all

        packs = merge_all(workspace)
        if packs:
            moved = sum(r["files"] for r in packs)
            maintenance.append(
                f"packs: {moved} file(s) in {len(packs)} pack(s) folded into "
                f"{len(packs)} document(s)"
            )
    except Exception as exc:  # noqa: BLE001 - a migration never blocks a session
        maintenance.append(f"packs: merge skipped ({exc})")

    # Records written before `loop record` existed still carry their argument inline.
    # Normalizing is the same operation the writer performs - keep the claim, move the
    # argument, leave a pointer - applied to what is already on disk. Version-gated, so
    # this is a one-time pass and not a per-session sweep.
    try:
        from records import normalize_all

        for report in normalize_all(workspace):
            maintenance.append(
                f"records: {report['file']} {report['before']:,}->{report['after']:,} bytes "
                f"({len(report['normalized'])} legacy record(s) brought into written shape)"
            )
    except Exception as exc:  # noqa: BLE001 - a migration never blocks a session
        maintenance.append(f"records: shape migration skipped ({exc})")


    maintenance.extend(retired)
    maintenance.extend(_retire_generated_files(workspace))
    maintenance.extend(
        _sync_auto_files(
            workspace,
            [
                (auto_names, "AUTO_SKILLS.md"),
                (auto_agent_names, "AUTO_AGENT_SKILLS.md"),
                (auto_domain_names, "AUTO_DOMAIN_SKILLS.md"),
                (auto_agents, "AUTO_AGENTS.md"),
            ],
        )
    )

    # The orchestrators route the words before the plan guard reads them, and the chain
    # decides whether they are a product idea. "fix: checkout returns 500" in a repo
    # with no plan is a bug report: bootstrapping from it would write a product plan
    # around a bug. Other commands, and a router failure, keep the guard as it was.
    chain_result = _route_chain(workspace, command=command, text=text, previous=prev_meta.get("chain"))
    wants_plan = _command_bootstraps_plan(command)
    if chain_result is not None:
        wants_plan = bool(chain_result.get("bootstrap_plan"))
    if text.strip() and wants_plan and _plan_needs_bootstrap(workspace):
        try:
            from plan_idea import bootstrap_plan

            bootstrap_plan(workspace, text.strip())
        except Exception as exc:  # noqa: BLE001 - reported, never fatal to the session
            _degraded_note("session_lifecycle.session_start.bootstrap", exc)

    manifest_path = workspace / MANIFEST
    manifest_path.parent.mkdir(parents=True, exist_ok=True)
    manifest_path.write_text(
        render_manifest(
            workspace,
            command=command,
            tool=tool,
            hits=len(hits),
            auto_skills=auto_names,
            auto_agent_skills=auto_agent_names,
            auto_domain_skills=auto_domain_names,
            auto_agents=auto_agents,
            update_status=update_status,
            state=state,
            recall=hits,
            library_skills=library_names,
            chain=chain_result,
        ),
        encoding="utf-8",
    )

    meta = read_meta(workspace)
    for dead in RETIRED_META_KEYS:
        meta.pop(dead, None)
    meta.update(
        {
            "started_at": _now(),
            "ended_at": None,
            "command": command,
            "tool": tool,
            "recall_hits": len(hits),
            "auto_skills": auto_names,
            "auto_agent_skills": auto_agent_names,
            "auto_domain_skills": auto_domain_names,
            "auto_agents": auto_agents,
            "library_skills": [name for name, _ in library_names],
            "manifest": MANIFEST,
            "maintenance": maintenance,
            "fingerprint": fingerprint,
            "start_fingerprint": fingerprint,
        }
    )
    if chain_result is not None and chain_result.get("chain"):
        _store_chain(meta, chain_result["chain"])
    write_meta(workspace, meta)

    try:
        import re as _re

        import trace_log

        manifest_text = manifest_path.read_text(encoding="utf-8")
        found = dict(_re.findall(r"^(PHASE|BUILD PHASE|CHAIN|STAGE): (\S+)", manifest_text, _re.M))
        trace_log.span(workspace, "loop.session.start", {
            "gen_ai.operation.name": "invoke_agent",
            "loop.command": command, "loop.tool": tool,
            "loop.plan_phase": found.get("PHASE"), "loop.build_phase": found.get("BUILD PHASE"),
            "loop.chain": found.get("CHAIN"), "loop.stage": found.get("STAGE"),
            "loop.library_skills": ",".join(name for name, _ in library_names) or None,
        })
    except Exception as _degraded_exc:  # noqa: BLE001 - tracing never blocks a session
        _degraded_note("session_lifecycle.session_start.trace", _degraded_exc)

    try:
        from event_store import append as append_event

        append_event(
            workspace, "session.started",
            {"command": command, "tool": tool, "auto_agents": auto_agents,
             "auto_domain_skills": auto_domain_names},
            idempotency_key=f"{meta['started_at']}:start",
        )
    except Exception as exc:  # lifecycle remains usable; doctor can report store damage
        meta["event_store_error"] = str(exc)
        write_meta(workspace, meta)

    return {
        "hits": len(hits),
        "auto_skills": auto_names,
        "auto_agent_skills": auto_agent_names,
        "auto_domain_skills": auto_domain_names,
        "auto_agents": auto_agents,
        "manifest": str(manifest_path),
        "maintenance": maintenance,
        "fingerprint": fingerprint,
        "changed": changed,
    }


def _review_line(report: dict) -> str:
    """One-line memory-review summary. The full report used to be written to
    plan/MEMORY_REVIEW.md; the numbers now travel in the session.ended event and
    session metadata instead. (`loop memory review` still writes the file explicitly.)"""
    mu = report["memory_usage"]
    uu = report["user_usage"]
    return (
        f"memory {mu['chars']}/{mu['limit']} chars ({mu['percent']}%), "
        f"user {uu['chars']}/{uu['limit']} chars ({uu['percent']}%), "
        f"entries {report['memory_entries_before']}->{report['memory_entries_after']}"
    )


def _chain_closeout(workspace: Path) -> dict | None:
    """Where the active chain stands at closeout: an action line, an event entry, done or not.

    {line, payload, complete}, or None without a chain. Ids and stage names only: the
    request text stays in session.json, never in the event log. Read before
    compaction moves finished tasks out of TASKS.yml, so a plan-mode chain is judged
    on the state the session actually ended in.
    """
    chain = read_meta(workspace).get("chain")
    if not isinstance(chain, dict) or not chain.get("id"):
        return None
    try:
        from chain_router import status

        state = status(workspace, chain)
    except Exception as exc:  # noqa: BLE001 - a closeout never fails on a chain
        _degraded_note("session_lifecycle.session_end.chain", exc)
        return None
    ident, intent = str(chain["id"]), str(chain.get("intent") or "chain")
    # A direct chain is named by its target ('run-tests'), as its manifest header is; the payload keeps the intent.
    shown = str(chain.get("label") or intent) if chain.get("kind") == "direct" else intent
    if state.get("current"):
        nxt = str(state["current"])
        return {"line": f"chain {ident} {shown}: next {nxt}", "complete": False,
                "payload": {"id": ident, "intent": intent, "next": nxt}}
    evidence = [f"{item['stage']} {item['evidence']}" for item in state.get("stages") or []
                if item.get("state") == "done" and item.get("evidence")]
    return {"line": f"chain {ident} complete: {'; '.join(evidence) or 'no evidence recorded'}", "complete": True,
            "payload": {"id": ident, "intent": intent, "complete": evidence}}


def session_end(
    workspace: Path,
    *,
    command: str | None = None,
    summary: str = "",
    apply: bool = True,
    stage: bool = False,
) -> dict:
    command = normalize_command(command)
    try:
        import trace_log

        started = read_meta(workspace).get("started_at")
        seconds = None
        if started:
            seconds = round((datetime.now(timezone.utc) - datetime.fromisoformat(started)).total_seconds(), 1)
        trace_log.span(workspace, "loop.session.end", {"loop.command": command, "loop.duration_s": seconds})
    except Exception as _degraded_exc:  # noqa: BLE001 - tracing never blocks a closeout
        _degraded_note("session_lifecycle.session_end.trace", _degraded_exc)
    closeout = _chain_closeout(workspace)
    ensure_memory_layout(workspace)
    report = propose_updates(workspace)
    review_line = _review_line(report)

    # This workspace's own memory applies directly - see apply_report(). Only
    # agent-authored skill writes go through the approval queue, so a
    # closeout no longer leaves work for the user to remember to do.
    actions = apply_report(workspace, report, stage_only=stage)
    if closeout:
        # First, so the ended event's actions[:8] cap can never be what drops it.
        actions.insert(0, closeout["line"])

    # Enforce the state-file ceilings before anything else reconciles, because every
    # other closeout step reads these files. A ceiling that only exists in a doc is
    # how DECISIONS.md reached 225KB while carrying its own written warning to
    # compact at 180KB - the note was true, and nothing ran it.
    #
    # Both halves run here. Ledgers rotate (HANDOFF, MEMORY, CURRENT_STATE) and
    # entry-shaped files compact (TASKS, DOUBTS, DECISIONS, EVIDENCE). Compaction
    # used to be left to a manual `loop archive` on the grounds that "settled" was a
    # judgement; it is not. A task is settled when its status says done, a doubt when
    # it is closed and records an answer, a decision by the act of deciding, evidence
    # when nothing live reaches it. Every one of those is a check, so it runs.
    try:
        from state_budget import enforce as enforce_budget

        for row in enforce_budget(workspace, apply=apply):
            if row["action"] == "rotate":
                actions.append(
                    f"state budget: {row['file']} {row['before']:,}->{row['after']:,} bytes "
                    f"({row['moved']} entries to {row['sink']})"
                )
    except Exception as exc:  # never let housekeeping fail a closeout
        actions.append(f"state budget: skipped ({exc})")

    try:
        import state_archive

        for compact in (
            state_archive.compact_tasks,
            state_archive.compact_doubts,
            state_archive.compact_decisions,
            state_archive.compact_evidence,
        ):
            if not apply:
                break
            report = compact(workspace)
            moved = len(report.get("compacted", []))
            if moved:
                actions.append(
                    f"archive: {report['file']} {report['before']:,}->{report['after']:,} chars "
                    f"({moved} entry(ies) compacted, detail in plan/archive/)"
                )
            elif report.get("unanswered"):
                actions.append(
                    f"archive: {report['file']} - {len(report['unanswered'])} closed entry(ies) "
                    "have no recorded answer and stay in full (`loop doubts lint`)"
                )
    except Exception as exc:  # noqa: BLE001 - housekeeping never fails a closeout
        actions.append(f"archive: skipped ({exc})")

    # State drift is reconciled here rather than left for the user to notice.
    # `/sync-loop-state` existed as a command the user had to think to run, which meant
    # HANDOFF pointing one way while MEMORY pointed another survived until somebody
    # tripped over it. The mechanical half fixes itself; what is left is reported.
    try:
        from sync_loop_state import detect_drift

        drift, fixes = detect_drift(workspace)
        actions.extend(f"state sync: {fix}" for fix in fixes)
        for item in drift:
            actions.append(f"state drift: {item}")
    except Exception as exc:  # noqa: BLE001 - closeout must never fail on a reconcile
        actions.append(f"state sync skipped: {exc}")

    converge_note = ""
    if _command_reconciles_feature(command):
        try:
            from feature_converge import converge

            report_path, _ = converge(workspace)
            if report_path:
                converge_note = str(report_path.relative_to(workspace))
        except Exception as exc:
            converge_note = f"feature converge skipped: {exc}"
    if converge_note:
        actions.append(f"feature converge: {converge_note}")

    # Fold this session's own edits into the reference index and its edge history.
    # Building only at session-start recorded the state the session *inherited*, so a
    # retraction made during the session stayed invisible until the next one began -
    # the history lagged by a session, which is the one thing a history must not do.
    # Skipped when the session changed no source files: the start-of-session index
    # still describes the workspace, and rebuilding it would only rewrite identical
    # bytes.
    try:
        start_fingerprint = read_meta(workspace).get("start_fingerprint")
        if _state_fingerprint(workspace) != start_fingerprint:
            import graph_index

            graph = graph_index.build(workspace)
            if graph["nodes"]:
                graph_index.write(workspace, graph)
                closed = graph_index.record_history(workspace, graph)
                graph_index.prune_history(workspace)
                withdrawn = sum(1 for e in closed["edges"].values() if e.get("closed_at") == _today())
                if withdrawn:
                    actions.append(f"graph: {withdrawn} reference(s) withdrawn this session")
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.session_end", _degraded_exc)
        pass

    # Compact finished work at the *end* of a session, never at the start - the
    # session that just closed a task should still see it in full when it writes
    # its handoff. Budget-gated, so a small workspace is never touched.
    try:
        from state_archive import run as compact_state

        for item in compact_state(workspace):
            if item.get("compacted"):
                saved = item["before"] - item["after"]
                actions.append(
                    f"{item['file']}: compacted {len(item['compacted'])} finished entry(ies), "
                    f"-{saved:,} chars (detail in plan/archive/)"
                )
    except Exception as _degraded_exc:
        _degraded_note("session_lifecycle.session_end", _degraded_exc)
        pass

    pending = len(list_pending(workspace))

    handoff_excerpt = ""
    handoff = workspace / "HANDOFF.md"
    if handoff.exists():
        handoff_excerpt = handoff.read_text(encoding="utf-8", errors="ignore")[:800]

    # No closeout/review files: the summary, review line and actions travel in the
    # session.ended event (the session history) and session metadata, and the next
    # manifest renders them inline.
    body = summary.strip() or handoff_excerpt or review_line

    # ended_at is written before the event, so a store error can never leave the Stop
    # hook holding a session that already closed.
    meta = read_meta(workspace)
    meta["ended_at"] = _now()
    meta["last_summary"] = body[:500]
    meta["last_pending"] = pending
    meta["last_review"] = review_line
    meta["pending_writes"] = pending
    # A finished chain is archived, so the next session starts from today's routing
    # instead of re-rendering a chain with nothing left to do. Only the chain that was
    # judged: one a concurrent session swapped in meanwhile stays active.
    stored = meta.get("chain")
    if closeout and closeout["complete"] and isinstance(stored, dict) and stored.get("id") == closeout["payload"]["id"]:
        meta["last_chain"] = meta.pop("chain")
    write_meta(workspace, meta)

    try:
        from event_store import append as append_event

        ended = {"command": command or "session-end", "summary": body[:1500], "review": review_line,
                 "actions": list(actions[:8]), "pending_writes": pending}
        if closeout:
            ended["chain"] = closeout["payload"]
        # A retry of the same closeout dedupes; a second, different closeout in one session is kept.
        digest = hashlib.sha256(body[:1500].encode("utf-8")).hexdigest()[:12]
        append_event(
            workspace, "session.ended",
            ended,
            idempotency_key=f"{meta.get('started_at') or meta['ended_at']}:end:{digest}",
        )
    except Exception as exc:  # noqa: BLE001 - the session still closes; the lost record is reported
        _degraded_note("session_lifecycle.session_end", exc)
        actions.append(f"event store skipped: {exc}")

    return {
        "pending": pending,
        "actions": actions,
        "summary": body[:500],
        "review": review_line,
    }


FEATURE_RECONCILING_COMMANDS = (
    "/plan-loop",
    "/startup-discovery-loop",
    "/revise-plan",
    "/develop-product",
    "/startup-build-loop",
    "/loop-engine",
    "/all-in-one",
    "/feature-new",
    "/spec-clarify",
    "/spec-checklist",
    "/resolve-doubts",
    "/ultraplan-loop",
)


def _command_reconciles_feature(command: str | None) -> bool:
    """Whether closeout must check active-feature drift for this mutating command."""
    normalized = (command or "").strip().lower()
    return any(name in normalized for name in FEATURE_RECONCILING_COMMANDS)


def main() -> int:
    parser = argparse.ArgumentParser(description="Always-on session lifecycle (start/end).")
    parser.add_argument("phase", choices=("start", "end"))
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--command", default=None, help="Active loop command e.g. /develop-product")
    parser.add_argument("--tool", default=None, help="Tool hint e.g. cursor, claude, codex, cline")
    parser.add_argument("--text", default="", help="Extra context for routers (user message).")
    parser.add_argument("--skip-recall", action="store_true")
    parser.add_argument("--apply", action="store_true", help="Apply memory directly (default behavior; accepted for compatibility).")
    parser.add_argument("--stage", action="store_true", help="Stage this workspace's memory writes for approval instead of applying.")
    parser.add_argument("--summary", default="", help="Optional closeout summary, kept in the session history")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)

    if args.phase == "start":
        result = session_start(
            workspace,
            command=args.command,
            tool=args.tool,
            text=args.text,
            skip_recall=args.skip_recall,
        )
        if result.get("refused"):
            print(f"session-start refused: {result['refused']}")
            return 3
        print("session-start ok")
        print(f"  manifest: {result['manifest']}")
        print(f"  recall hits: {result['hits']}")
        if result["auto_skills"]:
            print(f"  auto skills: {', '.join(result['auto_skills'])}")
        if result["auto_agent_skills"]:
            print(f"  auto agent skills: {', '.join(result['auto_agent_skills'])}")
        if result["auto_domain_skills"]:
            print(f"  auto domain skills: {', '.join(result['auto_domain_skills'])}")
        if result["auto_agents"]:
            print(f"  auto agent roles: {', '.join(result['auto_agents'])}")
        for action in result.get("maintenance", []):
            print(f"  auto: {action}")
        # One workspace per product: nothing to sync, nothing to report beyond
        # the manifest. Which scope this session is about is stated in the
        # manifest's `## Scope` block instead.
        print("  read plan/SESSION_MANIFEST.md first")
        return 0

    result = session_end(workspace, command=args.command, summary=args.summary, stage=args.stage)
    print("session-end ok")
    print(f"  summary: {result['summary']}")
    print(f"  review: {result['review']}")
    print(f"  pending writes: {result['pending']}")
    for action in result["actions"]:
        print(f"  - {action}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
