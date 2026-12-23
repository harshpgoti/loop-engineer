"""Tests for the app/data split (global) and .loop-engineer/ nesting (local),
plus the legacy-layout migration. Stdlib unittest, no live network.

Run: python scripts/test_workspace_layout.py
"""

from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import loop_home
import migrate_legacy_layout as mll
import workspace_resolver as wr
import workspace_utils as wu


class LoopHomeSandbox(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="loop-layout-test-")).resolve()
        self._prev = os.environ.get("LOOP_ENGINEER_HOME")
        os.environ["LOOP_ENGINEER_HOME"] = str(self.tmp)

    def tearDown(self) -> None:
        if self._prev is None:
            os.environ.pop("LOOP_ENGINEER_HOME", None)
        else:
            os.environ["LOOP_ENGINEER_HOME"] = self._prev
        shutil.rmtree(self.tmp, ignore_errors=True)


class TestLoopHome(LoopHomeSandbox):
    def test_data_home_is_sibling_of_app(self) -> None:
        self.assertEqual(loop_home.data_home(), self.tmp / "data")
        self.assertEqual(loop_home.app_path(), self.tmp / "app")
        self.assertNotEqual(loop_home.data_home(), loop_home.app_path())

    def test_global_data_home_matches_data_home(self) -> None:
        self.assertEqual(loop_home.global_data_home(), loop_home.data_home())

    def test_registry_path_lives_under_data(self) -> None:
        self.assertEqual(
            loop_home.registry_path(), self.tmp / "data" / "registry" / "workspaces.json"
        )

    def test_ensure_loop_home_creates_app_bin_data(self) -> None:
        loop_home.ensure_loop_home()
        self.assertTrue((self.tmp / "app").is_dir())
        self.assertTrue((self.tmp / "bin").is_dir())
        self.assertTrue((self.tmp / "data").is_dir())
        self.assertTrue((self.tmp / "data" / "registry").is_dir())


class TestLocalDataDir(unittest.TestCase):
    def test_appends_dot_loop_engineer(self) -> None:
        product = Path("example-product")
        self.assertEqual(wr.local_data_dir(product), product / ".loop-engineer")


class TestSharedReportHelpers(unittest.TestCase):
    def test_bounded_read_and_rendering_have_one_contract(self) -> None:
        import workspace_utils as wu

        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "source.md"
            source.write_text("  abcdef  ", encoding="utf-8")
            self.assertEqual("abcd\n\n_...truncated_", wu.read_text(source, 4))
        self.assertEqual("Hello Loop", wu.render_template("Hello {{NAME}}", {"NAME": "Loop"}))
        self.assertEqual("- None.", wu.bullet([]))
        self.assertEqual("- a\n- b", wu.bullet(["a", "b"]))

    def test_session_log_append_is_structured(self) -> None:
        import workspace_utils as wu

        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")  # a workspace from before the one record
            wu.append_session_log(workspace, "Status snapshot", ["Updated `STATUS.md`."])
            text = (workspace / ".ai" / "SESSION_LOG.md").read_text(encoding="utf-8")
            self.assertIn(" - Status snapshot", text)
            self.assertIn("- Updated `STATUS.md`.", text)

    def test_a_workspace_that_keeps_one_record_keeps_no_session_log(self) -> None:
        import workspace_utils as wu

        with tempfile.TemporaryDirectory() as tmp:
            wu.append_session_log(Path(tmp), "Status snapshot", ["Updated `STATUS.md`."])
            self.assertEqual([], list(Path(tmp).iterdir()))


class TestFindLocalWorkspace(LoopHomeSandbox):
    def setUp(self) -> None:
        super().setUp()
        self.product = self.tmp.parent / f"product-{os.getpid()}-{id(self)}"
        self.product.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.product, ignore_errors=True)
        super().tearDown()

    def test_no_data_dir_returns_none(self) -> None:
        self.assertIsNone(wr.find_local_workspace(self.product))

    def test_finds_nested_data_dir_with_markers(self) -> None:
        nested = self.product / ".loop-engineer" / "memories"
        nested.mkdir(parents=True)
        (nested / "MEMORY.md").write_text("# mem", encoding="utf-8")

        found = wr.find_local_workspace(self.product)
        self.assertEqual(found, self.product / ".loop-engineer")

    def test_finds_from_nested_subdirectory(self) -> None:
        nested = self.product / ".loop-engineer" / "memories"
        nested.mkdir(parents=True)
        (nested / "MEMORY.md").write_text("# mem", encoding="utf-8")
        deep = self.product / "src" / "components"
        deep.mkdir(parents=True)

        found = wr.find_local_workspace(deep)
        self.assertEqual(found, self.product / ".loop-engineer")

    def test_flat_legacy_markers_not_detected_as_new_style(self) -> None:
        """Old flat layout (no .loop-engineer/ subfolder) should NOT resolve
        as a valid new-style local workspace - that's the migration's job."""
        flat = self.product / "memories"
        flat.mkdir(parents=True)
        (flat / "MEMORY.md").write_text("# mem", encoding="utf-8")

        self.assertIsNone(wr.find_local_workspace(self.product))


