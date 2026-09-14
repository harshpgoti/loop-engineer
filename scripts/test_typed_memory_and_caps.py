"""Rules survive rotation verbatim; converge flags oversize diffs and duplicate work."""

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

import state_budget  # noqa: E402

RULE = "- **2026-01-02** [rule] Never run a migration against prod without written approval.\n"


class TypedMemory(unittest.TestCase):
    def memory(self) -> str:
        episodes = "".join(f"- **2026-09-{day:02d}** worked on claims import {'detail ' * 60}\n" for day in range(20, 9, -1))
        return "# Memory\n\n## Recent\n\n" + episodes + RULE

    def test_oldest_rule_is_never_moved_or_trimmed(self) -> None:
        plan = state_budget.plan_ledger(self.memory(), 900, keep_min=1, shape="bullets")
        self.assertIn(RULE, plan["head"])
        self.assertTrue(plan["move"], "episodes should still rotate")
        self.assertFalse(any("[rule]" in e["text"] for e in plan["move"] + plan["keep"]))

    def test_constraint_marker_counts_too(self) -> None:
        self.assertTrue(state_budget.is_rule({"lines": ["- **Constraint:** tenant id on every query\n"]}))
        self.assertFalse(state_budget.is_rule({"lines": ["- **2026-09-01** shipped the rule engine\n"]}))

    def test_undated_ledger_rule_heading_stays_standing(self) -> None:
        text = "# Handoff\n\n## [rule] Deploys need approval\n\nbody\n\n" + "".join(
            f"## 2026-09-{d:02d} - work\n\n{'x ' * 400}\n\n" for d in range(20, 10, -1)
        )
        plan = state_budget.plan_ledger(text, 1500, keep_min=1)
        self.assertIn("## [rule] Deploys need approval", plan["head"])


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class ConvergeCaps(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-caps-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "src").mkdir()
        for name in ("a.py", "b.py"):
            (self.ws / "src" / name).write_text("x = 1\n", encoding="utf-8")
        (self.ws / "TASKS.yml").write_text(
            "tasks:\n  - id: TASK-007\n    title: small change\n    status: review\n    max_files: 1\n    max_loc: 3\n",
            encoding="utf-8",
        )
        git(self.ws, "init", "-q")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "init")
        patcher = mock.patch.dict(os.environ, {"LOOP_NO_GH": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_diff_over_the_file_and_line_caps_is_a_gap(self) -> None:
        import feature_converge

        for name in ("a.py", "b.py"):
            (self.ws / "src" / name).write_text("x = 2\ny = 3\nz = 4\n", encoding="utf-8")
        gaps = feature_converge.size_and_duplicate_gaps(self.ws)
        self.assertTrue(any("changes 2 files; its cap is 1" in g for g in gaps), gaps)
        self.assertTrue(any("lines; its cap is 3" in g for g in gaps), gaps)

    def test_within_caps_is_clean(self) -> None:
        import feature_converge

        (self.ws / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
        self.assertEqual([], feature_converge.size_and_duplicate_gaps(self.ws))

    def test_another_branch_carrying_the_task_is_a_gap(self) -> None:
        import feature_converge

        git(self.ws, "branch", "feat/TASK-007-parallel-attempt")
        gaps = feature_converge.size_and_duplicate_gaps(self.ws)
        self.assertTrue(any("feat/TASK-007-parallel-attempt" in g for g in gaps), gaps)

    def test_converge_reports_caps_without_an_active_feature(self) -> None:
        import feature_converge

        for name in ("a.py", "b.py"):
            (self.ws / "src" / name).write_text("x = 9\n", encoding="utf-8")
        _, messages = feature_converge.converge(self.ws)
        self.assertTrue(any("its cap is 1" in m for m in messages), messages)


if __name__ == "__main__":
    unittest.main()
