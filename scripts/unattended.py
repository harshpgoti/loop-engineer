#!/usr/bin/env python3
"""Unattended mode: one answer to "is anybody watching this run?".

Only the scheduled-run runner (`loop run <job>`, scripts/scheduled_run.py) turns it on.
Before it starts a coding agent it sets both signals:

- the environment: LOOP_UNATTENDED=1, plus LOOP_RUN_ID, LOOP_RUN_JOB and LOOP_RUN_SLOT;
- `.loop/session.json` in the run's worktree: {"mode": "unattended", "run": {"id", "job", "slot"}}.

The environment is the strong signal. An agent inside the run cannot change its parent's
environment, so a hook that reads it stays on even if session.json is edited. Either
signal is enough to count as unattended. Nothing a chat message says turns it on or off.

What changes when nobody is watching: no irreversible step runs (deploy, merge, a push,
publish, spend, a message to a person, approving a parked item). The step is parked for
a person instead (`pending_writes.stage_action`). See skills/loop-engine/unattended.md.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

ENV_FLAG = "LOOP_UNATTENDED"
ENV_RUN = {"id": "LOOP_RUN_ID", "job": "LOOP_RUN_JOB", "slot": "LOOP_RUN_SLOT"}
SESSION_META = ".loop/session.json"
MODE = "unattended"


def _truthy(value: object) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _meta(workspace: Path | str) -> dict:
    try:
        data = json.loads((Path(workspace) / SESSION_META).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def is_unattended(workspace: Path | str | None = None) -> bool:
    """True when the runner started this process tree, or the workspace session says so."""
    if _truthy(os.environ.get(ENV_FLAG)):
        return True
    if workspace is None:
        return False
    return str(_meta(workspace).get("mode") or "") == MODE


def run_context(workspace: Path | str | None = None) -> dict[str, str]:
    """{id, job, slot} of the unattended run, or {} when someone is watching. The environment wins."""
    if not is_unattended(workspace):
        return {}
    env = {key: os.environ.get(name, "").strip() for key, name in ENV_RUN.items()}
    if any(env.values()):
        return {key: value for key, value in env.items() if value}
    run = _meta(workspace).get("run") if workspace is not None else None
    if isinstance(run, dict):
        return {key: str(run[key]) for key in ENV_RUN if run.get(key)}
    return {}


def run_id(workspace: Path | str | None = None) -> str:
    return run_context(workspace).get("id", "")


def refusal(workspace: Path | str | None, action: str) -> str | None:
    """Why `action` is refused in an unattended run, or None when someone is watching."""
    if not is_unattended(workspace):
        return None
    rid = run_id(workspace)
    where = f" (run {rid})" if rid else ""
    return (f"{action} is refused in an unattended run{where}: a person takes this step - "
            "`loop pending list` shows what waits for one")
