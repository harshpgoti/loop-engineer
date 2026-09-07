"""Closeout must bound state without being asked.

The sizes this guards against did not come from a missing mechanism - `loop archive`
and the byte budgets both existed. They came from both being manual. These tests fail
if either half goes back to only reporting.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import session_lifecycle  # noqa: E402
import state_archive  # noqa: E402
import state_budget  # noqa: E402


def _tasks(done: int) -> str:
    out = ["version: 1", "project: T", "", "tasks:"]
    for i in range(1, done + 1):
        out.append(
            f"\n  - id: TASK-{i:03d}\n    title: Task {i}\n    status: completed\n"
            f"    gate: G-01\n    priority: P0\n    acceptance:\n"
            + "".join(f"      - criterion {j} {'y' * 120}\n" for j in range(6))
        )
    out.append("\n  - id: TASK-999\n    title: Open one\n    status: todo\n")
    return "\n".join(out) + "\n"


def _handoff(n: int) -> str:
    head = "# Handoff\n\n## Working rules\n\nKeep these.\n\n"
    return head + "\n".join(
        f"## New 2026-09-{(n - i) % 28 + 1:02d} (/plan-loop) - entry {i}\n\n{'z' * 3000}\n"
        for i in range(n)
    )


class CloseoutBounds(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        (self.ws / "memories").mkdir()
        (self.ws / "plan").mkdir()
        self.addCleanup(self.tmp.cleanup)

    def test_session_end_compacts_entry_shaped_files(self):
        """`loop archive` used to be a command someone had to remember to type."""
        (self.ws / "TASKS.yml").write_text(_tasks(30), encoding="utf-8")
        before = (self.ws / "TASKS.yml").stat().st_size
        session_lifecycle.session_end(self.ws, command="/develop-product", summary="t")
        after = (self.ws / "TASKS.yml").stat().st_size
        self.assertLess(after, before, "closeout must compact completed tasks, not just report them")
        self.assertTrue((self.ws / "plan" / "archive" / "TASKS_DONE.yml").is_file())

    def test_session_end_rotates_ledgers(self):
        (self.ws / "HANDOFF.md").write_text(_handoff(40), encoding="utf-8")
        before = (self.ws / "HANDOFF.md").stat().st_size
        session_lifecycle.session_end(self.ws, command="/plan-loop", summary="t")
        after = (self.ws / "HANDOFF.md").stat().st_size
        self.assertLess(after, before)
        self.assertLessEqual(after, 40_000, "a rotated handoff must be near its ceiling")

    def test_a_standing_section_survives_closeout(self):
        (self.ws / "HANDOFF.md").write_text(_handoff(40), encoding="utf-8")
        session_lifecycle.session_end(self.ws, command="/plan-loop", summary="t")
        self.assertIn("Keep these.", (self.ws / "HANDOFF.md").read_text(encoding="utf-8"))

    def test_closeout_loses_nothing(self):
        """Everything removed is readable in plan/archive/."""
        (self.ws / "HANDOFF.md").write_text(_handoff(40), encoding="utf-8")
        original = (self.ws / "HANDOFF.md").read_text(encoding="utf-8")
        session_lifecycle.session_end(self.ws, command="/plan-loop", summary="t")
        now = (self.ws / "HANDOFF.md").read_text(encoding="utf-8")
        archive = (self.ws / "plan" / "archive" / "HANDOFF_LOG.md").read_text(encoding="utf-8")
        for line in original.splitlines():
            if line.startswith("## "):
                self.assertTrue(line in now or line in archive, f"lost: {line[:40]}")

    def test_closeout_is_idempotent(self):
        (self.ws / "HANDOFF.md").write_text(_handoff(40), encoding="utf-8")
        session_lifecycle.session_end(self.ws, command="/plan-loop", summary="t")
        first = (self.ws / "HANDOFF.md").read_text(encoding="utf-8")
        session_lifecycle.session_end(self.ws, command="/plan-loop", summary="t")
        self.assertEqual(first, (self.ws / "HANDOFF.md").read_text(encoding="utf-8"))

    def test_every_ceiling_has_an_enforcer(self):
        """A ceiling with no mechanism is a comment.

        Both halves of this were true before and neither ran: the budgets existed and
        `loop archive` existed, and DECISIONS.md still reached 225KB.
        """
        COMPACTORS = {
            "TASKS.yml": state_archive.compact_tasks,
            "DOUBTS.md": state_archive.compact_doubts,
            "DECISIONS.md": state_archive.compact_decisions,
            "EVIDENCE_LOG.md": state_archive.compact_evidence,
        }
        for rel, spec in state_budget.CEILINGS.items():
            shape = spec["shape"]
            if shape in state_budget.SPLITTERS:
                self.assertIn("sink", spec, f"{rel} rotates but names no sink")
            elif shape == "entries":
                self.assertIn(rel, COMPACTORS, f"{rel} is entry-shaped but nothing compacts it")
            else:
                self.assertEqual("flat", shape, f"{rel} has an unknown shape")

    def test_closeout_runs_every_entry_compactor(self):
        """Adding a compactor without calling it at closeout is the regression."""
        source = Path(session_lifecycle.__file__).read_text(encoding="utf-8")
        for name in ("compact_tasks", "compact_doubts", "compact_decisions", "compact_evidence"):
            self.assertIn(f"state_archive.{name}", source, f"closeout never calls {name}")

if __name__ == "__main__":
    unittest.main()
