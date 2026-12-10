"""CR-09: a test waiver is refused over a failed run for the same source unless the user overrides it."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_verification as tv  # noqa: E402
import verification as v  # noqa: E402


class WaiverOverRed(tv.Repo):
    def test_a_waiver_over_a_red_run_is_refused(self) -> None:
        self.config(tv.FAIL)
        red = self.run_tests(task="TASK-001")
        with self.assertRaises(v.VerificationError) as caught:
            v.mark_done(self.ws, "TASK-001", waiver="flaky in CI")
        self.assertIn(red["id"], str(caught.exception))
        self.assertIn("--override-red", str(caught.exception))
        self.assertNotIn("status: done", (self.ws / "TASKS.yml").read_text(encoding="utf-8"))
        self.assertEqual("test", v.records(self.ws)[-1]["kind"])

    def test_the_users_override_is_recorded_with_the_waiver(self) -> None:
        self.config(tv.FAIL)
        red = self.run_tests(task="TASK-001")
        result = v.mark_done(self.ws, "TASK-001", waiver="flaky in CI", override_red="known flake, ticket 12")
        self.assertFalse(result["verified"])
        self.assertIn(f"waived over red run {red['id']}", result["verified_by"])
        self.assertIn("override: known flake, ticket 12", result["verified_by"])
        row = v.records(self.ws)[-1]
        self.assertEqual((row["kind"], row["override_red"], row["red_run"]),
                         ("waiver", "known flake, ticket 12", red["id"]))

    def test_an_override_needs_a_waiver(self) -> None:
        with self.assertRaises(v.VerificationError):
            v.mark_done(self.ws, "TASK-001", override_red="the user accepts it")

    def test_a_red_run_for_an_older_source_does_not_block_a_waiver(self) -> None:
        self.config(tv.FAIL)
        self.run_tests(task="TASK-001")
        (self.ws / "src" / "claims.py").write_text("def load():\n    return 2\n", encoding="utf-8")
        self.assertIsNone(v.red_run(self.ws))
        result = v.mark_done(self.ws, "TASK-001", waiver="no database in CI")
        self.assertEqual('"waived - no database in CI"', result["verified_by"])


if __name__ == "__main__":
    unittest.main()
