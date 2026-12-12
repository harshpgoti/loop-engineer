"""The doctor's required tool files exist in this checkout, so a fresh install does not report itself UNHEALTHY.

The list once named `commands/*.md` after that folder was folded into `skills/`, and every install, old and new,
ended with three missing-file errors.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import doctor  # noqa: E402


class RequiredToolFiles(unittest.TestCase):
    def test_every_required_tool_file_is_in_the_checkout(self) -> None:
        missing = [rel for rel in doctor.REQUIRED_TOOL_PATHS if not (doctor.ROOT / rel).is_file()]
        self.assertEqual(missing, [], "the doctor would report these as missing on every install")

    def test_the_three_routers_are_checked_as_skills(self) -> None:
        for name in ("plan-loop", "develop-product", "loop-engine"):
            with self.subTest(router=name):
                self.assertIn(f"skills/{name}/SKILL.md", doctor.REQUIRED_TOOL_PATHS)
        self.assertFalse([rel for rel in doctor.REQUIRED_TOOL_PATHS if rel.startswith("commands/")])


if __name__ == "__main__":
    unittest.main()
