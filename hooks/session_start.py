"""SessionStart hook of the Loop Engineer plugin: tells the agent where the plugin's copy of Loop lives.

Loop's skills name files relative to the app root (AGENTS.md, docs/, scripts/) and call the `loop` command. A plugin
host loads the skills from its own copy of this repository, so the agent is told that copy's path and how to run
`loop` from it. No install step is needed.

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


def main() -> int:
    try:
        root = Path(__file__).resolve().parents[1]
        python = Path(sys.executable).as_posix() if sys.executable else "python3"
        sys.stdout.write(json.dumps(payload(context(root, python), dict(os.environ))) + "\n")
    except Exception:  # noqa: BLE001 - a hook never fails the session
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
