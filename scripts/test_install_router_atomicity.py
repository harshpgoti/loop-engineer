"""A router refresh must never leave `SKILL.md` missing, and must never abort the install.

Two regressions this pins, in order of how they were found:

1. `install_skills` used to `rmtree` each router directory and recreate it, so every one
   of ~1,890 routers had a window with no `SKILL.md` on disk. A coding agent holds those
   skills registered and reads the file lazily, on invocation - landing in that window
   produced `skills/loop-<name>/SKILL.md: failed to read file` for a router that was fine
   a moment later.

2. The first fix swapped that for `os.replace`, which on Windows raises
   `PermissionError` (WinError 5) whenever another process holds either file - a
   real-time virus scanner reading the file we just wrote is enough. That aborted
   `loop update` partway through the third harness, leaving the rest uninstalled.
"""

from __future__ import annotations

import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_skills


class RouterAtomicityTests(unittest.TestCase):
    def test_skill_md_is_never_absent_during_a_refresh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            install_skills._write_router(dst, "first\n")

            seen: list[bool] = []
            real_replace = install_skills.os.replace

            def watched(src, dest):
                seen.append((dst / "SKILL.md").exists())
                real_replace(src, dest)
                seen.append((dst / "SKILL.md").exists())

            install_skills.os.replace = watched
            try:
                install_skills._write_router(dst, "second\n")
            finally:
                install_skills.os.replace = real_replace

            self.assertTrue(seen, "the refresh never attempted a swap")
            self.assertTrue(all(seen), "SKILL.md vanished during the refresh")
            self.assertEqual("second\n", (dst / "SKILL.md").read_text(encoding="utf-8"))

    def test_unchanged_router_is_not_rewritten(self) -> None:
        """The common `loop update` changes nothing; it should touch nothing."""
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            install_skills._write_router(dst, "same\n")
            before = (dst / "SKILL.md").stat().st_mtime_ns

            calls: list[tuple] = []
            real_replace = install_skills.os.replace
            install_skills.os.replace = lambda s, d: (calls.append((s, d)), real_replace(s, d))[1]
            try:
                install_skills._write_router(dst, "same\n")
            finally:
                install_skills.os.replace = real_replace

            self.assertEqual([], calls, "an unchanged router was rewritten")
            self.assertEqual(before, (dst / "SKILL.md").stat().st_mtime_ns)

    def test_locked_destination_does_not_abort_the_install(self) -> None:
        """WinError 5 on the swap must degrade to an in-place write, not raise."""
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            install_skills._write_router(dst, "old\n")

            real_replace = install_skills.os.replace

            def always_denied(src, dest):
                raise PermissionError(5, "Access is denied")

            install_skills.os.replace = always_denied
            try:
                install_skills._write_router(dst, "new\n")   # must not raise
            finally:
                install_skills.os.replace = real_replace

            self.assertEqual("new\n", (dst / "SKILL.md").read_text(encoding="utf-8"))
            self.assertFalse((dst / "SKILL.md.tmp").exists(), "tmp left behind")

    def test_transient_lock_is_retried_then_succeeds(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            install_skills._write_router(dst, "old\n")

            real_replace = install_skills.os.replace
            state = {"n": 0}

            def denied_twice(src, dest):
                state["n"] += 1
                if state["n"] <= 2:
                    raise PermissionError(5, "Access is denied")
                return real_replace(src, dest)

            install_skills.os.replace = denied_twice
            try:
                install_skills._write_router(dst, "new\n")
            finally:
                install_skills.os.replace = real_replace

            self.assertEqual(3, state["n"], "the swap was not retried")
            self.assertEqual("new\n", (dst / "SKILL.md").read_text(encoding="utf-8"))

    def test_refresh_clears_stale_extras_and_interrupted_tmp(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            dst.mkdir()
            (dst / "SKILL.md").write_text("old\n", encoding="utf-8")
            (dst / "leftover.md").write_text("from an older install\n", encoding="utf-8")
            (dst / "SKILL.md.tmp").write_text("from an interrupted install\n", encoding="utf-8")

            install_skills._write_router(dst, "new\n")

            self.assertEqual("new\n", (dst / "SKILL.md").read_text(encoding="utf-8"))
            self.assertFalse((dst / "leftover.md").exists())
            self.assertFalse((dst / "SKILL.md.tmp").exists())

    def test_read_only_destination_is_replaced(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            install_skills._write_router(dst, "old\n")
            target = dst / "SKILL.md"
            target.chmod(stat.S_IREAD)
            try:
                install_skills._write_router(dst, "new\n")
                self.assertEqual("new\n", target.read_text(encoding="utf-8"))
            finally:
                target.chmod(stat.S_IWRITE | stat.S_IREAD)

    def test_replaces_a_file_sitting_where_the_directory_belongs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            dst.write_text("a file, not a directory\n", encoding="utf-8")

            install_skills._write_router(dst, "body\n")

            self.assertTrue(dst.is_dir())
            self.assertEqual("body\n", (dst / "SKILL.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
