#!/usr/bin/env python3
"""Stack-agnostic developer-experience commands.

Implements the runtime half of `/lint`, `/test`, `/commit`. Each command
reads a workspace-level config (`<workspace>/.loop/dev_config.json`) to
discover the right commands to run for the current project.

Config schema (all fields optional; defaults are stack-agnostic fallbacks):

```json
{
  "lint": {
    "command": "ruff check .",
    "fix_command": "ruff check --fix .",
    "watch": false
  },
  "test": {
    "command": "pytest -q",
    "coverage_command": "pytest --cov=src --cov-report=term-missing",
    "watch": false
  },
  "format": {
    "command": "ruff format .",
    "check_command": "ruff format --check ."
  },
  "commit": {
    "template": "<type>(<scope>): <subject>\n\n<body>\n\n<footer>",
    "types": ["feat", "fix", "docs", "refactor", "test", "chore"],
    "max_subject_length": 72
  }
}
```

If the config file is absent, the commands emit a clear "no config" message
and exit non-zero. The user adds the file once per project; the chain
inherits it.
"""

from __future__ import annotations

import argparse
import json
import re
import shlex
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read_config(workspace: Path) -> dict:
    """The dev config that applies here. Inside an unattended run's worktree that is the main workspace's
    (LOOP_RUN_HOME), so `lint` and `format` run the project's commands, as `test` does (verification.config_home)."""
    import sys

    scripts = str(Path(__file__).resolve().parent)
    if scripts not in sys.path:
        sys.path.insert(0, scripts)
    from verification import config_home

    config_path = config_home(workspace) / ".loop" / "dev_config.json"
    if not config_path.exists():
        return {}
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def _run(cmd: str, workspace: Path, *, timeout: int = 300, full: bool = False) -> int:
    """Run a shell command in the workspace, print its output (a summary unless `full`), return its exit code."""
    from output_summary import summarize

    print(f"$ {cmd}")
    print(f"  (in {workspace})")
    try:
        result = subprocess.run(
            cmd, shell=True, cwd=workspace, timeout=timeout, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, encoding="utf-8", errors="replace",
        )
        print(result.stdout if full else summarize(result.stdout, passed=result.returncode == 0), end="")
        return result.returncode
    except subprocess.TimeoutExpired:
        print(f"  timeout after {timeout}s")
        return 124
    except (OSError, ValueError) as exc:
        print(f"  error: {exc}")
        return 1


