"""Recall date window, provider lines in the manifest, and /commit stopped by executable constraints."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))


class RecallWindow(unittest.TestCase):
    def test_since_bounds_search_and_recent(self) -> None:
        import sqlite3

        import session_history
        import state_db_export

        folder = Path(tempfile.mkdtemp(prefix="loop-recall-"))
        self.addCleanup(shutil.rmtree, folder, True)
        db = folder / "state.db"
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL, workspace TEXT NOT NULL,"
                     " command TEXT, title TEXT NOT NULL, body TEXT NOT NULL, tags TEXT)")
        for created, title in (("2026-08-01T00:00:00", "billing decision old"), ("2026-09-10T00:00:00", "billing decision new")):
            conn.execute("INSERT INTO sessions (created_at, workspace, command, title, body, tags) VALUES (?, 'w', '/plan-loop', ?, 'billing', '')",
                         (created, title))
        conn.commit()
        conn.close()
        self.assertEqual("exported", state_db_export.export(folder)["status"])
        self.assertEqual(2, len(session_history.search(folder, "billing")))
        self.assertEqual(["billing decision new"], [r["title"] for r in session_history.search(folder, "billing", since="2026-09-01")])
        self.assertEqual(["billing decision new"], [r["title"] for r in session_history.recent(folder, since="2026-09-01")])


class ManifestProvider(unittest.TestCase):
    def test_configured_second_provider_is_announced(self) -> None:
        import session_lifecycle

        ws = Path(tempfile.mkdtemp(prefix="loop-prov-"))
        self.addCleanup(shutil.rmtree, ws, True)
        (ws / "plan").mkdir()
        (ws / "plan" / "main_plan.md").write_text("# P\n\nplan\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"LOOP_REVIEW_PROVIDER": "openai"}):
            text = session_lifecycle.render_manifest(ws, command="/plan-loop", tool="claude", hits=0, auto_skills=[])
        self.assertIn("## Second provider", text)
        self.assertIn("`openai` (cross-provider)", text)


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class CommitConstraints(unittest.TestCase):
    def test_a_credential_value_stops_the_commit(self) -> None:
        import dev

        ws = Path(tempfile.mkdtemp(prefix="loop-commit-"))
        self.addCleanup(shutil.rmtree, ws, True)
        (ws / "app.py").write_text("x = 1\n", encoding="utf-8")
        git(ws, "init", "-q")
        git(ws, "add", "-A")
        git(ws, "commit", "-q", "-m", "init")
        (ws / "app.py").write_text("KEY = 'AKIAABCDEFGHIJKLMNOP'\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"LOOP_NO_GH": "1"}):
            code = dev.cmd_commit(ws, message="feat(app): add key", paths=["app.py"])
        self.assertEqual(1, code)
        log = subprocess.run(["git", "-C", str(ws), "log", "--oneline"], capture_output=True, text=True).stdout
        self.assertEqual(1, len(log.strip().splitlines()))


if __name__ == "__main__":
    unittest.main()
