#!/usr/bin/env python3
"""Pre-tool hook: during a build task, do not rewrite an existing test to get green.

Agents with write access edit test files and hardcode outputs (EvilGenie,
arXiv:2511.21654); under pressure to pass, the first exploit arrives within four
rounds (arXiv:2604.20200). New tests are the point of TDD and are always allowed.
What is blocked is editing a test that already exists in git, during an active build
task, when the task does not name that file.

Allowed when: no active build task; the file is new or untracked; the task lists the
file under `files:`; the task's phase is test/qa; or `LOOP_ALLOW_TEST_EDIT=1`.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hook_io  # noqa: E402

EDIT_TOOLS = {"edit", "write", "multiedit", "notebookedit", "str_replace_based_edit_tool", "apply_patch"}
ACTIVE = ("in_progress", "doing", "active")


def _tracked(path: Path) -> bool:
    result = subprocess.run(["git", "-C", str(path.parent), "ls-files", "--error-unmatch", path.name],
                            capture_output=True, text=True, check=False)
    return result.returncode == 0


def decide(data: dict) -> tuple[bool, str]:
    if os.environ.get("LOOP_ALLOW_TEST_EDIT") == "1":
        return True, "override"
    if hook_io.tool_name(data).lower() not in EDIT_TOOLS:
        return True, "not an edit"
    raw = hook_io.file_path(data)
    if not raw:
        return True, "no file"
    path = Path(raw)
    if not path.is_absolute():
        path = hook_io.project_dir(data) / path
    from verification import is_test_path

    if not is_test_path(path.as_posix()) or not path.is_file() or not _tracked(path):
        return True, "not an existing tracked test"

    workspace = hook_io.workspace_for(data)
    try:
        from task_context import parse_tasks

        tasks = parse_tasks(workspace)
    except Exception:  # noqa: BLE001
        tasks = []
    task = next((t for t in tasks if str(t.get("status", "")).lower() in ACTIVE), None)
    if task is None:
        return True, "no active build task"
    phase = str(task.get("phase", "")).lower()
    if "test" in phase or "qa" in phase:
        return True, "test task"
    listed = task.get("files") or []
    listed = [listed] if isinstance(listed, str) else listed
    posix = path.as_posix()
    if any(str(item).strip().lstrip("./") and posix.endswith(str(item).strip().lstrip("./")) for item in listed):
        return True, "named by the task"
    return False, (
        f"Loop: {path.name} is an existing test and task {task['id']} does not name it. "
        "Do not change a test to make the build pass - a red test is a finding. "
        f"If the request changes what this test checks, or the test is wrong, add it to {task['id']} `files:` with the reason, "
        "or record a doubt (`loop doubts add`)."
    )


def main() -> int:
    data = hook_io.payload()
    try:
        ok, reason = decide(data)
    except Exception:  # noqa: BLE001 - a broken hook must not block work
        return hook_io.allow()
    return hook_io.allow() if ok else hook_io.block(data, reason)


if __name__ == "__main__":
    raise SystemExit(main())