def _run_argv(argv: list[str], workspace: Path, *, timeout: int = 300) -> int:
    """Like _run, without a shell: a commit message or a path is one argument, never shell text."""
    print(f"$ {shlex.join(argv)}")
    print(f"  (in {workspace})")
    try:
        return subprocess.run(argv, cwd=workspace, timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        print(f"  timeout after {timeout}s")
        return 124
    except (OSError, ValueError) as exc:
        print(f"  error: {exc}")
        return 1


def cmd_lint(workspace: Path, *, fix: bool = False, full: bool = False) -> int:
    config = _read_config(workspace).get("lint", {})
    cmd = config.get("fix_command" if fix else "command")
    if not cmd:
        print("No lint config found at <workspace>/.loop/dev_config.json -> 'lint.command'.")
        print("Add a config file with at minimum a 'lint.command' key. Example:")
        print('  {"lint": {"command": "ruff check ."}}')
        return 1
    return _run(cmd, workspace, full=full)


def cmd_test(workspace: Path, *, coverage: bool = False, task: str | None = None, full: bool = False) -> int:
    """Run the tests and record the run in the verification ledger.

    The record is what `loop verify done` and the build router read; an unrecorded
    pass is indistinguishable from a claimed one.
    """
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from verification import VerificationError, run_tests

    try:
        entry = run_tests(workspace, task=task, coverage=coverage, full=full)
    except VerificationError as exc:
        print(str(exc))
        return 1
    print(f"\nverification: {entry['id']} {'PASSED' if entry['passed'] else 'FAILED'} (exit {entry['exit_code']})")
    return 0 if entry["passed"] else 1


def cmd_format(workspace: Path, *, check: bool = False, full: bool = False) -> int:
    config = _read_config(workspace).get("format", {})
    cmd = config.get("check_command" if check else "command")
    if not cmd:
        print("No format config found at <workspace>/.loop/dev_config.json -> 'format.command'.")
        return 1
    return _run(cmd, workspace, full=full)


PATHSPEC_WILDCARDS = ("*", "?", "[")


def pathspec_problem(path: str, workspace: Path) -> str:
    """Why a --path value is not one explicit file or folder, or ''. git still reads pathspec magic (`:/`,
    `:(glob)`) and wildcards after `--`, and the repository's top folder is every file in it."""
    if path.startswith(":"):
        return "is pathspec magic (it starts with ':'), which git can widen to the whole repository"
    wild = next((mark for mark in PATHSPEC_WILDCARDS if mark in path), "")
    if wild:
        return f"holds the wildcard {wild!r}, which git expands to every file it matches"
    try:
        top = subprocess.run(["git", "-C", str(workspace), "rev-parse", "--show-toplevel"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", check=False, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    root = top.stdout.strip()
    if top.returncode != 0 or not root:
        return ""
    target = Path(path) if Path(path).is_absolute() else workspace / path
    try:
        if target.resolve() == Path(root).resolve():
            return "is the top folder of the repository, so it would commit every change in it"
    except OSError:
        return ""
    return ""


def cmd_commit(workspace: Path, *, message: str | None = None, paths: list[str] | tuple = ()) -> int:
    """Stage the named paths and commit only them, with a structured message.

    Never `git add -A`: that sweeps in whatever else is lying in the tree (a scratch file,
    a half-made change, a secret), so the caller names each path it means to commit. The
    commit format follows the conventional-commits template configured in
    `<workspace>/.loop/dev_config.json` `commit.template`.
    """
    config = _read_config(workspace).get("commit", {})
    template = config.get("template", "<type>(<scope>): <subject>")
    allowed_types = set(config.get("types", ["feat", "fix", "docs", "refactor", "test", "chore"]))
    max_subject = int(config.get("max_subject_length", 72))

    if not message:
        # No message provided; ask git for the staged diff and prompt the
        # user to author a message. The /commit command is normally
        # invoked with a message: /commit "feat(loop): add /lint".
        print("No commit message provided. Use:")
        print('  /commit "<type>(<scope>): <subject>"')
        print(f"  Allowed types: {', '.join(sorted(allowed_types))}")
        print(f"  Subject max length: {max_subject} chars")
        return 1

    # Validate the commit message against the template and the allowed types.
    first_line = message.splitlines()[0] if message else ""
    m = re.match(r"^(\w+)\(([^)]+)\):\s*(.+)$", first_line)
    if not m:
        print(f"Commit message does not match template:\n  {template}")
        print("Expected: <type>(<scope>): <subject>")
        return 1
    commit_type, _scope, subject = m.groups()
    if commit_type not in allowed_types:
        print(f"Commit type {commit_type!r} not in allowed types: {sorted(allowed_types)}")
        return 1
    if len(subject) > max_subject:
        print(f"Subject is {len(subject)} chars, max is {max_subject}")
        return 1
    paths = [str(path) for path in paths if str(path).strip()]
    if not paths:
        print("Nothing was staged: name each file or folder to commit with --path (repeat it per path).")
        print('  /commit --path src/app.py --path tests/test_app.py --message "fix(app): ..."')
        print("Staging everything (git add -A) would sweep in files that are not part of this change.")
        return 1
    for path in paths:
        why = pathspec_problem(path, workspace)
        if why:
            print(f"Nothing was staged: --path {path!r} {why}.")
            print("Name each file or folder of this change; a path that covers the whole repository is git add -A again.")
            return 1

    # Executable constraints before anything is staged: a credential value, an unscoped
    # tenant query, or a diff over the task's cap is a finding, not a commit.
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from constraints import check as check_constraints

    blocking = [f for f in check_constraints(workspace) if f["severity"] == "high"]
    if blocking:
        for finding in blocking:
            print(f"HIGH {finding['rule']} {finding['location']}: {finding['evidence']} - {finding['remediation']}")
        print("Commit stopped by `loop check`. Fix the findings above, then commit again.")
        return 1

    # Stage and commit exactly the named paths; anything staged earlier stays out of this commit.
    rc = _run_argv(["git", "add", "--", *paths], workspace)
    if rc != 0:
        return rc
    return _run_argv(["git", "commit", "-m", message, "--", *paths], workspace)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path)
    sub = parser.add_subparsers(dest="command", required=True)

    p_lint = sub.add_parser("lint", help="Run the project's linter")
    p_lint.add_argument("--fix", action="store_true", help="Run the fix variant if configured")

    p_test = sub.add_parser("test", help="Run the project's test suite")
    p_test.add_argument("--coverage", action="store_true", help="Run with coverage if configured")
    p_test.add_argument("--task", default=None, help="Task id the run verifies (default: the active task)")

    p_format = sub.add_parser("format", help="Format the project")
    p_format.add_argument("--check", action="store_true", help="Check formatting without writing")

    p_commit = sub.add_parser("commit", help="Stage the named paths and commit them with a structured message")
    p_commit.add_argument("--message", required=True, help="Commit message")
    p_commit.add_argument("--path", dest="paths", action="append", default=[],
                          help="A file or folder to commit; repeat per path. Required: nothing is staged without one. "
                               "Refused: pathspec magic (':...'), wildcards (* ? [) and the repository's top folder.")

    for command in (p_lint, p_test, p_format):
        command.add_argument("--full", action="store_true", help="Print the whole output, not the summary")

    args = parser.parse_args(argv)
    workspace = args.workspace.resolve()
    if args.command == "lint":
        return cmd_lint(workspace, fix=args.fix, full=args.full)
    if args.command == "test":
        return cmd_test(workspace, coverage=args.coverage, task=args.task, full=args.full)
    if args.command == "format":
        return cmd_format(workspace, check=args.check, full=args.full)
    if args.command == "commit":
        return cmd_commit(workspace, message=args.message, paths=args.paths)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())