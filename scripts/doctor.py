#!/usr/bin/env python3
"""Health-check the Loop Engineering OS runtime and active product workspace."""

from __future__ import annotations

import argparse
import importlib.util
import subprocess
import sys
from datetime import date
from pathlib import Path

from workspace_utils import (
    ROOT,
    bullet,
    keep_report,
    load_config,
    load_template,
    print_report,
    render_template as render,
    resolve_workspace,
)


# The routers are skills: `commands/` was folded into `skills/` (scripts/merge_commands_into_skills.py), so a
# fresh install has no commands/ folder to check.
REQUIRED_TOOL_PATHS = [
    "AGENTS.md",
    "skills/plan-loop/SKILL.md",
    "skills/develop-product/SKILL.md",
    "skills/loop-engine/SKILL.md",
    "scripts/validate_template.py",
    "scripts/validate_outputs.py",
    "scripts/workspace_registry.py",
]

PRODUCT_STATE_FILES = [
    "plan/main_plan.md",
    "DOUBTS.md",
    "TASKS.yml",
    "GATES.yml",
    "HANDOFF.md",
    "CURRENT_STATE.md",
]

SCRIPT_IMPORTS = [
    "detect_workspace",
    "status",
    "sync_loop_state",
    "release_check",
    "deployment_plan",
    "deployment_topics",
    "loop_home",
    "workspace_resolver",
    "memory_paths",
    "memory_curator",
    "session_recall",
    "session_history",
    "session_search",
    "state_db_export",
    "skill_resolver",
    "pending_writes",
    "loop_cli",
    "migrate_import",
    "loop_update",
    "migrate_workspace",
    "prod_gap",
    "source_tree_scan",
    "workspace_tree",
    "hierarchy_drift",
]


def check_exists(path: Path, label: str, errors: list[str], warnings: list[str], required: bool = True) -> None:
    if path.exists():
        return
    message = f"{label}: missing `{path}`"
    if required:
        errors.append(message)
    else:
        warnings.append(message)


