"""A router refresh must never leave `SKILL.md` missing.

`install_skills` used to `rmtree` each router directory and recreate it, so every one of
~105 routers had a window with no `SKILL.md` on disk during an install. A coding agent
holds those skills registered and reads the file lazily, on invocation - landing in that
window produced `skills/loop-<name>/SKILL.md: failed to read file` for a router that was
fine a moment later, and fine again afterwards.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import install_skills


class RouterAtomicityTests(unittest.TestCase):
    def test_skill_md_is_never_absent_during_a_refresh(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            install_skills._write_router(dst, "first\n")
            self.assertEqual("first\n", (dst / "SKILL.md").read_text(encoding="utf-8"))

            # Observe the file on every filesystem event a rewrite performs.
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

            self.assertTrue(all(seen), "SKILL.md vanished during the refresh")
            self.assertEqual("second\n", (dst / "SKILL.md").read_text(encoding="utf-8"))

    def test_refresh_clears_stale_extras_but_keeps_skill_md(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            dst.mkdir()
            (dst / "SKILL.md").write_text("old\n", encoding="utf-8")
            (dst / "leftover.md").write_text("from an older install\n", encoding="utf-8")

            install_skills._write_router(dst, "new\n")

            self.assertEqual("new\n", (dst / "SKILL.md").read_text(encoding="utf-8"))
            self.assertFalse((dst / "leftover.md").exists())
            self.assertFalse((dst / "SKILL.md.tmp").exists())

    def test_replaces_a_file_sitting_where_the_directory_belongs(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            dst = Path(tmp) / "loop-example"
            dst.write_text("a file, not a directory\n", encoding="utf-8")

            install_skills._write_router(dst, "body\n")

            self.assertTrue(dst.is_dir())
            self.assertEqual("body\n", (dst / "SKILL.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
