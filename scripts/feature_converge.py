#!/usr/bin/env python3
"""Compare active feature spec/plan/tasks against TASKS.yml and repo signals."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
from datetime import date
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

from feature_paths import feature_artifact_paths, read_active_feature
from workspace_utils import resolve_workspace


# A reader that *decides* on a file gets all of it. These budgets exist for text
# embedded in a rendered report; applying them before a parse silently answered
# from a fraction of the file. On a real workspace that meant 79% of TASKS.yml of TASKS.yml
# was invisible so id cross-referencing ran on a fifth of the tasks.
FULL_FILE = 2_000_000

def read_text(path: Path, limit: int = 8000) -> str:
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8", errors="ignore")[:limit]


def extract_task_ids(tasks_yml: str) -> set[str]:
    return set(re.findall(r"id:\s*(TASK-\d+)", tasks_yml))


def extract_feature_task_lines(tasks_md: str) -> list[str]:
    lines: list[str] = []
    for line in tasks_md.splitlines():
        stripped = line.strip()
        if stripped.startswith("- [ ]") or stripped.startswith("- [x]") or stripped.startswith("- [X]"):
            lines.append(stripped)
        elif re.match(r"^-\s+TASK-\d+", stripped):
            lines.append(stripped)
    return lines


def unchecked_feature_tasks(tasks_md: str) -> list[str]:
    return [ln for ln in extract_feature_task_lines(tasks_md) if ln.startswith("- [ ]")]


def render_report(
    workspace: Path,
    feature: dict,
    artifacts: dict[str, Path],
    gaps: list[str],
    suggestions: list[str],
) -> str:
    lines = [
        "# Feature Converge Report",
        "",
        f"**Updated:** {date.today().isoformat()}",
        f"**Feature:** `{feature.get('path')}` - {feature.get('title', '')}",
        "",
        "## Artifact status",
        "",
    ]
    for name, path in artifacts.items():
        status = "ok" if path.exists() else "missing"
        rel = path.relative_to(workspace).as_posix() if path.exists() else str(path.name)
        lines.append(f"- `{rel}` ({status})")
    lines.extend(["", "## Gaps", ""])
    if gaps:
        lines.extend(f"- {g}" for g in gaps)
    else:
        lines.append("- No critical gaps detected.")
    lines.extend(["", "## Suggested follow-ups", ""])
    if suggestions:
        lines.extend(f"- {s}" for s in suggestions)
    else:
        lines.append("- Continue `/develop-product` on unchecked tasks.")
    lines.extend(
        [
            "",
            "## Next",
            "",
            "- Update `TASKS.yml` via `skills/plan-loop/phases/task-compiler.md` if gaps are real.",
            "- Re-run `/feature-converge` after implementation slices.",
            "",
        ]
    )
    return "\n".join(lines)


def _int(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _git(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(root), *args], capture_output=True, text=True,
                          check=False, encoding="utf-8", errors="replace")


def _task_under_convergence(workspace: Path) -> dict | None:
    try:
        from task_context import ACTIVE_STATUSES, parse_tasks

        tasks = parse_tasks(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - no task model, nothing to cap
        _degraded_note("feature_converge._task_under_convergence", _degraded_exc)
        return None
    for statuses in (ACTIVE_STATUSES, ("review", "verifying")):
        for task in tasks:
            if str(task.get("status", "")).lower() in statuses:
                return task
    return None


def _changed_lines(root: Path) -> int:
    total = 0
    for line in _git(root, "diff", "HEAD", "--numstat").stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            total += int(parts[0]) + int(parts[1])
    for rel in _git(root, "ls-files", "--others", "--exclude-standard").stdout.splitlines():
        try:
            total += len((root / rel).read_text(encoding="utf-8", errors="ignore").splitlines())
        except OSError:
            continue
    return total


def _duplicates(root: Path, task_id: str) -> list[str]:
    """Other branches or open pull requests that already carry this task."""
    found: list[str] = []
    current = _git(root, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    branches = [b.strip() for b in _git(root, "branch", "-a", "--format=%(refname:short)").stdout.splitlines()]
    others = [b for b in branches if task_id.lower() in b.lower() and b != current and not b.endswith("/" + current)]
    if others:
        found.append(f"{task_id} also appears on branch(es) {', '.join(others[:3])} - reconcile before continuing.")
    if os.environ.get("LOOP_NO_GH") != "1" and shutil.which("gh"):
        try:
            result = subprocess.run(
                ["gh", "pr", "list", "--state", "open", "--search", task_id, "--json", "number,title,headRefName"],
                cwd=root, capture_output=True, text=True, timeout=20, check=False,
            )
            if result.returncode == 0:
                prs = [p for p in json.loads(result.stdout or "[]") if p.get("headRefName") != current]
                if prs:
                    listed = ", ".join(f"#{p['number']}" for p in prs[:3])
                    found.append(f"{task_id} matches open pull request(s) {listed} - reconcile before continuing.")
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
            pass
    return found


ACCEPTANCE_ID = re.compile(r"\bAC-\d+\b")


def acceptance_gaps(workspace: Path, task: dict) -> list[str]:
    """Acceptance ids no test names.

    The task compiler numbers acceptance lines (`AC-1: ...`) and a test cites the id in
    its name or a comment, so "every acceptance line has a test" is a lookup instead of a
    reviewer's impression. Tasks written without ids are not flagged.
    """
    lines = task.get("acceptance") or []
    lines = [lines] if isinstance(lines, str) else lines
    ids = sorted({m for line in lines for m in ACCEPTANCE_ID.findall(str(line))})
    if not ids:
        return []
    try:
        import verification

        base, tests = verification._all_tests(verification.code_root(workspace))
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("feature_converge.acceptance_gaps", _degraded_exc)
        return []
    corpus = "\n".join((base / rel).read_text(encoding="utf-8", errors="ignore") for rel in tests if (base / rel).is_file())
    corpus += "\n" + "\n".join(tests)
    missing = [i for i in ids if not re.search(rf"\b{re.escape(i)}\b|{re.escape(i.replace('-', '_').lower())}", corpus)]
    return [f"{task['id']}: {', '.join(missing)} named by no test - name the acceptance id in the test that proves it."] if missing else []


def size_and_duplicate_gaps(workspace: Path) -> list[str]:
    """A diff over the task's cap, and other branches or pull requests carrying the task.

    Agent pull requests that were not merged were larger and touched more files, and
    duplicates were 23% of the rejected ones (33,596 agent PRs, arXiv:2601.15195).
    """
    task = _task_under_convergence(workspace)
    if not task:
        return []
    try:
        import verification

        changed = verification.changed_files(workspace)
        root = verification.code_root(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - no git repo, nothing to measure
        _degraded_note("feature_converge.size_and_duplicate_gaps", _degraded_exc)
        return []
    if _git(root, "rev-parse", "--git-dir").returncode != 0:
        return []
    gaps: list[str] = []
    max_files = _int(task.get("max_files"))
    if max_files and len(changed) > max_files:
        gaps.append(f"{task['id']} changes {len(changed)} files; its cap is {max_files}. Split the task or record why.")
    max_loc = _int(task.get("max_loc"))
    if max_loc:
        loc = _changed_lines(root)
        if loc > max_loc:
            gaps.append(f"{task['id']} changes {loc} lines; its cap is {max_loc}. Split the task or record why.")
    gaps.extend(_duplicates(root, str(task["id"])))
    gaps.extend(acceptance_gaps(workspace, task))
    return gaps


def converge(workspace: Path) -> tuple[Path | None, list[str]]:
    feature = read_active_feature(workspace)
    task_gaps = size_and_duplicate_gaps(workspace)
    if not feature:
        return None, task_gaps + ["No active feature. Run `loop feature new \"<title>\"` first."]
    feat = Path(feature["abs_path"])
    artifacts = feature_artifact_paths(feat)
    # A feature is one document with `##` sections now; `feature_sections` reads it
    # from there, or from the legacy folder on a workspace that has not migrated.
    # Checking sections rather than files also stops an empty scaffold file from
    # reading as present, which is how a blank `research.md` used to report "(ok)".
    from feature_paths import feature_sections, merged_feature

    part = feature_sections(feat)
    gaps: list[str] = []
    suggestions: list[str] = []

    if not part["spec"]:
        gaps.append("Missing spec - run `/feature-new` or complete the spec during `/plan-loop`.")
    if not part["tasks"]:
        gaps.append("Missing tasks - run `skills/plan-loop/phases/task-compiler.md` after the plan.")
    if part["spec"] and not part["clarifications"]:
        suggestions.append("Run `/spec-clarify` before locking the plan.")
    if part["spec"] and not part["checklist"]:
        suggestions.append("Run `/spec-checklist` to validate requirement quality.")

    tasks_md = part["tasks"]
    open_tasks = unchecked_feature_tasks(tasks_md)
    if tasks_md and open_tasks:
        suggestions.append(f"{len(open_tasks)} unchecked task(s) - continue `/develop-product`.")
    elif tasks_md:
        suggestions.append("All feature tasks checked - run `/prod-gap` for release readiness.")

    tasks_yml = read_text(workspace / "TASKS.yml", FULL_FILE)
    if tasks_md and tasks_yml:
        yaml_ids = extract_task_ids(tasks_yml)
        if yaml_ids and not any("TASK-" in ln for ln in extract_feature_task_lines(tasks_md)):
            gaps.append("feature tasks do not reference TASKS.yml ids - sync via task-compiler.")

    gaps.extend(task_gaps)
    try:
        import plan_check

        for item in plan_check.check_diff(workspace):
            suggestions.append(f"spec-silent [{item['kind']}] {item['question']}")
    except Exception as _degraded_exc:  # noqa: BLE001 - a plan check that cannot run never blocks converge
        _degraded_note("feature_converge.converge", _degraded_exc)
        pass
    report_path = artifacts["converge"]
    findings = gaps + suggestions
    if merged_feature(feat):
        return None, findings
    if gaps:
        report_path.write_text(
            render_report(workspace, feature, artifacts, gaps, suggestions),
            encoding="utf-8",
        )
    elif report_path.exists():
        # Converged since the last run: the report described gaps that are now closed,
        # and leaving it would keep asserting them.
        report_path.unlink()
    return (report_path if gaps else None), findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Converge active feature vs tasks and plan state.")
    parser.add_argument("--workspace", default=None)
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)
    report, messages = converge(workspace)
    for msg in messages:
        print(msg)
    if report is not None:
        print(f"Wrote {report}")
    elif not messages:
        print("Feature converged - nothing outstanding, no report written.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
