"""Retiring `state.db`: every row copied out verbatim before the file moves, and never deleted.

Each database here is synthetic, built with the schema an older Loop wrote (a sessions
table, its FTS5 index and the triggers that fed it).
"""

from __future__ import annotations

import ast
import hashlib
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import session_history as sh  # noqa: E402
import state_db_export as ex  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent

LEGACY_SCHEMA = """
CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, workspace TEXT NOT NULL,
    command TEXT, title TEXT NOT NULL, body TEXT NOT NULL, tags TEXT, scope TEXT);
CREATE VIRTUAL TABLE sessions_fts USING fts5(title, body, command, tags, content='sessions', content_rowid='id');
CREATE TRIGGER sessions_ai AFTER INSERT ON sessions BEGIN
    INSERT INTO sessions_fts(rowid, title, body, command, tags) VALUES (new.id, new.title, new.body, new.command, new.tags);
END;
"""

ROWS = (
    ("2026-08-01T09:00:00+00:00", "/plan-loop", "Session ended", "chose Postgres; tenants isolated by schema", "lifecycle end"),
    ("2026-08-02T09:00:00+00:00", "session-start", "Session recall (lifecycle)", "query='billing'; hits=0", "recall lifecycle"),
    ("2026-08-03T09:00:00+00:00", "/develop-product", "Session ended", "unicode survives: café ≥ 3 — done", "lifecycle end"),
)


def make_db(path: Path, rows=ROWS) -> None:
    conn = sqlite3.connect(path)
    try:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'sessions'").fetchone():
            conn.executescript(LEGACY_SCHEMA)
        for created, command, title, body, tags in rows:
            conn.execute("INSERT INTO sessions (created_at, workspace, command, title, body, tags) VALUES (?, 'w', ?, ?, ?, ?)",
                         (created, command, title, body, tags))
        conn.commit()
    finally:
        conn.close()


def legacy_lines(ws: Path) -> list[dict]:
    return [json.loads(line) for line in sh.legacy_path(ws).read_text(encoding="utf-8").splitlines()]


def backups(ws: Path) -> list[str]:
    folder = ws / ex.BACKUP_DIR
    return sorted(p.name for p in folder.iterdir()) if folder.is_dir() else []


