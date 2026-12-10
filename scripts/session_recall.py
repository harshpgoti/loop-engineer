#!/usr/bin/env python3
"""Recall relevant past sessions from the session history (`session_history.py`).

`loop recall` prints; it writes no file. `plan/SESSION_RECALL.md` is retired - session
start deletes it - and a recall that logged its own query used to become the top hit of
every later recall, so nothing here is recorded either.
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

from workspace_utils import resolve_workspace


def extract_keywords(workspace: Path) -> list[str]:
    from memory_paths import main_plan_file

    keywords: list[str] = []
    for path in (main_plan_file(workspace), workspace / "CURRENT_STATE.md", workspace / "HANDOFF.md"):
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        for line in text.splitlines():
            if "**Name" in line or "**Active" in line or "**Phase" in line:
                value = line.split(":", 1)[-1].strip().strip("* ")
                if value and value.upper() != "TBD":
                    keywords.extend(value.split())
    cleaned = []
    for word in keywords:
        token = re.sub(r"[^a-zA-Z0-9_-]", "", word)
        if len(token) >= 3:
            cleaned.append(token)
    return list(dict.fromkeys(cleaned))[:8]


def build_query(keywords: list[str]) -> str:
    """Plain words for a BM25 search; no query syntax, so nothing a plan says can break it."""
    safe = [token for token in (re.sub(r"[^a-zA-Z0-9_-]", "", kw) for kw in keywords) if len(token) >= 3]
    return " ".join(safe) if safe else "plan develop deployment gate"


def render_recall(hits: list[dict]) -> str:
    lines = ["Past sessions (reuse their decisions; do not re-ask unless the user wants to change them):", ""]
    if not hits:
        lines.append("No relevant past sessions found yet.")
        return "\n".join(lines) + "\n"
    for row in hits:
        lines.append(f"[{str(row.get('created_at', '?'))[:19]}] {row.get('command') or 'session'} - "
                     f"{row.get('title', 'session')} - `loop session --id {row.get('id', '?')}`")
        excerpt = (row.get("body") or "").strip().replace("\n", " ")
        if len(excerpt) > 400:
            excerpt = excerpt[:400].rstrip() + "..."
        if excerpt:
            lines.append(f"  {excerpt}")
    return "\n".join(lines) + "\n"


def main() -> int:
    from session_history import recent, search

    parser = argparse.ArgumentParser(description="Print the past sessions relevant to this workspace.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--query", default=None, help="Words to search for (default: the plan's name, active feature and phase).")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--since", default=None, help="Only sessions on or after this date (YYYY-MM-DD).")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)
    query = args.query or build_query(extract_keywords(workspace))
    hits = search(workspace, query, limit=args.limit, since=args.since)
    if not hits:
        hits = recent(workspace, limit=args.limit, since=args.since)
    print(render_recall(hits), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