class TestResolveEffectiveWorkspace(LoopHomeSandbox):
    def setUp(self) -> None:
        super().setUp()
        self.product = self.tmp.parent / f"product-{os.getpid()}-{id(self)}"
        self.product.mkdir(parents=True, exist_ok=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.product, ignore_errors=True)
        super().tearDown()

    def test_explicit_path_resolves_as_is(self) -> None:
        path, mode = wr.resolve_effective_workspace(str(self.product))
        self.assertEqual(mode, "local")
        self.assertEqual(path, self.product.resolve())

    def test_no_explicit_path_resolves_to_cwd(self) -> None:
        path, mode = wr.resolve_effective_workspace(None, cwd=self.product)
        self.assertEqual(mode, "local")
        self.assertEqual(path, self.product.resolve())


class TestRegisteredWorkspaceResolution(unittest.TestCase):
    def test_no_detection_explicit_path_wins(self) -> None:
        root = Path(tempfile.mkdtemp(prefix="loop-explicit-workspace-"))
        self.addCleanup(shutil.rmtree, root, True)
        self.assertEqual(root.resolve(), wu.resolve_workspace(str(root)))

    def test_no_detection_defaults_to_cwd(self) -> None:
        # An empty folder: the checkout the suite runs from can have a workspace of its own.
        root = Path(tempfile.mkdtemp(prefix="loop-no-workspace-")).resolve()
        self.addCleanup(shutil.rmtree, root, True)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(root)
        with mock.patch.dict(os.environ):
            os.environ.pop("LOOP_WORKSPACE", None)
            self.assertEqual(root, wu.resolve_workspace())

class TestMigrateLegacyLayout(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="loop-migrate-legacy-test-"))
        self.home = self.tmp / "home"
        self.product = self.tmp / "product"
        self.home.mkdir()
        self.product.mkdir()
        self._prev = os.environ.get("LOOP_ENGINEER_HOME")
        os.environ["LOOP_ENGINEER_HOME"] = str(self.home)

    def tearDown(self) -> None:
        if self._prev is None:
            os.environ.pop("LOOP_ENGINEER_HOME", None)
        else:
            os.environ["LOOP_ENGINEER_HOME"] = self._prev
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed_legacy_global(self) -> None:
        (self.home / "memories").mkdir()
        (self.home / "memories" / "MEMORY.md").write_text("# old", encoding="utf-8")
        (self.home / "main_plan.md").write_text("plan", encoding="utf-8")
        (self.home / "state.db").write_text("db", encoding="utf-8")

    def _seed_legacy_local(self) -> None:
        (self.product / "memories").mkdir()
        (self.product / "memories" / "MEMORY.md").write_text("# old local", encoding="utf-8")
        (self.product / "main_plan.md").write_text("plan", encoding="utf-8")
        (self.product / "src").mkdir()
        (self.product / "src" / "index.js").write_text("code", encoding="utf-8")

    def test_is_legacy_global_detects_flat_layout(self) -> None:
        self.assertFalse(mll.is_legacy_global(self.home))
        self._seed_legacy_global()
        self.assertTrue(mll.is_legacy_global(self.home))

    def test_is_legacy_global_false_once_data_dir_exists(self) -> None:
        self._seed_legacy_global()
        (self.home / "data").mkdir()
        self.assertFalse(mll.is_legacy_global(self.home))

    def test_migrate_global_dry_run_does_not_move(self) -> None:
        self._seed_legacy_global()
        mll.migrate_global(apply=False)
        self.assertTrue((self.home / "memories").exists())
        self.assertFalse((self.home / "data").exists())

    def test_migrate_global_apply_moves_into_data(self) -> None:
        self._seed_legacy_global()
        mll.migrate_global(apply=True)
        self.assertFalse((self.home / "memories").exists())
        self.assertTrue((self.home / "data" / "memories" / "MEMORY.md").exists())
        self.assertTrue((self.home / "data" / "main_plan.md").exists())
        self.assertTrue((self.home / "data" / "state.db").exists())

    def test_migrate_local_apply_moves_and_protects_product_code(self) -> None:
        self._seed_legacy_local()
        mll.migrate_local(self.product, apply=True)
        self.assertFalse((self.product / "memories").exists())
        self.assertTrue((self.product / ".loop-engineer" / "memories" / "MEMORY.md").exists())
        # Product's own code must be completely untouched.
        self.assertTrue((self.product / "src" / "index.js").exists())
        self.assertEqual((self.product / "src" / "index.js").read_text(encoding="utf-8"), "code")

    def test_migrate_local_does_not_bulk_move_docs_or_skills(self) -> None:
        self._seed_legacy_local()
        (self.product / "docs").mkdir()
        (self.product / "docs" / "my-own-readme.md").write_text("mine", encoding="utf-8")
        mll.migrate_local(self.product, apply=True)
        # docs/ is flagged, not moved - the user's own file must stay put.
        self.assertTrue((self.product / "docs" / "my-own-readme.md").exists())

    def test_migrate_skips_when_target_exists(self) -> None:
        self._seed_legacy_global()
        (self.home / "data").mkdir()
        (self.home / "data" / "memories").mkdir()
        results = mll.migrate_global(apply=True)
        self.assertTrue(any("nothing to do" in r for r in results))
        # Original untouched since is_legacy_global returns False once data/ exists.
        self.assertTrue((self.home / "memories").exists())


