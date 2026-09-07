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
