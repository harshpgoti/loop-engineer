#!/usr/bin/env python3
"""Past sessions, read from the files Loop already writes. No database.

Two sources, read together:

- `session.ended` events in `.loop/events.jsonl`: one per closeout, carrying the
  summary, the review line and the actions (`session_lifecycle.session_end`).
- `.loop/sessions-legacy.jsonl`: rows copied verbatim out of a retired `state.db` by
  `state_db_export.py`, plus the history a scope absorb folded in.

Search is BM25 over plain words, standard library only. Query syntax is not
interpreted: quotes, `*`, and OR / AND / NOT / NEAR are dropped, so any text a user or
an agent types is a safe query. A torn line is skipped with a degraded note, never an
exception. Legacy rows that only logged a search or a session start are kept in the
file but skipped by search and recent: they repeat what the files hold, and a recall
that finds its own earlier queries finds nothing useful.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any

LEGACY_FILE = Path(".loop") / "sessions-legacy.jsonl"
QUERY_OPERATORS = {"or", "and", "not", "near"}
_WORD = re.compile(r"[a-z0-9]+")
K1, B = 1.2, 0.75


def legacy_path(workspace: Path) -> Path:
    return Path(workspace) / LEGACY_FILE


def _terms(text: str) -> list[str]:
    return _WORD.findall(str(text or "").lower())


def query_terms(query: str) -> list[str]:
    """The words a query searches for: FTS5 operators and punctuation are dropped."""
    return [term for term in _terms(query) if term not in QUERY_OPERATORS]


def read_jsonl(path: Path, where: str) -> list[dict[str, Any]]:
    """Every line of a JSONL file that parses; a torn line is a degraded note, not an error."""
    if not path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    torn = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            torn += 1
            continue
        if isinstance(item, dict):
            rows.append(item)
        else:
            torn += 1
    if torn:
        from degraded import note

        note(where, ValueError(f"{torn} unreadable line(s) skipped in {path.name}"))
    return rows


def ended_body(payload: dict[str, Any]) -> str:
    """The closeout text an ended event carries: summary, then the review and actions lines."""
    body = str(payload.get("summary") or "")
    review = str(payload.get("review") or "")
    actions = [str(item) for item in payload.get("actions") or []]
    if review:
        body += f"\n\nReview: {review}"
    if actions:
        body += f"\nActions: {'; '.join(actions)}"
    return body


def _from_event(event: dict[str, Any]) -> dict[str, Any]:
    payload = event.get("payload") or {}
    key = str(event.get("idempotency_key") or "")
    return {
        "id": str(event.get("id") or ""),
        "created_at": str(event.get("recorded_at") or ""),
        "started_at": key.split(":end", 1)[0] if ":end" in key else "",
        "command": str(payload.get("command") or ""),
        "title": "Session ended",
        "body": ended_body(payload),
        "tags": "lifecycle end",
        "scope": str(payload.get("scope") or ""),
        "source": "event",
    }


def _from_legacy(row: dict[str, Any]) -> dict[str, Any]:
    entry = {key: value for key, value in row.items()}
    entry["id"] = str(row.get("id") or f"legacy-{row.get('legacy_id', '?')}")
    for key in ("created_at", "command", "title", "body", "tags", "scope"):
        entry[key] = "" if row.get(key) is None else str(row.get(key))
    entry["source"] = "legacy"
    return entry


def entries(workspace: Path) -> list[dict[str, Any]]:
    """Every recorded session, newest first: closeout events and legacy rows."""
    workspace = Path(workspace)
    found: list[dict[str, Any]] = []
    try:
        from event_store import read

        found.extend(_from_event(event) for event in read(workspace, "session.ended"))
    except Exception as exc:  # noqa: BLE001 - one unreadable source must not hide the other
        from degraded import note

        note("session_history.entries", exc)
    found.extend(_from_legacy(row) for row in read_jsonl(legacy_path(workspace), "session_history.legacy"))
    found.sort(key=lambda item: item["created_at"], reverse=True)
    return found


def _is_log_row(entry: dict[str, Any]) -> bool:
    """A legacy row that only logged a recall query or a session start."""
    if entry.get("source") != "legacy":
        return False
    tags = entry.get("tags", "").split()
    return "recall" in tags or entry.get("title") == "Session started"


def _searchable(workspace: Path, since: str | None) -> list[dict[str, Any]]:
    rows = [entry for entry in entries(workspace) if not _is_log_row(entry)]
    if since:
        rows = [entry for entry in rows if entry["created_at"][:10] >= since]
    return rows


def search(workspace: Path, query: str, *, limit: int = 20, since: str | None = None) -> list[dict[str, Any]]:
    """Sessions ranked by BM25 against the query's words; ties go to the newest."""
    terms = query_terms(query)
    rows = _searchable(workspace, since)
    if not terms or not rows:
        return []
    docs = [Counter(_terms(" ".join((r["title"], r["body"], r["command"], r["tags"])))) for r in rows]
    lengths = [sum(doc.values()) for doc in docs]
    average = (sum(lengths) / len(lengths)) or 1.0
    count = len(docs)
    wanted = set(terms)
    frequency = {term: sum(1 for doc in docs if term in doc) for term in wanted}
    scored = []
    for index, (row, doc) in enumerate(zip(rows, docs)):
        score = 0.0
        for term in wanted:
            hits = doc.get(term, 0)
            if not hits:
                continue
            idf = math.log(1 + (count - frequency[term] + 0.5) / (frequency[term] + 0.5))
            score += idf * hits * (K1 + 1) / (hits + K1 * (1 - B + B * lengths[index] / average))
        if score > 0:
            scored.append((score, index, row))
    scored.sort(key=lambda item: (-item[0], item[1]))  # rows are newest first: index breaks ties
    return [dict(row, score=round(score, 4)) for score, _index, row in scored[:limit]]


def recent(workspace: Path, *, limit: int = 10, since: str | None = None) -> list[dict[str, Any]]:
    return _searchable(workspace, since)[:limit]


def get(workspace: Path, ident: str) -> dict[str, Any] | None:
    """One session by its event id, its start time, or an old `state.db` row number."""
    wanted = str(ident or "").strip().lstrip("#")
    if not wanted:
        return None
    for entry in entries(workspace):
        names = {entry["id"]}
        if entry.get("started_at"):
            names.add(entry["started_at"])
        if entry.get("source") == "legacy" and entry.get("legacy_id") is not None:
            names.add(str(entry["legacy_id"]))
        if wanted in names:
            return entry
    return None


def count(workspace: Path) -> int:
    return len(entries(workspace))