class TestMainPlanResolver(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="loop-mainplan-test-"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_prefers_canonical_plan_location(self) -> None:
        from memory_paths import main_plan_file

        (self.tmp / "plan").mkdir()
        (self.tmp / "plan" / "main_plan.md").write_text("canonical", encoding="utf-8")
        (self.tmp / "main_plan.md").write_text("legacy", encoding="utf-8")
        self.assertEqual(main_plan_file(self.tmp), self.tmp / "plan" / "main_plan.md")

    def test_falls_back_to_legacy_root(self) -> None:
        from memory_paths import main_plan_file

        (self.tmp / "main_plan.md").write_text("legacy", encoding="utf-8")
        self.assertEqual(main_plan_file(self.tmp), self.tmp / "main_plan.md")

    def test_defaults_to_canonical_when_neither_exists(self) -> None:
        from memory_paths import main_plan_file

        self.assertEqual(main_plan_file(self.tmp), self.tmp / "plan" / "main_plan.md")


class TestWorkspaceMigration(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="loop-mig008-test-"))
        import migrate_workspace

        self.apply = migrate_workspace.apply_workspace_v8

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed(self, ws, rel, src):
        return None

    def test_moves_main_plan_into_plan_dir(self) -> None:
        (self.tmp / "main_plan.md").write_text("# Plan", encoding="utf-8")
        self.apply(self.tmp, self._seed)
        self.assertFalse((self.tmp / "main_plan.md").exists())
        self.assertEqual((self.tmp / "plan" / "main_plan.md").read_text(encoding="utf-8"), "# Plan")

    def test_removes_duplicate_root_memory(self) -> None:
        (self.tmp / "memories").mkdir()
        (self.tmp / "memories" / "MEMORY.md").write_text("# Mem\n", encoding="utf-8")
        (self.tmp / "MEMORY.md").write_text("# Mem\n", encoding="utf-8")
        self.apply(self.tmp, self._seed)
        self.assertFalse((self.tmp / "MEMORY.md").exists())
        self.assertTrue((self.tmp / "memories" / "MEMORY.md").exists())

    def test_preserves_diverged_root_memory(self) -> None:
        (self.tmp / "memories").mkdir()
        (self.tmp / "memories" / "MEMORY.md").write_text("# canonical", encoding="utf-8")
        (self.tmp / "MEMORY.md").write_text("# diverged edits", encoding="utf-8")
        self.apply(self.tmp, self._seed)
        self.assertFalse((self.tmp / "MEMORY.md").exists())
        backup = self.tmp / "memories" / "MEMORY.root-legacy.md"
        self.assertEqual(backup.read_text(encoding="utf-8"), "# diverged edits")
        self.assertEqual((self.tmp / "memories" / "MEMORY.md").read_text(encoding="utf-8"), "# canonical")

    def test_moves_root_memory_when_no_canonical(self) -> None:
        (self.tmp / "MEMORY.md").write_text("# only copy", encoding="utf-8")
        self.apply(self.tmp, self._seed)
        self.assertEqual((self.tmp / "memories" / "MEMORY.md").read_text(encoding="utf-8"), "# only copy")

    def test_moves_startup_memory(self) -> None:
        (self.tmp / "STARTUP_MEMORY.md").write_text("legacy", encoding="utf-8")
        self.apply(self.tmp, self._seed)
        self.assertFalse((self.tmp / "STARTUP_MEMORY.md").exists())
        self.assertTrue((self.tmp / "memories" / "STARTUP_MEMORY.md").exists())

    def test_idempotent_on_organized_workspace(self) -> None:
        (self.tmp / "plan").mkdir()
        (self.tmp / "plan" / "main_plan.md").write_text("# Plan", encoding="utf-8")
        results = self.apply(self.tmp, self._seed)
        self.assertTrue((self.tmp / "memories/MEMORY.md").exists())
        self.assertEqual(["MEMORY.md: exists"], self.apply(self.tmp, self._seed))
        self.assertTrue(results)

    def test_migration_does_not_install_blank_reports(self) -> None:
        requested = []

        def record_seed(ws, rel, src):
            requested.append((rel, src))
            return None

        self.apply(self.tmp, record_seed)
        self.assertEqual([], requested)
        self.assertFalse((self.tmp / ".loop" / "pending").exists())




