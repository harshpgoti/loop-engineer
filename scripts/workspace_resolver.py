"""Resolve product workspace: the folder the agent runs in.

One workspace per product - product state (plan/, memories/, TASKS.yml, ...)
lives directly in that folder. There is no global/local detection: an explicit
path wins, otherwise the current working directory is the workspace.

The `.loop-engineer/` helpers below stay for the setup/migrate flows that still
read legacy layouts; session lifecycle no longer resolves through them.
"""

from __future__ import annotations

import os
from pathlib import Path

from loop_home import app_path, global_data_home, loop_home

LOCAL_DATA_DIRNAME = ".loop-engineer"

LOCAL_MARKER_FILES = (
    ".loop-workspace-version",
    "memories/MEMORY.md",
    "memories/USER.md",
)
TOOL_MARKER_FILES = (
    "commands/plan-loop.md",
    "scripts/setup_loop_engine.py",
    "scripts/loop_cli.py",
)


def is_tool_runtime(path: Path) -> bool:
    resolved = path.resolve()
    if resolved == app_path().resolve():
        return True
    return all((resolved / rel).exists() for rel in TOOL_MARKER_FILES[:2])


def is_global_data_home(path: Path) -> bool:
    return path.resolve() == global_data_home().resolve()


def local_data_dir(product_folder: Path) -> Path:
    """The nested data root for a local product folder."""
    return product_folder / LOCAL_DATA_DIRNAME


def _has_markers_at(root: Path) -> bool:
    for rel in LOCAL_MARKER_FILES:
        if (root / rel).exists():
            return True
    if (root / "memories").is_dir() and (
        (root / "plan" / "main_plan.md").exists() or (root / "main_plan.md").exists()
    ):
        return True
    return False


def has_local_loop_data(path: Path) -> bool:
    """True if `path` is a product folder with a `.loop-engineer/` data dir."""
    if not path.is_dir():
        return False
    if is_tool_runtime(path):
        return False
    if is_global_data_home(path):
        return has_global_loop_data(path)
    return _has_markers_at(local_data_dir(path))


def has_global_loop_data(path: Path | None = None) -> bool:
    root = (path or global_data_home()).resolve()
    return _has_markers_at(root)


def find_local_workspace(start: Path | None = None) -> Path | None:
    """Walk from start (default cwd) upward for a product folder with a
    `.loop-engineer/` data dir. Returns the nested data dir itself, since
    that's what every caller treats as "the workspace."""
    current = (start or Path.cwd()).resolve()
    checked: set[str] = set()
    for path in [current, *current.parents]:
        key = str(path)
        if key in checked:
            continue
        checked.add(key)
        if is_tool_runtime(path):
            continue
        if is_global_data_home(path):
            continue
        if _has_markers_at(local_data_dir(path)):
            return local_data_dir(path)
    return None


def resolve_effective_workspace(
    explicit: str | None = None,
    *,
    cwd: Path | None = None,
) -> tuple[Path, str]:
    """Return (workspace_path, mode).

    Mode is always 'local': the workspace is the explicit path or the folder
    the agent runs in. Kept as a pair for caller compatibility.
    """
    if explicit:
        return Path(explicit).expanduser().resolve(), "local"
    return (cwd or Path.cwd()).resolve(), "local"


def describe_resolution(workspace: Path, mode: str) -> str:
    return f"Using product workspace `{workspace}` (the folder you run in)."
