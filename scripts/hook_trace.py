#!/usr/bin/env python3
"""Hook: one trace span per tool call, and per turn end with token usage. Never blocks.

Post-tool events append an `execute_tool` span. Stop events append an `invoke_agent` span
carrying cumulative token usage when the harness writes a transcript that records it -
Claude Code does (`message.usage` on each assistant entry); others record the turn
without tokens rather than guess.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import hook_io  # noqa: E402


def transcript_usage(transcript: str) -> dict:
    """Cumulative tokens across a JSONL transcript, counting each message once."""
    totals = {"input": 0, "output": 0, "turns": 0}
    path = Path(transcript) if transcript else None
    if path is None or not path.is_file():
        return totals
    seen: set[str] = set()
    with path.open(encoding="utf-8", errors="ignore") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            message = entry.get("message")
            if not isinstance(message, dict) or not isinstance(message.get("usage"), dict):
                continue
            key = str(message.get("id") or entry.get("uuid") or len(seen))
            if key in seen:
                continue  # a message streamed in parts repeats its usage
            seen.add(key)
            usage = message["usage"]
            totals["input"] += sum(int(usage.get(k) or 0) for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            totals["output"] += int(usage.get("output_tokens") or 0)
            totals["turns"] += 1
    return totals


def main() -> int:
    data = hook_io.payload()
    try:
        import trace_log

        workspace = hook_io.workspace_for(data)
        if hook_io.event(data) == "stop":
            usage = transcript_usage(str(data.get("transcript_path") or ""))
            trace_log.span(workspace, "invoke_agent", {
                "gen_ai.operation.name": "invoke_agent",
                "gen_ai.usage.input_tokens": usage["input"] or None,
                "gen_ai.usage.output_tokens": usage["output"] or None,
                "loop.turns": usage["turns"] or None,
                "loop.harness": hook_io.harness(data),
            })
            return 0
        trace_log.span(workspace, "execute_tool", {
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": hook_io.tool_name(data),
            "loop.harness": hook_io.harness(data),
            "loop.file_path": hook_io.file_path(data),
            "loop.command": trace_log.redact(hook_io.command_text(data)),
        })
    except Exception:  # noqa: BLE001 - tracing never blocks
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
