#!/usr/bin/env python3
"""Stop hook: a build turn does not end on unverified source changes.

Without a check it can run, an agent stops when the work looks done. This asks once
per source state: if a build command is active, source files changed, and no green
`loop test` run matches the current source, the turn continues with an instruction to
run the tests or record why they cannot run.

It asks at most once per source fingerprint, so an agent with a real reason to stop is
never trapped (Claude Code also overrides a Stop hook after 8 consecutive blocks).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hook_io  # noqa: E402

BUILD = ("/develop-product", "/startup-build-loop", "/loop-engine", "/all-in-one")


def decide(data: dict) -> tuple[bool, str]:
    workspace = hook_io.workspace_for(data)
    meta_path = workspace / ".loop" / "session.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return True, "no session"
    from workspace_utils import normalize_command

    command = normalize_command(meta.get("command")) or ""
    if meta.get("ended_at") or not any(command.startswith(name) for name in BUILD):
        return True, "not a build session"

    import verification

    if not verification.changed_files(workspace):
        return True, "no source changes"
    state = verification.status(workspace)
    if state["verified"]:
        return True, "verified"

    marker = workspace / ".loop" / "stop_gate.json"
    try:
        asked = json.loads(marker.read_text(encoding="utf-8")).get("fingerprint")
    except (OSError, json.JSONDecodeError):
        asked = None
    if asked == state["fingerprint"]:
        return True, "already asked for this source state"
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(json.dumps({"fingerprint": state["fingerprint"]}) + "\n", encoding="utf-8")
    return False, (
        f"Loop: source changed and it is not verified ({state['reason']}). "
        "Run `loop test` and report the real result. If tests cannot run, say why and record it "
        "with `loop verify done <task> --waiver \"<why>\"`. Do not end on unverified changes."
    )


def main() -> int:
    data = hook_io.payload()
    try:
        ok, reason = decide(data)
    except Exception:  # noqa: BLE001
        return hook_io.allow()
    return hook_io.allow() if ok else hook_io.block(data, reason)


if __name__ == "__main__":
    raise SystemExit(main())
