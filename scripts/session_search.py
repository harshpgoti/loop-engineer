#!/usr/bin/env python3
"""Search past Loop Engineering OS sessions: closeout events plus any exported `state.db` rows."""

from __future__ import annotations

import argparse

from workspace_utils import resolve_workspace


def _line(row: dict) -> str:
    return f"[{str(row.get('created_at', '?'))[:19]}] {row.get('command') or 'session'} - {row.get('title', 'session')} (id {row.get('id', '?')})"


def main() -> int:
    from session_history import get, recent, search

    parser = argparse.ArgumentParser(description="Search past sessions (closeout events and exported state.db rows).")
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    parser.add_argument("--query", "-q", default=None, help="Words to search for; query syntax is ignored.")
    parser.add_argument("--recent", type=int, default=10, help="How many sessions to list.")
    parser.add_argument("--since", default=None, help="Only sessions on or after this date (YYYY-MM-DD).")
    parser.add_argument("--id", default=None, help="Print one session in full: its id, start time, or old state.db row number.")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)

    if args.id is not None:
        row = get(workspace, args.id)
        if row is None:
            print(f"No session {args.id}")
            return 1
        print(f"{_line(row)}\n\n{row.get('body', '')}")
        return 0

    if args.query:
        results = search(workspace, args.query, limit=args.recent, since=args.since)
        if not results:
            print(f"No sessions match {args.query!r}")
            return 0
        for row in results:
            print(_line(row))
            excerpt = str(row.get("body") or "")[:240].replace("\n", " ")
            print(f"  {excerpt}")
        return 0

    results = recent(workspace, limit=args.recent, since=args.since)
    if not results:
        print("No sessions recorded yet.")
        return 0
    for row in results:
        print(_line(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
