"""Pruning must never remove the backup someone would actually reach for."""

from __future__ import annotations

import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import workspace_gc as gc  # noqa: E402


class RetiredStarters(unittest.TestCase):
    """A starter file this version no longer lays may still sit untouched in an older workspace."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        (self.ws / ".ai").mkdir()
        self.addCleanup(self.tmp.cleanup)

    def test_the_session_log_nobody_wrote_in_is_retired_and_a_written_one_is_left_without_a_word(self):
        log = self.ws / ".ai" / "SESSION_LOG.md"
        log.write_text("# Session Log\n\nAppend-only session notes for the current user's product loop.\n\n## 2026-12-01\n\n- status\n",
                       encoding="utf-8", newline="\n")
        self.assertEqual([], gc.retire_generated(self.ws), "no line that reads like a fault at every session start")
        self.assertTrue(log.is_file())
        log.write_text("# Session Log\n\nAppend-only session notes for the current user's product loop.\n", encoding="utf-8", newline="\n")
        self.assertEqual(["retired unused template .ai/SESSION_LOG.md"], gc.retire_generated(self.ws))
        self.assertFalse(log.exists())

    def test_every_starter_the_cleanup_knows_is_there_or_kept_as_text(self):
        root = Path(gc.__file__).resolve().parents[1] / "templates"
        missing = [rel for rel, name in gc._STARTERS.items() if rel not in gc._RETIRED_STARTERS and not (root / name).is_file()]
        self.assertEqual([], missing)


class Prune(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.root = self.ws / gc.BACKUP_ROOT
        self.root.mkdir(parents=True)
        self.addCleanup(self.tmp.cleanup)

    def _entry(self, family: str, name: str, age_days: float, size: int = 100):
        d = self.root / family
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text("x" * size, encoding="utf-8")
        t = time.time() - age_days * 86_400
        os.utime(p, (t, t))
        return p

    def test_recent_backups_are_always_kept(self):
        for i in range(8):
            self._entry("budget", f"HANDOFF-{i}.md", age_days=1)
        gc.prune_backups(self.ws)
        self.assertEqual(8, len(list((self.root / "budget").iterdir())))

    def test_only_exact_repeat_memory_backups_are_deduplicated(self):
        older = self._entry("memories", "MEMORY-20260101T120000Z.md", 2)
        newest = self._entry("memories", "MEMORY-20260102T120000Z.md", 1)
        unique = self._entry("memories", "MEMORY-20260103T120000Z.md", 0, 101)
        personal = self._entry("memories", "other.md", 3)
        gc.prune_backups(self.ws, apply=False)
        self.assertTrue(older.exists())
        gc.prune_backups(self.ws)
        self.assertFalse(older.exists())
        self.assertTrue(all(p.exists() for p in (newest, unique, personal)))
        self.assertFalse(gc.prune_backups(self.ws)["removed"])

    def test_the_newest_few_survive_any_age(self):
        """The most recent undo must always be reachable."""
        for i in range(6):
            self._entry("budget", f"HANDOFF-{i}.md", age_days=400 + i)
        gc.prune_backups(self.ws)
        left = list((self.root / "budget").iterdir())
        self.assertEqual(gc.KEEP_PER_FAMILY, len(left))

    def test_old_and_superseded_entries_go(self):
        for i in range(10):
            self._entry("budget", f"HANDOFF-{i}.md", age_days=90 + i, size=1000)
        report = gc.prune_backups(self.ws)
        self.assertEqual(10 - gc.KEEP_PER_FAMILY, len(report["removed"]))
        self.assertGreater(report["freed"], 0)

    def test_families_are_pruned_independently(self):
        """A busy family must not evict a quiet one's only backups."""
        for i in range(6):
            self._entry("budget", f"b-{i}.md", age_days=100 + i)
        for i in range(2):
            self._entry("yaml", f"y-{i}.md", age_days=100 + i)
        gc.prune_backups(self.ws)
        self.assertEqual(2, len(list((self.root / "yaml").iterdir())), "a small family is untouched")
        self.assertEqual(gc.KEEP_PER_FAMILY, len(list((self.root / "budget").iterdir())))

    def test_dry_run_removes_nothing(self):
        for i in range(8):
            self._entry("budget", f"b-{i}.md", age_days=200)
        report = gc.prune_backups(self.ws, apply=False)
        self.assertTrue(report["removed"])
        self.assertEqual(8, len(list((self.root / "budget").iterdir())))

    def test_a_missing_backup_root_is_not_an_error(self):
        empty = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(empty, ignore_errors=True))
        self.assertEqual([], gc.prune_backups(Path(empty))["removed"])

    def test_only_backups_are_ever_touched(self):
        self._entry("budget", "b.md", age_days=999)
        (self.ws / "HANDOFF.md").write_text("live state", encoding="utf-8")
        gc.prune_backups(self.ws)
        self.assertEqual("live state", (self.ws / "HANDOFF.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()


class TotalSizeCeiling(unittest.TestCase):
    """Age cannot bound a one-shot backup.

    A migration writes one large entry; that entry is the newest of its family
    forever, so `KEEP_PER_FAMILY` protects it at any age. Four such entries were
    4.2MB of a 4.9MB store - as large as the workspace they protect.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.root = self.ws / gc.BACKUP_ROOT
        self.root.mkdir(parents=True)
        self.addCleanup(self.tmp.cleanup)

    def _oneshot(self, name: str, size: int, age_days: float):
        d = self.root / name
        d.mkdir(parents=True, exist_ok=True)
        p = d / "copy.md"
        p.write_text("x" * size, encoding="utf-8")
        t = time.time() - age_days * 86_400
        os.utime(p, (t, t))
        os.utime(d, (t, t))
        return d

    def test_a_single_entry_family_is_not_protected_forever(self):
        for i in range(5):
            self._oneshot(f"records-2026090{i}T10032{i}Z", 400_000, age_days=i)
        report = gc.prune_backups(self.ws, total_budget=1_000_000)
        self.assertTrue(report["removed"], "a one-shot family must be reachable by the size ceiling")

    def test_the_newest_of_each_kind_always_survives(self):
        for i in range(4):
            self._oneshot(f"records-2026090{i}T10032{i}Z", 900_000, age_days=i)
        gc.prune_backups(self.ws, total_budget=1)
        left = [d for d in self.root.iterdir() if d.is_dir()]
        self.assertGreaterEqual(len(left), 1, "one undo per kind must survive any ceiling")

    def test_a_store_inside_the_ceiling_is_untouched(self):
        self._oneshot("records-20260901T100323Z", 1000, age_days=100)
        self.assertEqual([], gc.prune_backups(self.ws, total_budget=1_000_000)["removed"])

    def test_oldest_go_first(self):
        self._oneshot("records-20260801T100323Z", 600_000, age_days=30)
        new = self._oneshot("records-20260906T100323Z", 600_000, age_days=1)
        gc.prune_backups(self.ws, total_budget=700_000)
        self.assertTrue(new.exists(), "the newest must outlive the oldest")