class Workspace(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        self.db = self.ws / "state.db"


class Export(Workspace):
    def test_every_row_is_copied_verbatim_then_the_file_moves(self) -> None:
        make_db(self.db)
        digest = hashlib.sha256(self.db.read_bytes()).hexdigest()
        result = ex.export(self.ws)
        self.assertEqual(("exported", 3, 3), (result["status"], result["rows"], result["exported"]))
        self.assertFalse(self.db.exists())
        rows = legacy_lines(self.ws)
        self.assertEqual([r[3] for r in ROWS], [row["body"] for row in rows])
        self.assertEqual([1, 2, 3], [row["legacy_id"] for row in rows])
        self.assertEqual(["legacy-1", "legacy-2", "legacy-3"], [row["id"] for row in rows])
        for row, (created, command, title, _body, tags) in zip(rows, ROWS):
            self.assertEqual((created, command, title, tags, "w", "state.db"),
                             (row["created_at"], row["command"], row["title"], row["tags"], row["workspace"], row["imported_from"]))
        moved = self.ws / result["moved_to"]
        self.assertEqual(digest, hashlib.sha256(moved.read_bytes()).hexdigest(), "read-only: the backup is the original")

    def test_the_moved_database_still_opens(self) -> None:
        """Rollback is copying the backup back; it has to be a working database."""
        make_db(self.db)
        moved = self.ws / ex.export(self.ws)["moved_to"]
        conn = sqlite3.connect(moved)
        self.assertEqual(3, conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0])
        conn.close()

    def test_a_second_run_does_nothing(self) -> None:
        make_db(self.db)
        ex.export(self.ws)
        before = sh.legacy_path(self.ws).read_bytes()
        self.assertEqual("none", ex.export(self.ws)["status"])
        self.assertEqual(before, sh.legacy_path(self.ws).read_bytes())

    def test_a_recreated_database_exports_only_new_rows(self) -> None:
        make_db(self.db)
        ex.export(self.ws)
        make_db(self.db, rows=ROWS[:1] + (("2026-12-01T09:00:00+00:00", "/loop-engine", "Session ended", "new work", "lifecycle end"),))
        result = ex.export(self.ws)
        self.assertEqual((2, 1), (result["rows"], result["exported"]))
        rows = legacy_lines(self.ws)
        self.assertEqual(4, len(rows))
        self.assertEqual(len(rows), len({row["id"] for row in rows}), "row number 1 and 2 are reused; ids are not")
        self.assertEqual(2, len(backups(self.ws)))

    def test_side_files_move_with_it(self) -> None:
        make_db(self.db)
        for suffix in ex.SIDE_FILES:
            Path(str(self.db) + suffix).write_bytes(b"")
        ex.export(self.ws)
        self.assertEqual([], [s for s in ex.SIDE_FILES if Path(str(self.db) + s).exists()])
        self.assertEqual(4, len(backups(self.ws)))

    def test_existing_history_lines_are_kept_byte_for_byte(self) -> None:
        sh.legacy_path(self.ws).parent.mkdir(parents=True)
        original = b'{"id": "scope-x-1", "title": "kept", "body": "as is", "created_at": "2026-01-01"}\n'
        sh.legacy_path(self.ws).write_bytes(original)
        make_db(self.db)
        ex.export(self.ws)
        self.assertTrue(sh.legacy_path(self.ws).read_bytes().startswith(original))

    def test_a_dry_run_changes_nothing(self) -> None:
        make_db(self.db)
        result = ex.export(self.ws, dry_run=True)
        self.assertEqual(("dry-run", 3), (result["status"], result["exported"]))
        self.assertTrue(self.db.exists())
        self.assertFalse(sh.legacy_path(self.ws).exists())

    def test_the_exported_rows_are_searchable(self) -> None:
        make_db(self.db)
        ex.export(self.ws)
        self.assertEqual(["legacy-1"], [row["id"] for row in sh.search(self.ws, "postgres tenants")])
        self.assertEqual("legacy-3", sh.get(self.ws, "3")["id"])


class Refusals(Workspace):
    def test_a_file_that_is_not_sqlite_stays(self) -> None:
        self.db.write_text("not a database", encoding="utf-8")
        result = ex.export(self.ws)
        self.assertEqual("unreadable", result["status"])
        self.assertIn("not a SQLite file", result["message"], "said before sqlite3 ever opens it")
        self.assertTrue(self.db.exists())
        self.assertFalse(sh.legacy_path(self.ws).exists())

    def test_a_corrupt_database_stays(self) -> None:
        self.db.write_bytes(ex.SQLITE_HEADER + b"\x00" * 40 + b"garbage" * 200)
        result = ex.export(self.ws)
        self.assertEqual("unreadable", result["status"])
        self.assertTrue(self.db.exists())
        self.assertEqual([], backups(self.ws))

    def test_a_copy_that_does_not_verify_moves_nothing(self) -> None:
        make_db(self.db)
        with mock.patch.object(ex, "append_rows", return_value=False):
            result = ex.export(self.ws)
        self.assertEqual("verify-failed", result["status"])
        self.assertTrue(self.db.exists())

    def test_a_held_file_is_exported_now_and_moved_later(self) -> None:
        """Windows refuses to move a file another process has open."""
        make_db(self.db)
        with mock.patch.object(ex.shutil, "move", side_effect=PermissionError("in use")):
            result = ex.export(self.ws)
        self.assertEqual(("held", 3), (result["status"], result["exported"]))
        self.assertTrue(self.db.exists())
        self.assertTrue((self.ws / ex.BACKUP_DIR / ex.HELD_MARKER).exists())
        again = ex.export(self.ws)
        self.assertEqual(("exported", 0), (again["status"], again["exported"]))
        self.assertFalse(self.db.exists())
        self.assertFalse((self.ws / ex.BACKUP_DIR / ex.HELD_MARKER).exists())
        self.assertEqual(3, len(legacy_lines(self.ws)))

    def test_a_database_without_a_sessions_table_moves_with_nothing_copied(self) -> None:
        conn = sqlite3.connect(self.db)
        conn.execute("CREATE TABLE other (x)")
        conn.commit()
        conn.close()
        result = ex.export(self.ws)
        self.assertEqual(("exported", 0), (result["status"], result["rows"]))
        self.assertFalse(self.db.exists())


