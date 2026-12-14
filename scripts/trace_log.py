#!/usr/bin/env python3
"""A per-workspace trace: one span per tool call, phase, and verification.

"Is the chain getting better?" was answered by counting skills and roles. A count of
files says nothing about what a run did or cost. This records what happened, shaped
after the OpenTelemetry GenAI semantic conventions (`invoke_agent`, `execute_tool`
spans, `gen_ai.*` attributes) so a real collector can ingest it later - but written to
a plain JSONL file, because the loop runs in harnesses that have no collector.

`<workspace>/.loop/trace.jsonl`, bounded to the newest MAX_SPANS lines. Tool inputs
are not stored: only a file path or the first 160 characters of a command, with
secret-looking tokens redacted. Tracing never raises.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

TRACE = ".loop/trace.jsonl"
MAX_SPANS = 5000
SECRET = re.compile(r"(?i)(api[_-]?key|password|secret|bearer\s+\S+|token\s*[:=]\s*\S+)")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def redact(text: str, limit: int = 160) -> str:
    return SECRET.sub("[REDACTED]", str(text or ""))[:limit]


def session_id(workspace: Path) -> str:
    path = workspace / ".loop" / "session.json"
    if not path.is_file():
        return ""
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
        return str(meta.get("started_at") or "")
    except Exception as _degraded_exc:  # noqa: BLE001
        _degraded_note("trace_log.session_id", _degraded_exc)
        return ""


def span(workspace: Path, name: str, attributes: dict | None = None) -> None:
    try:
        path = workspace / TRACE
        path.parent.mkdir(parents=True, exist_ok=True)
        row = {
            "name": name,
            "span_id": uuid.uuid4().hex[:16],
            "trace_id": session_id(workspace),
            "time": _now(),
            "attributes": {k: v for k, v in (attributes or {}).items() if v not in (None, "")},
        }
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
        if path.stat().st_size > MAX_SPANS * 400:
            lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()[-MAX_SPANS:]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    except Exception as _degraded_exc:  # noqa: BLE001 - tracing never blocks work
        _degraded_note("trace_log.span", _degraded_exc)
        return


def read(workspace: Path, name: str | None = None) -> list[dict]:
    """Read legacy/tool spans and project lifecycle spans from their existing events."""
    from event_store import read as events

    rows = []
    if name in (None, "loop.session.start", "loop.session.end"):
        for event in events(workspace):
            payload = event.get("payload")
            trace = payload.get("trace") if isinstance(payload, dict) else None
            if (not isinstance(trace, dict) or not isinstance(trace.get("attributes"), dict)
                    or not isinstance(trace.get("id"), str) or not isinstance(event.get("id"), str)
                    or not isinstance(event.get("recorded_at"), str)):
                continue
            span_name = {"session.started": "loop.session.start", "session.ended": "loop.session.end"}.get(event.get("type"))
            if span_name and (name is None or name == span_name):
                rows.append({"name": span_name, "span_id": event["id"][:16], "time": event["recorded_at"],
                             "trace_id": trace["id"], "attributes": trace["attributes"]})
    path = workspace / TRACE
    if not path.is_file():
        return rows
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(row, dict) and (name is None or row.get("name") == name):
            rows.append(row)
    return sorted(rows, key=lambda row: row.get("time", ""))[-MAX_SPANS:]


def summary(workspace: Path, trace_id: str | None = None) -> dict:
    """What one session did and cost: spans, tools, files, tokens, duration, phases.

    Token counts on `invoke_agent` spans are cumulative per transcript, so the largest
    one in the trace is the session total. Default trace: the current session.
    """
    current = session_id(workspace) if trace_id is None else trace_id
    by_name: dict[str, int] = {}
    by_tool: dict[str, int] = {}
    files: set[str] = set()
    tokens = {"input": 0, "output": 0}
    duration = None
    phases: list[str] = []
    for row in read(workspace):
        if current and row.get("trace_id") != current:
            continue
        by_name[row["name"]] = by_name.get(row["name"], 0) + 1
        attrs = row.get("attributes", {})
        tool = attrs.get("gen_ai.tool.name")
        if tool:
            by_tool[tool] = by_tool.get(tool, 0) + 1
        if attrs.get("loop.file_path"):
            files.add(attrs["loop.file_path"])
        if row["name"] == "invoke_agent":
            tokens["input"] = max(tokens["input"], int(attrs.get("gen_ai.usage.input_tokens") or 0))
            tokens["output"] = max(tokens["output"], int(attrs.get("gen_ai.usage.output_tokens") or 0))
        if row["name"] == "loop.session.end" and attrs.get("loop.duration_s") is not None:
            duration = attrs["loop.duration_s"]
        for key in ("loop.plan_phase", "loop.build_phase"):
            if attrs.get(key):
                phases.append(f"{key.split('.')[-1]}={attrs[key]}")
    return {"trace_id": current, "spans": by_name, "tools": by_tool, "files_touched": sorted(files),
            "tokens": tokens, "duration_s": duration, "phases": phases}


def main(argv: list[str] | None = None) -> int:
    import argparse
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from workspace_utils import resolve_workspace

    parser = argparse.ArgumentParser(description="What the current (or a given) session did and cost.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--trace-id", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = summary(resolve_workspace(args.workspace), args.trace_id)
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"trace {result['trace_id'] or '(all)'}: {sum(result['spans'].values())} span(s), "
          f"{len(result['files_touched'])} file(s) touched, tokens in/out {result['tokens']['input']}/{result['tokens']['output']}, "
          f"duration {result['duration_s'] if result['duration_s'] is not None else '-'}s")
    if result["phases"]:
        print("phases: " + ", ".join(result["phases"]))
    for tool, count in sorted(result["tools"].items(), key=lambda kv: -kv[1]):
        print(f"- {tool}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
