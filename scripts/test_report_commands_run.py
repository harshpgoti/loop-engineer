"""The report commands run end to end.

`deployment_plan`, `prod_gap` and `status` called `date.today()` with no `date` import,
and `release_check.analyze` rendered a `prod_gap` it never defined - each raised
NameError the moment it wrote its report. Nothing ran them, so nothing noticed.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent


class ReportCommandsRun(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-reports-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# Product\n\n- **Name:** Demo\n", encoding="utf-8")
        (self.ws / "TASKS.yml").write_text("tasks:\n  - id: T-1\n    title: x\n    status: todo\n", encoding="utf-8")
        (self.ws / "GATES.yml").write_text("gates:\n", encoding="utf-8")
        (self.ws / "DOUBTS.md").write_text("# Doubts\n", encoding="utf-8")
        (self.ws / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")

    def run_script(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPTS / args[0]), *args[1:]], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", cwd=self.ws, timeout=120)

    def assert_ran(self, proc: subprocess.CompletedProcess) -> None:
        self.assertNotIn("Traceback", proc.stderr, proc.stderr[-2000:])
        self.assertNotIn("NameError", proc.stderr)

    def test_status(self) -> None:
        self.assert_ran(self.run_script("status.py", "--workspace", str(self.ws)))

    def test_release_check(self) -> None:
        self.assert_ran(self.run_script("release_check.py", "--workspace", str(self.ws)))

    def test_deployment_plan(self) -> None:
        self.assert_ran(self.run_script("deployment_plan.py", "--workspace", str(self.ws), "--source", "plan"))

    def test_prod_gap(self) -> None:
        self.assert_ran(self.run_script("prod_gap.py", "--workspace", str(self.ws)))


if __name__ == "__main__":
    unittest.main()