class Triggers(Workspace):
    def test_migration_v9_retires_the_database(self) -> None:
        import migrate_workspace as mw

        make_db(self.db)
        self.assertEqual(9, mw.CURRENT_WORKSPACE_VERSION)
        self.assertEqual([8, 9], [mid for mid, _name, _apply in mw.migrations()])
        lines = mw.apply_workspace_v9(self.ws, mw.seed_file_if_missing)
        self.assertTrue(any("retired" in line for line in lines), lines)
        self.assertFalse(self.db.exists())
        self.assertEqual(["state.db: none to export"], mw.apply_workspace_v9(self.ws, mw.seed_file_if_missing))

    def test_v8_creates_no_database(self) -> None:
        import migrate_workspace as mw

        mw.apply_workspace_v8(self.ws, lambda *_args: None)
        self.assertFalse(self.db.exists())

    def test_session_start_retires_it_once(self) -> None:
        import session_lifecycle

        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# Plan\n\nA product.\n", encoding="utf-8")
        make_db(self.db)
        first = session_lifecycle.session_start(self.ws, command="/loop-engine", tool="test", text="")
        self.assertFalse(self.db.exists())
        self.assertTrue(any(line.startswith("state.db retired") for line in first["maintenance"]), first["maintenance"])
        self.assertEqual(3, len(legacy_lines(self.ws)))
        second = session_lifecycle.session_start(self.ws, command="/loop-engine", tool="test", text="")
        self.assertFalse(any(line.startswith("state.db") for line in second["maintenance"]))
        self.assertEqual(3, len(legacy_lines(self.ws)))

    def test_doctor_warns_about_a_database_left_in_place(self) -> None:
        import doctor

        self.db.write_text("not a database", encoding="utf-8")
        passes: list[str] = []
        warnings: list[str] = []
        doctor._check_session_history(self.ws, self.db, passes, warnings)
        self.assertTrue(any("not exported" in warning for warning in warnings), warnings)


class ScopeFold(Workspace):
    def test_a_child_folds_in_once_with_its_scope_and_is_not_changed(self) -> None:
        from event_store import append as append_event

        child = self.ws / "child"
        (child / ".loop").mkdir(parents=True)
        make_db(child / "state.db", rows=ROWS[:1])
        append_event(child, "session.ended", {"command": "/loop-engine", "summary": "child closeout"}, idempotency_key="k1")
        before = sorted((p.relative_to(child).as_posix(), p.read_bytes()) for p in child.rglob("*") if p.is_file())
        self.assertEqual(2, ex.scope_count(child))
        self.assertEqual(2, ex.fold_scope(self.ws, child, "auth"))
        self.assertEqual(0, ex.fold_scope(self.ws, child, "auth"))
        self.assertEqual({"auth"}, {row["scope"] for row in legacy_lines(self.ws)})
        after = sorted((p.relative_to(child).as_posix(), p.read_bytes()) for p in child.rglob("*") if p.is_file())
        self.assertEqual(before, after)


class OnlyTheExporterImportsSqlite(unittest.TestCase):
    def test_no_other_runtime_module_imports_sqlite3(self) -> None:
        root = SCRIPTS.parent
        found = []
        for path in [*SCRIPTS.glob("*.py"), *(root / "tools").glob("*.py")]:
            if path.name.startswith("test_") or path.name == "state_db_export.py":
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                names = []
                if isinstance(node, ast.Import):
                    names = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    names = [node.module or ""]
                if any(name.split(".")[0] == "sqlite3" for name in names):
                    found.append(path.name)
        self.assertEqual([], found)


if __name__ == "__main__":
    unittest.main()
