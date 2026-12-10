#!/usr/bin/env python3
"""Retire a workspace's `state.db`: copy every session row out verbatim, then move the file aside.

The session history now lives in files Loop already writes (`session_history.py`). An
older workspace still holds rows only its database has - closeout summaries among them -
so nothing is dropped: every row of the `sessions` table is appended to
`.loop/sessions-legacy.jsonl`, the copy is re-read and counted, and only then does the
database move to `.loop/backups/state-db/`. Nothing here deletes it. Rollback: copy the
backup back to `state.db`.

The only runtime module that imports sqlite3. It opens the database read-only and reads
the `sessions` table alone, never the FTS index, so a Python built without FTS5 still
exports. A row already in the export is skipped, so a database an older Loop recreated
exports only its new rows. A file that is not SQLite, or cannot be read, stays in place
and `loop doctor` warns about it. A file Windows holds open is exported, then moved on a
later run.

Runs from three places, because no single one reaches every workspace: workspace
migration v9 (`loop update`, `loop setup`), a one-time pass at session start, and scope
absorb (for the child before its history is folded in).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from session_history import LEGACY_FILE, legacy_path, read_jsonl

DB_NAME = "state.db"
SIDE_FILES = ("-wal", "-shm", "-journal")
BACKUP_DIR = Path(".loop") / "backups" / "state-db"
HELD_MARKER = "MOVE_PENDING.json"
SQLITE_HEADER = b"SQLite format 3\x00"


def _is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return handle.read(len(SQLITE_HEADER)) == SQLITE_HEADER
    except OSError:
        return False


def read_rows(db: Path) -> list[dict[str, Any]]:
    """Every row of the sessions table, opened read-only; the FTS tables are never touched."""
    conn = sqlite3.connect(db.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        conn.row_factory = sqlite3.Row
        table = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'sessions'").fetchone()
        if table is None:
            return []
        return [dict(row) for row in conn.execute("SELECT * FROM sessions ORDER BY id")]
    finally:
        conn.close()


def count_rows(db: Path) -> int:
    """Rows a database still holds, for a plan that must not move anything; 0 when unreadable."""
    if not db.is_file() or not _is_sqlite(db):
        return 0
    try:
        return len(read_rows(db))
    except sqlite3.Error:
        return 0


def row_key(row: dict[str, Any]) -> str:
    """Identity of a session row across exports: when, what and the text, not its row number."""
    material = json.dumps([str(row.get("created_at") or ""), str(row.get("title") or ""), str(row.get("body") or "")])
    return hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def append_rows(path: Path, rows: list[dict[str, Any]], where: str) -> bool:
    """Append through a temp file, keeping every existing line byte for byte; re-read and count."""
    before = read_jsonl(path, where)
    path.parent.mkdir(parents=True, exist_ok=True)
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if text and not text.endswith("\n"):
        text += "\n"
    text += "".join(json.dumps(row, sort_keys=True, ensure_ascii=False) + "\n" for row in rows)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(temp, path)
    return len(read_jsonl(path, where)) == len(before) + len(rows)


def _unignored(workspace: Path) -> bool:
    """True when the workspace is a git repo that would commit the export."""
    try:
        proc = subprocess.run(["git", "-C", str(workspace), "check-ignore", "-q", LEGACY_FILE.as_posix()],
                              capture_output=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 1  # 0 ignored, 1 not ignored, 128 not a repo


def _move_aside(workspace: Path, db: Path, tag: str) -> tuple[str, str]:
    """(moved-to path relative to the workspace, error). The database moves first, then its side files."""
    backups = workspace / BACKUP_DIR
    backups.mkdir(parents=True, exist_ok=True)
    marker = backups / HELD_MARKER
    # Never onto an existing backup: two exports in one second would otherwise share a
    # name, and a move onto it replaces the earlier backup.
    n = 1
    while any((backups / f"{name}.{tag}").exists() for name in (DB_NAME, *(DB_NAME + s for s in SIDE_FILES))):
        n += 1
        tag = f"{tag.split('-')[0]}-{n}"
    target = backups / f"{DB_NAME}.{tag}"
    try:
        shutil.move(str(db), str(target))
    except OSError as exc:
        marker.write_text(json.dumps({"since": tag, "error": str(exc)[:200]}) + "\n", encoding="utf-8")
        return "", str(exc)
    for suffix in SIDE_FILES:
        side = db.with_name(db.name + suffix)
        if side.exists():
            try:
                shutil.move(str(side), str(backups / f"{side.name}.{tag}"))
            except OSError:
                pass  # the rows are already exported and the database moved; a stray side file is inert
    if marker.exists():
        marker.unlink()
    return target.relative_to(workspace).as_posix(), ""


def export(workspace: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Export the workspace's `state.db` rows and move the file aside.

    status: none (no database), exported, dry-run, held (exported; the move waits for a
    later run), unreadable or verify-failed (left in place, nothing moved).
    """
    workspace = Path(workspace)
    db = workspace / DB_NAME
    result: dict[str, Any] = {"status": "none", "rows": 0, "exported": 0, "moved_to": "", "message": ""}
    if not db.exists():
        return result
    if not db.is_file() or not _is_sqlite(db):
        result.update(status="unreadable", message=f"{DB_NAME} is not a SQLite file; left in place")
        return result
    try:
        rows = read_rows(db)
    except sqlite3.Error as exc:
        result.update(status="unreadable", message=f"{DB_NAME} could not be read ({exc}); left in place")
        return result
    legacy = legacy_path(workspace)
    existing = read_jsonl(legacy, "state_db_export.export")
    seen = {row_key(row) for row in existing}
    used = {str(row.get("id")) for row in existing}
    stamp = datetime.now(timezone.utc)
    added: list[dict[str, Any]] = []
    for row in rows:
        key = row_key(row)
        if key in seen:
            continue
        legacy_id = row.get("id")
        ident = f"legacy-{legacy_id}" if f"legacy-{legacy_id}" not in used else f"legacy-{legacy_id}-{key[:8]}"
        record = {name: value for name, value in row.items() if name != "id"}
        record.update(id=ident, legacy_id=legacy_id, imported_from=DB_NAME,
                      exported_at=stamp.isoformat(timespec="seconds"))
        used.add(ident)
        seen.add(key)
        added.append(record)
    result.update(rows=len(rows), exported=len(added))
    if dry_run:
        result.update(status="dry-run", message=f"{DB_NAME}: would copy {len(added)} of {len(rows)} row(s) to "
                                                f"{LEGACY_FILE.as_posix()} and move it to {BACKUP_DIR.as_posix()}/")
        return result
    if added and not append_rows(legacy, added, "state_db_export.export"):
        result.update(status="verify-failed",
                      message=f"{DB_NAME} left in place: the copy in {LEGACY_FILE.as_posix()} did not re-read "
                              f"as {len(added)} new row(s)")
        return result
    moved, error = _move_aside(workspace, db, stamp.strftime("%Y%m%dT%H%M%SZ"))
    copied = f"{len(added)} session row(s) copied to {LEGACY_FILE.as_posix()}"
    if error:
        result.update(status="held", message=f"{DB_NAME} is in use ({error[:80]}): {copied}; it moves on the next run")
        return result
    result.update(status="exported", moved_to=moved, message=f"{DB_NAME} retired: {copied}; the database moved to {moved}")
    if _unignored(workspace):
        result["message"] += f" - `.loop/` is not git-ignored here; keep {LEGACY_FILE.as_posix()} out of commits"
    return result