class CommandReachability(unittest.TestCase):
    """A capability nothing names is a capability that never runs.

    Four checks shipped in exactly that state - `loop evidence`, `loop fresh`,
    `loop graph`, `loop archive` - and an audit by hand was the only thing that
    found them. This makes the rule the suite's problem instead of mine.
    """

    def setUp(self) -> None:
        import validate_template

        self.vt = validate_template

    def test_the_current_surface_is_fully_reachable(self) -> None:
        errors: list[str] = []
        self.vt.check_command_reachability(errors)
        self.assertEqual([], errors)

    def test_an_unwired_command_fails_validation(self) -> None:
        original = self.vt.loop_subcommands
        self.vt.loop_subcommands = lambda: original() + ["zzz-orphan"]
        try:
            errors: list[str] = []
            self.vt.check_command_reachability(errors)
        finally:
            self.vt.loop_subcommands = original
        self.assertTrue(any("zzz-orphan" in e for e in errors))

    def test_a_manual_by_design_command_is_exempt(self) -> None:
        original = self.vt.loop_subcommands
        self.vt.loop_subcommands = lambda: original() + ["zzz-orphan"]
        self.vt.MANUAL_BY_DESIGN["zzz-orphan"] = "test exemption"
        try:
            errors: list[str] = []
            self.vt.check_command_reachability(errors)
        finally:
            self.vt.loop_subcommands = original
            del self.vt.MANUAL_BY_DESIGN["zzz-orphan"]
        self.assertEqual([], errors)

    def test_a_retired_exemption_is_reported(self) -> None:
        """An exemption outliving its command is a stale excuse, not a rule."""
        self.vt.MANUAL_BY_DESIGN["zzz-gone"] = "no longer exists"
        try:
            errors: list[str] = []
            self.vt.check_command_reachability(errors)
        finally:
            del self.vt.MANUAL_BY_DESIGN["zzz-gone"]
        self.assertTrue(any("zzz-gone" in e for e in errors))

    def test_slash_and_skill_forms_count_as_reachable(self) -> None:
        """`compact` is reached as `/compact-loop`, `sync` as `/sync-loop-state`."""
        errors: list[str] = []
        self.vt.check_command_reachability(errors)
        joined = " ".join(errors)
        for name in ("compact", "status", "sync"):
            self.assertNotIn(f"loop {name}`", joined)

    def test_every_exemption_states_a_reason(self) -> None:
        for name, reason in self.vt.MANUAL_BY_DESIGN.items():
            self.assertTrue(reason.strip(), f"{name} is exempt with no reason given")


