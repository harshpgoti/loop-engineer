"""SessionStart hook of the Loop Engineer plugin: tells the agent where the plugin's copy of Loop lives.

Loop's skills name files relative to the app root (AGENTS.md, docs/, scripts/) and call the `loop` command. A plugin
host loads the skills from its own copy of this repository, so the agent is told that copy's path and how to run
`loop` from it. No install step is needed. In a workspace with one record it also runs the upkeep, code only.

Prints one JSON object: Cursor and Grok Build read `additional_context`; Claude Code and the hosts that run Claude
Code plugin hooks (Codex, the Grok CLI) read `hookSpecificOutput.additionalContext`. On any error it prints nothing
and exits 0, so a session never fails because of it. Standard library only.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def context(root: Path, python: str) -> str:
    app = root.as_posix()
    cli = (root / "scripts" / "loop_cli.py").as_posix()
    return (
        f"Loop Engineer plugin is enabled. Its app root is {app}. Loop skills name files relative to that root "
        "(AGENTS.md, docs/, skills/, scripts/, manifests/, templates/). "
        f"Before Loop work, read {app}/AGENTS.md. "
        f'Where a Loop skill runs `loop <args>`, use `loop` if it is on PATH, otherwise `"{python}" "{cli}" <args>`. '
        "Loop keeps its data in ~/.loop-engineer/data and in each product's workspace, never in the plugin folder."
    )


def payload(text: str, env: dict) -> dict:
    # Cursor may also set CLAUDE_PLUGIN_ROOT, and Claude Code reads both shapes without removing duplicates,
    # so exactly one shape is printed.
    if env.get("CURSOR_PLUGIN_ROOT"):
        return {"additional_context": text}
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}}


def workspace_of(folder: Path) -> Path | None:
    """The Loop workspace this session opened in: the folder, its `.loop-engineer`, or a parent's."""
    for base in (folder, *list(folder.parents)[:4]):
        for found in (base / ".loop-engineer", base):
            if (found / "plan").is_dir() and any((found / name).is_file() for name in ("TASKS.yml", "DOUBTS.md")):
                return found
    return None


def upkeep_line(root: Path, stdin: str) -> str:
    """Archive finished entries by code (scripts/upkeep.py). Its one line, or "" outside a converted workspace."""
    try:
        cwd = json.loads(stdin).get("cwd") if stdin.strip() else None
        workspace = workspace_of(Path(cwd or os.getcwd()).resolve())
        if workspace is None:
            return ""
        sys.path.insert(0, str(root / "scripts"))
        import upkeep

        return upkeep.run(workspace)
    except Exception:  # noqa: BLE001 - the agent still gets its context
        return ""


def main() -> int:
    try:
        root = Path(__file__).resolve().parents[1]
        python = Path(sys.executable).as_posix() if sys.executable else "python3"
        line = upkeep_line(root, "" if sys.stdin is None or sys.stdin.isatty() else sys.stdin.read())
        text = context(root, python) + (f" {line}." if line else "")
        sys.stdout.write(json.dumps(payload(text, dict(os.environ))) + "\n")
    except Exception:  # noqa: BLE001 - a hook never fails the session
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