def _scope_rows(child: Path, slug: str) -> list[dict[str, Any]]:
    """Every session a sub-product workspace holds, as legacy rows tagged with its scope.

    Read-only: the child is archived as the backup of what was absorbed, so its database
    is read in place, never moved.
    """
    from event_store import read as read_events
    from session_history import ended_body

    found: list[dict[str, Any]] = []
    for row in read_jsonl(legacy_path(child), "state_db_export.scope"):
        record = {name: value for name, value in row.items() if name not in ("id", "legacy_id")}
        found.append(record)
    db = Path(child) / DB_NAME
    if db.is_file() and _is_sqlite(db):
        try:
            for row in read_rows(db):
                found.append({name: value for name, value in row.items() if name != "id"} | {"imported_from": DB_NAME})
        except sqlite3.Error as exc:
            from degraded import note

            note("state_db_export.scope", exc)
    try:
        events = read_events(Path(child), "session.ended")
    except Exception as exc:  # noqa: BLE001 - the other two sources still fold in
        from degraded import note

        note("state_db_export.scope", exc)
        events = []
    for event in events:
        payload = event.get("payload") or {}
        found.append({"created_at": event.get("recorded_at", ""), "command": payload.get("command", ""),
                      "title": "Session ended", "body": ended_body(payload), "tags": "lifecycle end",
                      "imported_from": "events.jsonl"})
    for record in found:
        record["scope"] = slug
    return found


def scope_count(child: Path) -> int:
    """Sessions a sub-product holds, for the absorb plan; reads only."""
    return len(_scope_rows(child, ""))


def fold_scope(main_ws: Path, child: Path, slug: str) -> int:
    """Append a sub-product's sessions to the shared `.loop/sessions-legacy.jsonl`, tagged with its scope.

    A row already there (same time, title and text) is skipped, so a repeated absorb
    adds nothing. Returns how many rows were added.
    """
    legacy = legacy_path(main_ws)
    existing = read_jsonl(legacy, "state_db_export.fold_scope")
    seen = {row_key(row) for row in existing}
    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    added: list[dict[str, Any]] = []
    for record in _scope_rows(child, slug):
        key = row_key(record)
        if key in seen:
            continue
        seen.add(key)
        added.append(record | {"id": f"scope-{slug}-{key[:12]}", "exported_at": stamp})
    if added and not append_rows(legacy, added, "state_db_export.fold_scope"):
        raise OSError(f"{LEGACY_FILE.as_posix()} did not re-read as {len(added)} new row(s) after the scope fold")
    return len(added)


def main() -> int:
    from workspace_utils import resolve_workspace

    parser = argparse.ArgumentParser(description="Copy state.db session rows to .loop/sessions-legacy.jsonl, then move it aside.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--dry-run", action="store_true", help="Count what would be copied; change nothing.")
    args = parser.parse_args()
    result = export(resolve_workspace(args.workspace), dry_run=args.dry_run)
    print(result["message"] or f"no {DB_NAME} here: nothing to export")
    return 1 if result["status"] in ("unreadable", "verify-failed") else 0


if __name__ == "__main__":
    raise SystemExit(main())