class TestWorkspaceHygiene(unittest.TestCase):
    """Session lifecycle must shrink workspace mess, not just add to it."""

    def test_start_retires_folded_generated_files(self) -> None:
        from session_lifecycle import session_start
        from zipfile import ZipFile

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "plan").mkdir()
            reports = {
                "plan/SESSION_RECALL.md": "# Session Recall\n\n**Updated:** 2026-01-01\nAuto-generated from `state.db` at loop start.\n",
                "plan/SESSION_CLOSEOUT.md": "# Session Closeout\n\n**Generated:** 2026-01-01\nAlways-on memory closeout from `loop session-end`.\n## Next agent\n",
                "plan/MEMORY_REVIEW.md": "# Memory Review\n\n**Updated:** 2026-01-01\n**Workspace:** example\n## Usage\n## Curator Actions\n",
                "COMPACT.md": "# Compact Context\n\n**Updated:** 2026-01-01\n## Product State\n## What Happened\n",
            }
            for rel, body in reports.items():
                (ws / rel).write_bytes(body.encode())
            result = session_start(ws, command="/plan-loop", tool="test", text="")
            session_start(ws, command="/ask-loop", skip_recall=True)
            archive, = (ws / ".loop" / "backups").rglob("*.zip")
            with ZipFile(archive) as backup:
                for rel, body in reports.items():
                    self.assertFalse((ws / rel).exists(), rel)
                    self.assertEqual(body.encode(), backup.read(rel))
            self.assertTrue(any("retired" in a for a in result["maintenance"]))

    def test_previous_setup_loses_only_untouched_starters_even_on_repeated_start(self):
        from session_lifecycle import session_start
        from memory_paths import ensure_memory_layout
        from workspace_utils import ROOT

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            ensure_memory_layout(ws)
            (ws / "COMPACT.md").write_text("# Compact Context\nMy notes", encoding="utf-8")
            (ws / "memories" / "USER.md").write_text("# My preferences", encoding="utf-8")
            (ws / "plan").mkdir()
            (ws / "plan" / "AUTO_SKILLS.md").write_text("human choice", encoding="utf-8")
            (ws / "plan" / "AUTO_CUSTOM.md").write_text("private notes", encoding="utf-8")
            shutil.copyfile(ROOT / "templates/status.template.md", ws / "STATUS.md")
            shutil.copyfile(ROOT / "templates/doctor.template.md", ws / "DOCTOR.md")
            with (ws / "DOCTOR.md").open("a", encoding="utf-8") as report:
                report.write("Checked manually")
            for _ in range(2):
                started = session_start(ws, command="/ask-loop", skip_recall=True)
                for path in ("COMPACT.md", "DOCTOR.md", "memories/USER.md", "plan/AUTO_SKILLS.md", "plan/AUTO_CUSTOM.md"):
                    self.assertTrue((ws / path).exists(), path)
                for path in ("memories/SOUL.md", "skills/README.md", "CONTEXT.md", "STATUS.md", ".loop/pending"):
                    self.assertFalse((ws / path).exists(), path)
                self.assertNotIn("AUTO_SKILLS.md", started["page"], "the manifest: printed, where no older file is kept")
                self.assertFalse((ws / "plan/SESSION_MANIFEST.md").exists())

    def test_start_prunes_retired_meta_keys(self) -> None:
        import json

        from session_lifecycle import RETIRED_META_KEYS, session_start

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            meta_dir = ws / ".loop"
            meta_dir.mkdir()
            (meta_dir / "session.json").write_text(
                json.dumps({"role": None, "sub_products": 0, "last_closeout": "x"}),
                encoding="utf-8",
            )
            session_start(ws, command="/plan-loop", tool="test", text="")
            meta = json.loads((meta_dir / "session.json").read_text(encoding="utf-8"))
            for dead in RETIRED_META_KEYS:
                self.assertNotIn(dead, meta)

    def test_start_removes_stale_auto_files_without_signals(self) -> None:
        from session_lifecycle import session_start

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "plan").mkdir()
            stale = ws / "plan" / "AUTO_SKILLS.md"
            from frontend_skill_router import run_router
            run_router(ws, extra="scroll animation with parallax", write=True)
            self.assertTrue(stale.is_file())
            session_start(ws, command="/plan-loop", tool="test", text="")
            self.assertFalse(stale.exists())

    def test_session_log_keeps_a_bounded_tail(self) -> None:
        import workspace_utils as wu

        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            (ws / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")  # a workspace from before the one record
            old_max, wu.SESSION_LOG_MAX_LINES = wu.SESSION_LOG_MAX_LINES, 10
            try:
                for i in range(8):
                    wu.append_session_log(ws, f"t{i}", [f"line{i}"])
            finally:
                wu.SESSION_LOG_MAX_LINES = old_max
            kept = (ws / ".ai" / "SESSION_LOG.md").read_text(encoding="utf-8").splitlines()
            self.assertLessEqual(len(kept), 10)
            self.assertIn("line7", "\n".join(kept))


if __name__ == "__main__":
    unittest.main()
