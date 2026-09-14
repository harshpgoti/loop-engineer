"""A router that falls back on an exception says so in the manifest."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import degraded  # noqa: E402


class Degraded(unittest.TestCase):
    def setUp(self) -> None:
        degraded.clear()
        self.addCleanup(degraded.clear)
        self.ws = Path(tempfile.mkdtemp(prefix="loop-degraded-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# Product\n\na plan\n", encoding="utf-8")
        (self.ws / "TASKS.yml").write_text("tasks:\n  - id: T-1\n    title: x\n    status: todo\n", encoding="utf-8")
        (self.ws / "package.json").write_text("{}", encoding="utf-8")

    def test_note_is_recorded_once_and_rendered(self) -> None:
        err = RuntimeError("boom")
        degraded.note("somewhere.step", err)
        degraded.note("somewhere.step", err)
        self.assertEqual(1, len(degraded.notes()))
        self.assertIn("`somewhere.step` - RuntimeError: boom", "\n".join(degraded.manifest_lines()))

    def test_nothing_to_report_renders_nothing(self) -> None:
        self.assertEqual([], degraded.manifest_lines())

    def test_build_router_fallback_is_recorded(self) -> None:
        import build_phase

        with mock.patch("doubts.frontier", side_effect=RuntimeError("doubts file unreadable")):
            build_phase.compute_build_phase(self.ws)
        self.assertIn("build_phase._blocking_doubts", [n["where"] for n in degraded.notes()])

    def test_manifest_carries_the_degraded_block(self) -> None:
        import session_lifecycle

        with mock.patch("doubts.frontier", side_effect=RuntimeError("doubts file unreadable")):
            text = session_lifecycle.render_manifest(self.ws, command="/develop-product", tool=None, hits=0, auto_skills=[])
        self.assertIn("## Degraded", text)
        self.assertIn("doubts file unreadable", text)


if __name__ == "__main__":
    unittest.main()
