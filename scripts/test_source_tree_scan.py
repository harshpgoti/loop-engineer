"""release_check's source scan: a src/ layout with tests at the project root has tests."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import source_tree_scan as sts  # noqa: E402


class RootTests(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-scan-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "src").mkdir()
        (self.ws / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")

    def blockers(self) -> list[str]:
        return [item for item in sts.scan_source_tree(self.ws).p0 if "No test folder" in item]

    def test_a_src_layout_with_root_tests_has_tests(self) -> None:
        self.assertEqual(sts.find_source_root(self.ws), self.ws / "src")
        self.assertEqual(len(self.blockers()), 1)
        (self.ws / "tests").mkdir()
        (self.ws / "tests" / "test_app.py").write_text("def test_main() -> None:\n    assert True\n", encoding="utf-8")
        self.assertEqual(self.blockers(), [])

    def test_tests_inside_src_still_count(self) -> None:
        (self.ws / "src" / "tests").mkdir()
        self.assertEqual(self.blockers(), [])


if __name__ == "__main__":
    unittest.main()
