#!/usr/bin/env python3
"""Run a focused pre-production release readiness check."""

from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

from source_tree_scan import scan_source_tree
from workspace_utils import (
    append_session_log,
    bullet,
    extract_line,
    keep_report,
    load_template,
    print_report,
    read_text,
    render_template as render,
    resolve_workspace,
)


# A reader that *decides* on a file gets all of it. These budgets exist for text
# embedded in a rendered report; applying them before a parse silently answered
# from a fraction of the file. On a real workspace that meant 78% of GATES.yml of GATES.yml
# was invisible so the release verdict rested on a fifth of the gates.
FULL_FILE = 2_000_000

def _hierarchy(workspace: Path) -> dict:
    """Sub-product readiness. Failure-safe - never blocks the release check."""
    try:
        from scope_readiness import readiness

        return readiness(workspace)
    except Exception as _degraded_exc:
        _degraded_note("release_check._hierarchy", _degraded_exc)
        return {"children": 0, "blockers": []}


def assess(workspace: Path) -> dict:
    """What blocks release, what merely warns, and what already passes.

    Split out of `analyze` so readiness can be *reported* without rendering and
    writing the report. Release state was previously invisible until the very
    end of a build, which is the pattern that gets found reactively - during the
    release, when unpicking is most expensive.
    """
    from memory_paths import main_plan_file

    main_plan = read_text(main_plan_file(workspace))
    gates = read_text(workspace / "GATES.yml", FULL_FILE)
    gap_name = "plan/PROD-GAP.md"
    prod_gap = read_text(workspace / gap_name)
    test_plan = read_text(workspace / "docs" / "TEST_PLAN.md")
    current_state = read_text(workspace / "CURRENT_STATE.md")

    findings = scan_source_tree(workspace)

    blockers: list[str] = []
    warnings: list[str] = []
    passed: list[str] = []

    if "Status: **UNINITIALIZED**" in main_plan:
        blockers.append("Product plan is uninitialized.")
    else:
        passed.append("Product plan is initialized.")

    if test_plan:
        passed.append("`docs/TEST_PLAN.md` exists.")
    else:
        warnings.append("Missing `docs/TEST_PLAN.md`.")

    if findings.source_root and findings.scanned_files:
        passed.append(f"Scanned {findings.scanned_files} source files under `{findings.source_root}`.")
    else:
        warnings.append("No product source tree detected for release checks.")

    blockers.extend(findings.p0)
    warnings.extend(findings.p1)
    warnings.extend(findings.p2)

    if "G-RELEASE-01" in gates and "pass" not in gates.lower():
        blockers.append("Release gate `G-RELEASE-01` is not marked passed.")
    if "G-SECURITY-01" in gates and "pass" not in gates.lower():
        warnings.append("Security gate `G-SECURITY-01` is not marked passed.")

    if "## P0 Gaps" in prod_gap and "- None" not in prod_gap:
        warnings.append(f"Review P0 gaps in `{gap_name}` before release.")

    # A platform is not releasable while a sub-product it maps is unplanned or
    # contradicts the master plan.
    hierarchy = _hierarchy(workspace)
    if hierarchy["blockers"]:
        blockers.extend(hierarchy["blockers"])
    elif hierarchy["children"]:
        passed.append(f"All {hierarchy['children']} linked sub-product(s) align with the master plan.")

    for label, items in (
        ("Tests", [item for item in findings.technical if "test" in item.lower()]),
        ("CI", [item for item in findings.release if "CI" in item or "workflow" in item.lower()]),
        ("Env", [item for item in findings.technical if "env" in item.lower()]),
        ("Secrets", findings.security),
        ("Docs", [item for item in findings.technical if "README" in item]),
        ("Deploy", [item for item in findings.release if "container" in item.lower() or "deploy" in item.lower()]),
        ("Rollback", [item for item in findings.release if "rollback" in item.lower()]),
        ("Monitoring", [item for item in findings.release if "monitor" in item.lower()]),
    ):
        if not items and label in {"Tests", "CI", "Env", "Docs"}:
            warnings.append(f"{label} check needs attention.")
        elif items:
            warnings.extend(items)

    ready = not blockers
    status = "READY" if ready and not warnings else "NOT READY" if blockers else "READY WITH WARNINGS"
    return {
        "blockers": blockers,
        "warnings": warnings,
        "passed": passed,
        "ready": ready,
        "status": status,
        "findings": findings,
        "main_plan": main_plan,
        "current_state": current_state,
        "prod_gap": f"See `{gap_name}`." if prod_gap else "",
    }


def analyze(workspace: Path) -> str:
    state = assess(workspace)
    blockers, warnings, passed = state["blockers"], state["warnings"], state["passed"]
    status, prod_gap = state["status"], state["prod_gap"]
    main_plan, current_state = state["main_plan"], state["current_state"]

    return render(
        load_template("release_check.template.md"),
        {
            "UPDATED_DATE": date.today().isoformat(),
            "PRODUCT_NAME": extract_line(main_plan, "- **Name", "Uninitialized"),
            "PHASE": _phase(workspace, current_state),
            "RELEASE_STATUS": status,
            "BLOCKERS": bullet(blockers),
            "WARNINGS": bullet(warnings),
            "PASSED": bullet(passed),
            "PROD_GAP_EXCERPT": prod_gap or "_No gap report yet. Run `/prod-gap`._",
            "NEXT_COMMAND": "/prod-gap" if blockers else "/develop-product",
        },
    )


def _phase(workspace: Path, current_state: str) -> str:
    """The phase a state page names, or, where the workspace keeps one record and no such page, the task in hand's."""
    said = extract_line(current_state, "**Phase", "Unknown")
    if said != "Unknown":
        return said
    from loop_write import in_record
    from task_context import standing

    return (standing(workspace).get("phase") if in_record(workspace / "TASKS.yml") else "") or "Unknown"


def main() -> int:
    parser = argparse.ArgumentParser(description="Print the release check of a product workspace.")
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    parser.add_argument("--output", default=None, help="Also write the whole report to this file.")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)
    report = analyze(workspace)
    output = keep_report(workspace, "RELEASE_CHECK.md", report, args.output)
    append_session_log(workspace, "Release check", ["Updated `RELEASE_CHECK.md`."])
    print_report(output, report, "Product", "Blockers", "Warnings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
