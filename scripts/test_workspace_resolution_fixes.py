"""Git Bash path conversion of `--command`, and workspace walk-up resolution."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import workspace_utils as wu  # noqa: E402


class NormalizeCommand(unittest.TestCase):
    def test_msys_converted_command_is_restored(self) -> None:
        self.assertEqual("/develop-product", wu.normalize_command("C:/Program Files/Git/develop-product"))

    def test_backslash_windows_path_is_restored(self) -> None:
        self.assertEqual("/plan-loop", wu.normalize_command(r"C:\Program Files\Git\plan-loop"))

    def test_plain_and_missing_slash(self) -> None:
        self.assertEqual("/plan-loop", wu.normalize_command("/plan-loop"))
        self.assertEqual("/plan-loop", wu.normalize_command("plan-loop"))

    def test_double_slash_escape_form(self) -> None:
        self.assertEqual("/develop-product", wu.normalize_command("//develop-product"))

    def test_codex_dollar_form_and_none_untouched(self) -> None:
        self.assertEqual("$loop-plan-loop", wu.normalize_command("$loop-plan-loop"))
        self.assertIsNone(wu.normalize_command(None))

    def test_trailing_text_is_kept(self) -> None:
        self.assertEqual("/plan-loop an idea", wu.normalize_command("C:/Program Files/Git/plan-loop an idea"))

    def test_session_lifecycle_predicates_see_the_normalized_name(self) -> None:
        import session_lifecycle

        self.assertTrue(session_lifecycle._command_bootstraps_plan(wu.normalize_command("C:/Program Files/Git/plan-loop")))


class WalkUp(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="loop-walkup-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)

    def _plan(self, folder: Path) -> Path:
        (folder / "plan").mkdir(parents=True, exist_ok=True)
        (folder / "plan" / "main_plan.md").write_text("# Plan\n", encoding="utf-8")
        return folder

    def test_product_root_resolves_to_its_loop_engineer_child(self) -> None:
        child = self._plan(self.root / "Product" / ".loop-engineer")
        self.assertEqual(child, wu.find_workspace(self.root / "Product"))

    def test_sibling_app_repo_resolves_to_the_product_workspace(self) -> None:
        child = self._plan(self.root / "Product" / ".loop-engineer")
        repo = self.root / "Product" / "Revenue Recovery Engine" / "backend"
        repo.mkdir(parents=True)
        self.assertEqual(child, wu.find_workspace(repo))

    def test_nearest_workspace_wins(self) -> None:
        self._plan(self.root / "outer")
        inner = self._plan(self.root / "outer" / "inner")
        (inner / "src").mkdir()
        self.assertEqual(inner, wu.find_workspace(inner / "src"))

    def test_uninitialized_folder_finds_nothing(self) -> None:
        self.assertIsNone(wu.find_workspace(self.root))

    def test_env_var_wins_over_search(self) -> None:
        with mock.patch.dict(os.environ, {"LOOP_WORKSPACE": str(self.root)}):
            self.assertEqual(self.root, wu.resolve_workspace())

    def test_cwd_fallback_when_nothing_found(self) -> None:
        previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, previous)
        with mock.patch.dict(os.environ, {"LOOP_WORKSPACE": ""}):
            self.assertEqual(self.root, wu.resolve_workspace())


class RefuseToSeed(unittest.TestCase):
    def test_build_command_does_not_seed_an_empty_folder(self) -> None:
        import session_lifecycle

        folder = Path(tempfile.mkdtemp(prefix="loop-empty-")).resolve()
        self.addCleanup(shutil.rmtree, folder, True)
        result = session_lifecycle.session_start(folder, command="C:/Program Files/Git/develop-product", skip_recall=True)
        self.assertIn("refused", result)
        self.assertEqual([], list(folder.iterdir()))


if __name__ == "__main__":
    unittest.main()