def run_validator(script_name: str) -> tuple[bool, str]:
    script = ROOT / "scripts" / script_name
    if not script.exists():
        return False, f"missing script `{script_name}`"
    result = subprocess.run(
        [sys.executable, str(script)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip() or f"{script_name} exited {result.returncode}"


def check_script_imports(errors: list[str]) -> None:
    scripts_dir = ROOT / "scripts"
    if str(scripts_dir) not in sys.path:
        sys.path.insert(0, str(scripts_dir))
    for module_name in SCRIPT_IMPORTS:
        path = scripts_dir / f"{module_name}.py"
        if not path.exists():
            errors.append(f"script import check: missing `{path.name}`")
            continue
        spec = importlib.util.spec_from_file_location(module_name, path)
        if spec is None or spec.loader is None:
            errors.append(f"script import check: cannot load `{module_name}.py`")
            continue
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:  # noqa: BLE001 - report import failures clearly
            errors.append(f"script import check: `{module_name}.py` failed to import ({exc})")


def check_template_repo_clean(errors: list[str], warnings: list[str]) -> None:
    main_plan = ROOT / "templates" / "starter" / "plan" / "main_plan.md"
    if main_plan.exists() and "Status: **UNINITIALIZED**" not in main_plan.read_text(encoding="utf-8", errors="ignore"):
        warnings.append("Starter template `templates/starter/plan/main_plan.md` is initialized; it must stay UNINITIALIZED.")

    step_files = list((ROOT / "plan").glob("step_*.md"))
    if step_files:
        warnings.append("Tool repo contains product step files; keep step plans in the product workspace.")


def _check_session_history(workspace: Path, db_path: Path, passes: list[str], warnings: list[str]) -> None:
    """The session history is two JSONL files; a leftover `state.db` still holds rows they lack."""
    import json

    for rel in (".loop/events.jsonl", ".loop/sessions-legacy.jsonl"):
        path = workspace / rel
        if not path.is_file():
            continue
        lines = [line for line in path.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
        torn = 0
        for line in lines:
            try:
                json.loads(line)
            except ValueError:
                torn += 1
        if torn:
            warnings.append(f"`{rel}`: {torn} of {len(lines)} line(s) unreadable; search skips them.")
        else:
            passes.append(f"`{rel}` parses ({len(lines)} line(s)).")
    if db_path.exists():
        held = workspace / ".loop" / "backups" / "state-db" / "MOVE_PENDING.json"
        if held.exists():
            warnings.append("`state.db` rows are exported but the file was in use; the next session start moves it.")
        else:
            warnings.append("`state.db` is not exported yet; run `loop update` or "
                            "`python scripts/state_db_export.py --workspace <path>` (copies its rows, then moves it aside).")


def check_memory_health(workspace: Path, errors: list[str], warnings: list[str], passes: list[str]) -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    from loop_home import loop_home, registry_path
    from memory_curator import detect_drift, usage_report
    from memory_paths import (
        MEMORY_CHAR_LIMIT,
        USER_CHAR_LIMIT,
        memory_file,
        state_db,
        user_file,
    )
    from pending_writes import list_pending
    from skill_resolver import validate_user_skills

    mem_path = memory_file(workspace)
    user_path = user_file(workspace)

    if mem_path.exists():
        mem_text = mem_path.read_text(encoding="utf-8", errors="ignore")
        usage = usage_report(mem_text, MEMORY_CHAR_LIMIT)
        if usage["over"]:
            warnings.append(f"Memory over limit: {usage['chars']}/{usage['limit']} chars in `{mem_path.name}`.")
        else:
            passes.append(f"Memory within limit: {usage['chars']}/{usage['limit']} chars.")
    else:
        warnings.append("Canonical memory file missing.")

    if user_path.exists():
        user_text = user_path.read_text(encoding="utf-8", errors="ignore")
        usage = usage_report(user_text, USER_CHAR_LIMIT)
        if usage["over"]:
            warnings.append(f"USER profile over limit: {usage['chars']}/{usage['limit']} chars.")

    drift = detect_drift(workspace)
    for item in drift:
        warnings.append(item)

    pending = list_pending(workspace)
    if pending:
        warnings.append(f"{len(pending)} pending staged write(s) under `.loop/pending/`.")

    _check_session_history(workspace, state_db(workspace), passes, warnings)

    skill_issues = validate_user_skills(workspace)
    for issue in skill_issues:
        warnings.append(issue)

    reg = registry_path()
    if reg.exists():
        passes.append(f"LOOP_HOME registry present: `{loop_home()}`")

    check_hierarchy_health(workspace, errors, warnings, passes)
    check_scope_health(workspace, errors, warnings, passes)
    check_plan_reconcile(workspace, errors, warnings, passes)


def check_plan_reconcile(workspace: Path, errors: list[str], warnings: list[str], passes: list[str]) -> None:
    """Live plan files must not still tell a story the plan has retired."""
    try:
        from plan_reconcile import check as reconcile_check
    except ImportError as exc:  # pragma: no cover - defensive
        errors.append(f"plan-reconcile check: cannot import plan_reconcile ({exc})")
        return
    try:
        findings = reconcile_check(workspace)
    except Exception as exc:  # noqa: BLE001 - doctor must never fail on a validator
        warnings.append(f"plan-reconcile check skipped: {exc}")
        return
    blockers = [f for f in findings if f.get("level") == "blocker"]
    reviews = [f for f in findings if f.get("level") == "review"]
    if blockers:
        warnings.append(
            f"{len(blockers)} plan-reconcile blocker(s): live files cite dead planning - `loop plan-reconcile check`."
        )
    elif not findings:
        passes.append("Plan surface consistent: no live citations of retired planning.")
    if reviews:
        warnings.append(
            f"{len(reviews)} plan-reconcile review item(s) (e.g. DEPLOYMENT_PLAN.md behind latest decisions)."
        )


def check_hierarchy_health(workspace: Path, errors: list[str], warnings: list[str], passes: list[str]) -> None:
    """Broken links and one-way parent/child relationships."""
    try:
        from workspace_tree import ROLE_STANDALONE, read_meta, refresh, resolve_children
    except ImportError as exc:  # pragma: no cover - defensive
        errors.append(f"hierarchy check: cannot import workspace_tree ({exc})")
        return

    try:
        tree = refresh(workspace)
    except Exception as exc:  # noqa: BLE001
        errors.append(f"hierarchy check failed: {exc}")
        return

    if not tree.get("enabled") or tree.get("role") == ROLE_STANDALONE:
        return

    for child in tree.get("children") or []:
        if child.get("missing"):
            errors.append(
                f"Sub-product `{child['name']}` is linked but missing at `{child['path']}` - "
                f"restore the folder, or absorb it with `loop scope absorb`."
            )
            continue
        if not child.get("map_id"):
            warnings.append(f"Sub-product `{child['name']}` has no `plan/PRODUCT_MAP.md` row.")

    parent = tree.get("parent")
    if parent:
        siblings = {c["folder"] for c in resolve_children(parent["data_dir"])}
        if tree["folder"].resolve() not in siblings:
            warnings.append(
                f"Parent `{parent['name']}` does not list this workspace - the link is one-way. "
                f"Fold it in with `loop scope absorb {tree['folder']}`."
            )
        elif read_meta(workspace).get("parent"):
            passes.append(f"Hierarchy link healthy: sub-product of `{parent['name']}`.")

    if tree.get("children"):
        passes.append(f"Hierarchy link healthy: {len(tree['children'])} sub-product(s) resolved.")


def check_scope_health(workspace: Path, errors: list[str], warnings: list[str], passes: list[str]) -> None:
    """Scopes, their cross-scope findings, and sub-products still holding a workspace.

    The last one is the reason this check exists at all: a unified workspace that still
    has a child `.loop-engineer/` next to it resolves *there* whenever anyone works in
    that folder, so the sub-product is planned twice and neither copy is wrong on its
    face. Naming it here is cheaper than discovering it from a divergent plan.
    """
    try:
        import scope_paths as sp
        import scope_state
        import contracts as ct
    except ImportError as exc:  # pragma: no cover - defensive
        errors.append(f"scope check: cannot import scope modules ({exc})")
        return

    if sp.workspace_mode(workspace) != "unified":
        return

    scopes = sp.list_scopes(workspace)
    passes.append(f"Unified workspace: {len(scopes)} sub-product scope(s) under `plan/products/`.")

    for scope in scopes:
        if not scope.map_id:
            warnings.append(
                f"Scope `{scope.slug}` has no `map_id` in scope.json - "
                f"the PRODUCT_MAP row it belongs to cannot be resolved."
            )
        if not scope.code_dir:
            warnings.append(
                f"Scope `{scope.slug}` has no code dir yet - `/plan-loop` should ask how its code is laid out."
            )

    tasks = scope_state.load_tasks(workspace)
    for item in scope_state.unresolved_blockers(tasks):
        errors.append(f"Dangling reference: {item}")
    for clash in scope_state.duplicate_gate_ids(scope_state.load_gates(workspace)):
        errors.append(f"Duplicate gate: {clash}")
    for finding in ct.check(workspace, tasks=tasks):
        (errors if finding.level == "error" else warnings).append(finding.line())

    _ordered, cycles = sp.dependency_order(workspace)
    for cycle in cycles:
        errors.append("Dependency cycle between scopes: " + " -> ".join(cycle))

    try:
        import scope_absorb

        leftovers = scope_absorb.discover(workspace)
    except Exception:  # noqa: BLE001
        leftovers = []
    for folder in leftovers:
        warnings.append(
            f"`{folder.name}` still has its own `.loop-engineer/` in a unified workspace - "
            f"working inside that folder resolves there, not here. "
            f"Run `loop scope absorb {folder.name} --dry-run` to see what folding it in would do."
        )


def diagnose(workspace: Path | None) -> tuple[str, int]:
    errors: list[str] = []
    warnings: list[str] = []
    passes: list[str] = []

    for rel in REQUIRED_TOOL_PATHS:
        check_exists(ROOT / rel, "tool file", errors, warnings)

    config = load_config()
    if config.get("current"):
        passes.append(f"Workspace registry current: `{config['current']}`")
    else:
        warnings.append("No registered current workspace; scripts fall back to current directory.")

    if workspace is not None:
        import loop_write

        # One record: questions, gates and progress are lists inside `TASKS.yml`, and no state page is kept.
        in_the_record = (*loop_write.OLD, "CURRENT_STATE.md") if loop_write.in_record(workspace / "TASKS.yml") else ()
        for rel in PRODUCT_STATE_FILES:
            if rel == "TASKS.yml" or rel not in in_the_record:
                check_exists(workspace / rel, "product-state file", errors, warnings, required=False)
        from memory_paths import main_plan_file

        if main_plan_file(workspace).exists():
            passes.append(f"Product workspace resolved: `{workspace}`")
    else:
        warnings.append("Could not resolve a product workspace.")

    check_script_imports(errors)
    check_template_repo_clean(errors, warnings)

    template_ok, template_output = run_validator("validate_template.py")
    if template_ok:
        passes.append("Template validation passed.")
    else:
        errors.append(f"Template validation failed: {template_output}")

    if workspace is not None:
        outputs_ok, outputs_output = run_validator_with_workspace("validate_outputs.py", workspace)
        if outputs_ok:
            passes.append("Product output validation passed.")
        else:
            warnings.append(f"Product output validation: {outputs_output}")

    if workspace is not None:
        check_memory_health(workspace, errors, warnings, passes)

    healthy = not errors
    status = "HEALTHY" if healthy else "UNHEALTHY"
    if healthy and warnings:
        status = "HEALTHY WITH WARNINGS"

    template = load_template("doctor.template.md")
    content = render(
        template,
        {
            "UPDATED_DATE": date.today().isoformat(),
            "OVERALL_STATUS": status,
            "WORKSPACE_PATH": str(workspace) if workspace else "unresolved",
            "PASSES": bullet(passes),
            "WARNINGS": bullet(warnings),
            "ERRORS": bullet(errors),
            "NEXT_COMMAND": "/sync-loop-state" if warnings else "/loop-engine",
        },
    )
    return content, 0 if healthy else 1


def run_validator_with_workspace(script_name: str, workspace: Path) -> tuple[bool, str]:
    script = ROOT / "scripts" / script_name
    result = subprocess.run(
        [sys.executable, str(script), "--workspace", str(workspace)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Loop Engineering OS health checks.")
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    parser.add_argument(
        "--output",
        default=None,
        help="Also write the whole report to this file. An older workspace keeps DOCTOR.md without it.",
    )
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)
    content, exit_code = diagnose(workspace)
    output = keep_report(workspace, "DOCTOR.md", content, args.output)
    print_report(output, content, "Overall Status", "Errors", "Warnings")
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
