#!/usr/bin/env python3
"""Mid-build clarification: what an implementation plan names that the spec and task never do.

Doubts were asked at session start and in grill, and then not again. But the moment an
agent discovers the spec is silent is mid-task - when its own plan reaches for a file,
an endpoint, or a setting nobody wrote down. Decoupling that detection from execution
raised resolve rate from 61.2% to 69.4%, within 1.4 points of fully specified tasks,
with questions spread across early and middle execution rather than front-loaded
(arXiv:2603.26233).

This is the deterministic half (`AGENTS.md` #4). It extracts what a plan names - file
paths, HTTP endpoints, environment variables, backticked identifiers - and reports the
ones that appear in none of: the active feature's spec, plan and tasks; the active task
in `plan/BUILD_CONTEXT.md`; `CONTEXT.md`; `DECISIONS.md`; `plan/main_plan.md`. The
agent turns each finding into a doubt with a recommended default, or explains why it is
implied. Nothing here asks the model whether the plan "looks in scope".
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

sys.path.insert(0, str(Path(__file__).resolve().parent))

PATH = re.compile(r"(?<![\w/.-])(?:[\w.-]+/)+[\w.-]+\.[A-Za-z0-9]{1,6}\b")
ENDPOINT = re.compile(r"(?<![\w/])/(?:api|v\d+|graphql|webhooks?)(?:/[\w{}:.-]+)+")
ENV_VAR = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
BACKTICK = re.compile(r"`([^`\n]{3,80})`")

IGNORED_ENV = {"TASKS_YML", "BUILD_CONTEXT", "SESSION_MANIFEST", "MAIN_PLAN", "HANDOFF_MD"}


def _read(path: Path, limit: int = 200_000) -> str:
    try:
        from loop_write import is_ledger, load

        text = load(path)
        return text if is_ledger(path) else text[:limit]
    except OSError:
        return ""


def reference_text(workspace: Path) -> str:
    from task_context import render, routing_text

    chunks = [
        render(workspace) if (workspace / "TASKS.yml").is_file() else routing_text(workspace),
        _read(workspace / "CONTEXT.md"),
        _read(workspace / "DECISIONS.md"),
        _read(workspace / "plan" / "main_plan.md"),
    ]
    try:
        from feature_paths import feature_sections, read_active_feature

        feature = read_active_feature(workspace)
        if feature and feature.get("abs_path"):
            sections = feature_sections(Path(feature["abs_path"]))
            chunks.extend(str(value) for value in sections.values() if value)
    except Exception as _degraded_exc:  # noqa: BLE001 - a workspace without features still has a task
        _degraded_note("plan_check.reference_text", _degraded_exc)
        pass
    return "\n".join(chunks)


def _task_files(workspace: Path) -> list[str]:
    try:
        from task_context import active_task, parse_tasks

        task = active_task(parse_tasks(workspace))
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("plan_check._task_files", _degraded_exc)
        return []
    files = (task or {}).get("files") or []
    return [files] if isinstance(files, str) else [str(f) for f in files]


def _mentioned(token: str, reference: str) -> bool:
    if token in reference:
        return True
    name = token.rsplit("/", 1)[-1]
    return len(name) >= 6 and name in reference


def check(workspace: Path, plan_text: str) -> list[dict]:
    """Findings, each with the kind, the token, and the question to raise."""
    reference = reference_text(workspace)
    task_files = _task_files(workspace)
    try:
        from verification import code_root

        root = code_root(workspace)
    except Exception:  # noqa: BLE001
        root = workspace
    findings: list[dict] = []
    seen: set[str] = set()

    def add(kind: str, token: str, question: str) -> None:
        if token in seen:
            return
        seen.add(token)
        findings.append({"kind": kind, "token": token, "question": question})

    for raw in ENDPOINT.findall(plan_text):
        token = raw.rstrip(".,;:)")
        if not _mentioned(token, reference):
            add("endpoint", token, f"The plan adds or calls `{token}`, which the spec and task never mention. Is this endpoint in scope, and what is its contract?")

    for raw in PATH.findall(plan_text):
        token = raw.rstrip(".,;:)")
        if token.startswith(("http", "www.")) or _mentioned(token, reference):
            continue
        if any(token.endswith(f.strip().lstrip("./")) for f in task_files if f.strip()):
            continue
        exists = (root / token).exists()
        if exists:
            if task_files:
                add("file", token, f"The plan changes `{token}`, which is outside the task's `files:`. Should this task touch it?")
        else:
            add("file", token, f"The plan creates `{token}`, which the spec and task never mention. Is it part of this task?")

    for token in ENV_VAR.findall(plan_text):
        if token in IGNORED_ENV or _mentioned(token, reference):
            continue
        add("setting", token, f"The plan depends on `{token}`, which no plan, decision or context file defines. Where does its value come from, and is it a secret?")

    for token in BACKTICK.findall(plan_text):
        token = token.strip()
        if " " in token or token.startswith(("loop ", "python ", "-")) or token in seen:
            continue
        if PATH.fullmatch(token) or ENDPOINT.fullmatch(token) or ENV_VAR.fullmatch(token):
            continue
        if len(token) >= 4 and not _mentioned(token, reference):
            add("identifier", token, f"The plan introduces `{token}`, which the spec never names. Is it a new concept - and does `CONTEXT.md` need a word for it?")
    return findings


ENV_USE = re.compile(
    r"""(?:environ(?:\.get)?\s*[\[(]\s*['"]|getenv\(\s*['"]|process\.env\.|ENV\[\s*['"]|env::var\(\s*")([A-Z][A-Z0-9_]{2,})"""
)


def diff_text(workspace: Path) -> tuple[str, list[str]]:
    """Added lines and changed paths in the working tree, for checking the build itself."""
    try:
        import verification

        root = verification.code_root(workspace)
        top = verification._git_top(root)
        changed = verification.changed_files(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - no repository, nothing to check
        _degraded_note("plan_check.diff_text", _degraded_exc)
        return "", []
    if top is None:
        return "", changed
    added = [
        line[1:] for line in verification._git(top, "diff", "HEAD", "-U0").stdout.splitlines()
        if line.startswith("+") and not line.startswith("+++")
    ]
    tracked = set(verification._git(top, "ls-files").stdout.splitlines())
    for rel in changed:
        if rel not in tracked:
            added.extend(_read(top / rel, 50_000).splitlines())
    return "\n".join(added), changed


def check_diff(workspace: Path) -> list[dict]:
    """What the build changed that the spec and task never mention.

    The same rule as `check`, applied to the code rather than the plan, so it runs
    wherever `loop check` or converge runs - in every harness, with no model asked to
    remember a step. Only files, endpoints and settings the code actually reads count;
    identifiers in code are not concepts.
    """
    added, changed = diff_text(workspace)
    if not added and not changed:
        return []
    pseudo_plan = " ".join(changed) + "\n" + "\n".join(ENDPOINT.findall(added))
    settings = sorted(set(ENV_USE.findall(added)))
    findings = [f for f in check(workspace, pseudo_plan) if f["kind"] in ("file", "endpoint")]
    reference = reference_text(workspace)
    for token in settings:
        if not _mentioned(token, reference):
            findings.append({"kind": "setting", "token": token,
                             "question": f"The code reads `{token}`, which no plan, decision or context file defines. Where does its value come from, and is it a secret?"})
    return findings


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--plan", default="", help="File holding the implementation plan.")
    parser.add_argument("--text", default="", help="The plan as text.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    workspace = resolve_workspace(args.workspace)
    text = args.text or (_read(Path(args.plan)) if args.plan else sys.stdin.read())
    findings = check(workspace, text)
    if args.json:
        print(json.dumps(findings, indent=2))
    elif not findings:
        print("plan-check: everything the plan names is in the spec, the task, or the context.")
    else:
        print(f"plan-check: {len(findings)} thing(s) the spec and task never mention - raise each as a doubt with a default, or say why it is implied:")
        for item in findings:
            print(f"- [{item['kind']}] {item['question']}")
    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
