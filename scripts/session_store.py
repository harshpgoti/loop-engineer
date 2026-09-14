#!/usr/bin/env python3
"""SQLite session store with FTS5 search for past session recall."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks


SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    workspace TEXT NOT NULL,
    command TEXT,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    tags TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS sessions_fts USING fts5(
    title,
    body,
    command,
    tags,
    content='sessions',
    content_rowid='id'
);

CREATE TRIGGER IF NOT EXISTS sessions_ai AFTER INSERT ON sessions BEGIN
    INSERT INTO sessions_fts(rowid, title, body, command, tags)
    VALUES (new.id, new.title, new.body, new.command, new.tags);
END;

CREATE TRIGGER IF NOT EXISTS sessions_ad AFTER DELETE ON sessions BEGIN
    INSERT INTO sessions_fts(sessions_fts, rowid, title, body, command, tags)
    VALUES('delete', old.id, old.title, old.body, old.command, old.tags);
END;

CREATE TRIGGER IF NOT EXISTS sessions_au AFTER UPDATE ON sessions BEGIN
    INSERT INTO sessions_fts(sessions_fts, rowid, title, body, command, tags)
    VALUES('delete', old.id, old.title, old.body, old.command, old.tags);
    INSERT INTO sessions_fts(rowid, title, body, command, tags)
    VALUES (new.id, new.title, new.body, new.command, new.tags);
END;
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    ensure_scope_column(conn)
    return conn


def ensure_scope_column(conn: sqlite3.Connection) -> None:
    """Add `sessions.scope` in place for databases created before scopes existed.

    Recall is scope-filtered in a unified workspace, and an absorbed sub-product's
    sessions have to keep saying which sub-product they were about. Adding the column
    rather than rebuilding the table keeps every existing row, and its id, intact -
    the FTS index is content-linked by rowid.
    """
    columns = {row[1] for row in conn.execute("PRAGMA table_info(sessions)")}
    if "scope" not in columns:
        conn.execute("ALTER TABLE sessions ADD COLUMN scope TEXT")
        conn.commit()


def init_db(db_path: Path) -> None:
    conn = connect(db_path)
    conn.close()


def log_session(
    db_path: Path,
    *,
    workspace: str,
    title: str,
    body: str,
    command: str | None = None,
    tags: str | None = None,
    scope: str | None = None,
) -> int:
    conn = connect(db_path)
    try:
        now = datetime.now(timezone.utc).isoformat()
        cur = conn.execute(
            """
            INSERT INTO sessions (created_at, workspace, command, title, body, tags, scope)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (now, workspace, command, title, body, tags, scope),
        )
        conn.commit()
        return int(cur.lastrowid)
    finally:
        conn.close()


def search_sessions(db_path: Path, query: str, limit: int = 20, since: str | None = None) -> list[dict]:
    """FTS search, optionally bounded to sessions on or after `since` (ISO date).

    Temporal questions are where agent memory is weakest - temporal accuracy lags humans
    by 50 points on the long-term memory benchmarks (LongMemEval) - so recall can be
    scoped to a window instead of ranking August beside yesterday.
    """
    if not db_path.exists():
        return []
    conn = connect(db_path)
    try:
        window = " AND s.created_at >= ?" if since else ""
        params = (query, since, limit) if since else (query, limit)
        rows = conn.execute(
            f"""
            SELECT s.id, s.created_at, s.workspace, s.command, s.title, s.body, s.tags
            FROM sessions_fts f
            JOIN sessions s ON s.id = f.rowid
            WHERE sessions_fts MATCH ?{window}
            ORDER BY rank
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def recent_sessions(db_path: Path, limit: int = 10, since: str | None = None) -> list[dict]:
    if not db_path.exists():
        return []
    conn = connect(db_path)
    try:
        window = "WHERE created_at >= ?" if since else ""
        params = (since, limit) if since else (limit,)
        rows = conn.execute(
            f"""
            SELECT id, created_at, workspace, command, title, body, tags
            FROM sessions
            {window}
            ORDER BY id DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


SESSION_RETENTION_ROWS = 500


def prune_sessions(db_path: Path, keep: int = SESSION_RETENTION_ROWS) -> int:
    """Delete sessions older than the newest `keep` rows. The FTS delete
    trigger keeps the index in sync. Recall ranks by relevance/recency, so
    dropped rows are the ones recall would never surface."""
    if not db_path.exists():
        return 0
    conn = connect(db_path)
    try:
        cur = conn.execute(
            """
            DELETE FROM sessions
            WHERE id NOT IN (SELECT id FROM sessions ORDER BY id DESC LIMIT ?)
            """,
            (keep,),
        )
        conn.commit()
        return cur.rowcount or 0
    finally:
        conn.close()

def recent_sessions_chunk(workspace: Path, limit: int = 4000, *, sessions: int = 3) -> str:
    """Last sessions as one text blob, for routers that score against recent context.

    Both skill routers carried a byte-identical private copy of this. It belongs next
    to `recent_sessions`, which is what it calls. `memory_paths` is imported inside the
    function to keep this module free of the import it would otherwise need.
    """
    try:
        from memory_paths import state_db

        db = state_db(workspace)
        if not db.exists():
            return ""
        init_db(db)
        rows = recent_sessions(db, limit=sessions)
    except Exception as _degraded_exc:  # noqa: BLE001 - a router must not fail on an unreadable db
        _degraded_note("session_store.recent_sessions_chunk", _degraded_exc)
        return ""
    parts = []
    for row in rows:
        body = (row.get("body") or "").strip().replace("\n", " ")[:500]
        parts.append(f"{row.get('command', '?')} {row.get('title', 'session')}: {body}")
    return "\n".join(parts)[:limit]
