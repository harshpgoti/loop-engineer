#!/usr/bin/env python3
"""One reader for hook payloads, whichever coding agent sent them.

Hooks are the one place harnesses differ in wire format. Claude Code sends
`{hook_event_name, tool_name, tool_input: {file_path}, cwd, stop_hook_active}` and
blocks on exit 2 (stderr is shown to the model). Cursor sends `{hook_event_name,
tool_name, tool_input, file_path, workspace_roots, cursor_version}`, denies tool use on
exit 2 or `{"permission": "deny"}`, and cannot block `stop` - it takes
`{"followup_message": ...}` instead.

Every Loop hook reads through `payload()` and answers through `block()` / `allow()`,
so a hook script never branches on the harness itself. A harness this module does not
recognise is treated like Claude Code: exit 2 plus a stderr reason is the most widely
shared convention. The runtime gates (`loop verify done`, the build router, closeout)
apply in every harness whether or not a hook is wired.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def payload() -> dict:
    try:
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else {}
    except (json.JSONDecodeError, OSError, ValueError):
        return {}


def harness(data: dict) -> str:
    if "cursor_version" in data or "workspace_roots" in data:
        return "cursor"
    return "claude"


def event(data: dict) -> str:
    return str(data.get("hook_event_name") or "").lower()


def tool_name(data: dict) -> str:
    return str(data.get("tool_name") or "")


def _tool_input(data: dict) -> dict:
    tool_input = data.get("tool_input")
    if isinstance(tool_input, str):
        try:
            tool_input = json.loads(tool_input)
        except json.JSONDecodeError:
            tool_input = {}
    return tool_input if isinstance(tool_input, dict) else {}


def file_path(data: dict) -> str:
    tool_input = _tool_input(data)
    for key in ("file_path", "path", "notebook_path", "target_file"):
        if tool_input.get(key):
            return str(tool_input[key])
    return str(data.get("file_path") or "")


def command_text(data: dict) -> str:
    tool_input = _tool_input(data)
    if tool_input.get("command"):
        return str(tool_input["command"])
    return str(data.get("command") or "")


def project_dir(data: dict) -> Path:
    roots = data.get("workspace_roots")
    if isinstance(roots, list) and roots:
        return Path(str(roots[0]))
    return Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or os.getcwd())


def workspace_for(data: dict) -> Path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from workspace_utils import find_workspace

    base = project_dir(data)
    return find_workspace(base) or base.resolve()


def allow() -> int:
    return 0


def block(data: dict, reason: str) -> int:
    """Deny the action (tool hooks) or ask the agent to continue (stop hooks)."""
    if harness(data) == "cursor":
        if event(data) == "stop":
            print(json.dumps({"followup_message": reason}))
            return 0
        print(json.dumps({"permission": "deny", "user_message": reason, "agent_message": reason}))
    print(reason, file=sys.stderr)
    return 2
