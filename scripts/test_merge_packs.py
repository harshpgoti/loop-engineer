#!/usr/bin/env python3
"""Tests for merge_packs - the one module here that deletes files.

Every test asks the same question in a different shape: after the fold, is the text
still reachable? A merge that loses a paragraph is worse than no merge at all, and the
two bugs this module actually shipped (dropping per-file preambles, then dropping pack
preambles - 130 paragraphs) were both invisible to a file count.
"""

from __future__ import annotations

import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import merge_packs as M


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


class PackMergeTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def scope(self, slug="alpha") -> Path:
        return self.ws / "plan" / "products" / slug

    def test_leading_metadata_is_not_lost_in_a_merge(self):
        pack = self.ws / "plan/steps/01-core"
        write(pack / "overview.md", "Keep blocked until review.\n\n# Overview\n\nIntro\n")
        write(pack / "prd.md", "---\napproval: required\n---\n# PRD\n\nRequirements\n")
        self.assertEqual(M.merge_all(self.ws), [])
        self.assertTrue((pack / "prd.md").is_file())
        doc, _ = M.merge_pack(pack, M.STEP_ORDER)
        self.assertIn("Keep blocked until review.", doc)
        self.assertIn("approval: required", doc)

    def test_folded_features_remain_listed_and_keep_their_ids(self):
        from feature_paths import list_features, next_feature_id, set_active_feature

        features = self.ws / "plan/features"
        for name in ("001-legacy", "007-closed"):
            write(features / name / "spec.md", "# Spec\n\nRequirements\n")
            write(features / name / "tasks.md", "# Tasks\n\nPending\n")
        set_active_feature(self.ws, "plan/features/001-legacy", "Legacy", "001")
        (features / "003-new/contracts").mkdir(parents=True)
        write(features / "003-new.md", "# Feature\n\n## Spec\n\nScope\n")
        write(features / "README.md", "Index")
        write(features / "999-ignore.txt", "Noise")
        self.assertEqual(len(M.merge_all(self.ws)), 1)
        self.assertEqual(next_feature_id(self.ws), "008")
        rows = list_features(self.ws)
        self.assertEqual([r["name"] for r in rows], ["001-legacy", "003-new", "007-closed"])
        self.assertEqual([r["active"] for r in rows], [True, False, False])
        self.assertTrue(all(r["has_spec"] and (self.ws / r["path"]).exists() for r in rows))
        self.assertEqual([r["has_tasks"] for r in rows], [True, False, True])

    def test_distinct_headings_and_constraints_survive_in_packs_and_scopes(self):
        step = self.ws / "plan/steps/01-core"
        for folder in (step, self.scope()):
            write(folder / "overview.md", "# Restricted - No public launch\n\n**Updated:** 2026-01-01\n")
            write(folder / "risks.md", "# Keep audit history for seven years\n\n**Updated:** 2026-02-01\n- Do not erase.\n")
        self.assertEqual(len(M.merge_all(self.ws)), 2)
        for target in (step.with_suffix(".md"), self.scope() / "overview.md"):
            doc = target.read_text(encoding="utf-8")
            self.assertIn("Restricted - No public launch", doc)
            self.assertIn("Keep audit history for seven years", doc)
            self.assertIn("- Do not erase.", doc)
            self.assertIn("2026-02-01", doc)
            self.assertIn("2026-01-01", doc)

    def test_migration_verifies_one_byte_exact_archive_and_never_repeats(self):
        scope = self.scope()
        step = self.ws / "plan" / "steps" / "01-core"
        feature = scope / "features" / "002-next"
        write(scope.parent / "README.md", "product list")
        originals = {}
        for folder, names in ((scope, ("overview", "prd")), (step, ("overview", "architecture")),
                              (feature, ("spec", "tasks"))):
            for name in names:
                path = write(folder / f"{name}.md", "")
                data = f"# {name}\r\n\r\nContent with café and LF.\n".encode()
                path.write_bytes(data)
                originals[path.relative_to(self.ws).as_posix()] = data
        backups = self.ws / M.BACKUP_DIR
        self.assertEqual(len(M.merge_all(self.ws, apply=False)), 3)
        self.assertFalse(backups.exists())
        self.assertEqual(len(M.merge_all(self.ws)), 3)
        self.assertTrue(step.with_suffix(".md").is_file())
        self.assertTrue(feature.with_suffix(".md").is_file())
        self.assertEqual(M.merge_all(self.ws), [])
        self.assertEqual(list(backups.rglob("*.md")), [])
        archive, = backups.iterdir()
        with zipfile.ZipFile(archive) as saved:
            self.assertEqual({name: saved.read(name) for name in saved.namelist()}, originals)

    def test_archive_failure_leaves_all_originals_in_place(self):
        pack = self.scope() / "steps" / "01-core"
        paths = [write(pack / name, "# Test\n\nContent\n") for name in ("overview.md", "prd.md")]
        with mock.patch.object(zipfile.ZipFile, "read", return_value=b"corrupt"), self.assertRaises(OSError):
            M.merge_all(self.ws)
        self.assertTrue(all(p.is_file() for p in paths))
        self.assertFalse(pack.with_suffix(".md").exists())
        self.assertFalse(list((self.ws / M.BACKUP_DIR).glob("*.zip")))

    def test_publish_failure_preserves_scope_overview_and_siblings(self):
        overview = write(self.scope() / "overview.md", "Original")
        sibling = write(self.scope() / "risks.md", "Blocked")
        with mock.patch("os.replace", side_effect=OSError("write failed")), self.assertRaises(OSError):
            M.merge_all(self.ws)
        self.assertEqual(overview.read_bytes(), b"Original")
        self.assertEqual(sibling.read_bytes(), b"Blocked")
        self.assertEqual(set(self.scope().iterdir()), {overview, sibling})

    def test_change_during_publication_is_never_unlinked(self):
        overview = write(self.scope() / "overview.md", "Original")
        sibling = write(self.scope() / "risks.md", "Blocked")
        replace = os.replace

        def concurrent_change(src, dst):
            replace(src, dst)
            if Path(dst) == overview:
                sibling.write_bytes(b"New constraint")

        with mock.patch("os.replace", side_effect=concurrent_change), self.assertRaises(OSError):
            M.merge_all(self.ws)
        self.assertEqual(sibling.read_bytes(), b"New constraint")

    def test_automatic_migration_skips_ambiguous_packs_and_active_features(self):
        from feature_paths import set_active_feature

        plan = self.ws / "plan"
        for name in ("01-mixed", "02-attached", "03-existing", "04-draft", "05-nested", "2026-notes"):
            pack = plan / "steps" / name
            write(pack / "overview.md", "# Overview\n")
            if name != "04-draft":
                write(pack / "risks.md", "# Risks\n")
        write(plan / "steps/01-mixed/notes.md", "unrelated")
        write(plan / "steps/02-attached/data.bin", "attachment")
        write(plan / "steps/03-existing.md", "already authored")
        write(plan / "steps/05-nested/contracts/api.md", "contract")
        write(plan / "steps/06-binary/overview.md", "overview")
        write(plan / "steps/06-binary/prd.md", "").write_bytes(b"\xff\x00")
        write(plan / "archive/steps/08-archived/overview.md", "old")
        write(plan / "archive/steps/08-archived/prd.md", "old")
        write(plan / "features/001-live/spec.md", "draft")
        write(plan / "features/001-live/tasks.md", "to do")
        set_active_feature(self.ws, "plan/features/001-live", "Live", "001")
        write(plan / "reference.md", "reference")
        write(plan / "reference/01-draft.md", "working draft")
        write(self.scope() / "step_02_intake.md", "draft step")
        write(self.scope() / "steps/02-intake.md", "separate document")
        write(self.scope("mixed") / "overview.md", "overview")
        write(self.scope("mixed") / "architecture.md", "design")
        write(self.scope("mixed") / "other.md", "unrelated")
        before = {p: p.read_bytes() for p in plan.rglob("*") if p.is_file()}
        self.assertEqual(M.merge_all(self.ws), [])
        self.assertEqual(before, {p: p.read_bytes() for p in plan.rglob("*") if p.is_file()})
        self.assertFalse((self.ws / M.BACKUP_DIR).exists())

    def test_linked_pack_and_linked_backup_folder_are_skipped(self):
        def link_dir(link, target):
            link.parent.mkdir(parents=True, exist_ok=True)
            if os.name == "nt":
                import _winapi

                _winapi.CreateJunction(str(target), str(link))
            else:
                link.symlink_to(target, target_is_directory=True)

        outside = self.ws / "outside"
        paths = [write(outside / name, "keep") for name in ("overview.md", "prd.md")]
        link_dir(self.ws / "plan/steps/01-linked", outside)
        self.assertEqual(M.merge_all(self.ws), [])
        write(self.scope() / "overview.md", "# Title")
        write(self.scope() / "prd.md", "# PRD")
        link_dir(self.ws / M.BACKUP_DIR, outside)
        self.assertEqual(M.merge_all(self.ws), [])
        self.assertEqual(set(outside.iterdir()), set(paths))
        self.assertTrue((self.scope() / "prd.md").exists())

    def test_explicit_migration_can_fold_sections_and_stubs_with_backup(self):
        source = write(self.ws / "plan/main_plan.md", "# Main\n\n## Sections held in `main_plan/`\n")
        section = write(self.ws / "plan/main_plan/07-design.md", "# Design\n\nA note\n")
        stub = write(self.scope() / "step_02_intake.md", "# Intake\n\nImportant details\n")
        target = write(self.scope() / "steps/02-intake.md", "# Intake\n\n## Overview\n\nOriginal\n")
        original = {p.relative_to(self.ws).as_posix(): p.read_bytes() for p in (source, section, stub, target)}
        self.assertEqual(len(M.merge_all(self.ws, apply=False, explicit=True)), 2)
        self.assertFalse((self.ws / M.BACKUP_DIR).exists())
        self.assertEqual(len(M.merge_all(self.ws, explicit=True)), 2)
        self.assertIn("Important details", target.read_text(encoding="utf-8"))
        self.assertIn("A note", source.read_text(encoding="utf-8"))
        archive, = (self.ws / M.BACKUP_DIR).iterdir()
        with zipfile.ZipFile(archive) as saved:
            self.assertEqual({name: saved.read(name) for name in saved.namelist()}, original)

    # --- losslessness -----------------------------------------------------------

    def test_every_preamble_survives_the_merge(self):
        """The bug that lost 130 paragraphs: preambles are content, not a shared header."""
        pack = self.scope() / "steps" / "01-thing"
        write(pack / "overview.md", "# Overview - Step 01\n\nOverview preamble.\n\n## O\n\nbody o\n")
        write(pack / "prd.md", "# PRD - Step 01\n\nPRD preamble names FR-1.\n\n## R\n\nbody r\n")
        write(pack / "risks.md", "# Risks - Step 01\n\nRisks preamble names the gate.\n\n## K\n\nbody k\n")

        doc, used = M.merge_pack(pack, M.STEP_ORDER)
        for fragment in ("Overview preamble.", "PRD preamble names FR-1.",
                         "Risks preamble names the gate.", "body o", "body r", "body k"):
            self.assertIn(fragment, doc)
        self.assertEqual(used, ["overview", "prd", "risks"])

    def test_headings_are_demoted_so_sections_nest(self):
        pack = self.scope() / "steps" / "01-thing"
        write(pack / "overview.md", "# T\n\n## Inner\n\nx\n")
        write(pack / "prd.md", "# T\n\n## Other\n\ny\n")
        doc, _ = M.merge_pack(pack, M.STEP_ORDER)
        self.assertIn("### Inner", doc)
        self.assertIn("## Overview", doc)

    def test_unknown_files_in_a_pack_are_carried_not_dropped(self):
        pack = self.scope() / "steps" / "01-thing"
        write(pack / "overview.md", "# T\n\n## O\n\na\n")
        write(pack / "surprise.md", "# S\n\n## S\n\nunexpected but real\n")
        doc, _ = M.merge_pack(pack, M.STEP_ORDER)
        self.assertIn("unexpected but real", doc)

    # --- single-file packs ------------------------------------------------------

    def test_single_file_pack_still_flattens(self):
        """`steps/03-x/overview.md` is a directory to reach one paragraph."""
        pack = self.scope() / "steps" / "03-x"
        write(pack / "overview.md", "# Step 03\n\nlone paragraph\n")
        merged = M.merge_pack(pack, M.STEP_ORDER)
        self.assertIsNotNone(merged)
        self.assertIn("lone paragraph", merged[0])

    def test_empty_folder_merges_to_nothing(self):
        pack = self.scope() / "steps" / "04-empty"
        pack.mkdir(parents=True)
        self.assertIsNone(M.merge_pack(pack, M.STEP_ORDER))

    # --- scope packs ------------------------------------------------------------

    def test_scope_merge_leaves_state_files_alone(self):
        """TASKS.yml is machine-parsed and HANDOFF.md is a ledger with its own writer."""
        s = self.scope()
        write(s / "overview.md", "# Alpha\n\n## O\n\nover\n")
        write(s / "prd.md", "# PRD\n\n## R\n\nreq\n")
        write(s / "TASKS.yml", "tasks: []\n")
        write(s / "HANDOFF.md", "# Handoff\n\nledger entry\n")
        write(s / "CURRENT_STATE.md", "# State\n\nstate\n")

        M.merge_all(self.ws, apply=True)
        self.assertTrue((s / "TASKS.yml").is_file())
        self.assertTrue((s / "HANDOFF.md").is_file())
        self.assertTrue((s / "CURRENT_STATE.md").is_file())
        self.assertFalse((s / "prd.md").is_file())
        self.assertIn("req", (s / "overview.md").read_text(encoding="utf-8"))

    def test_scope_merge_keeps_the_overview_filename(self):
        """Every existing reference to overview.md has to keep resolving."""
        s = self.scope()
        write(s / "overview.md", "# Alpha\n\n## O\n\nover\n")
        write(s / "architecture.md", "# Arch\n\n## A\n\narch\n")
        M.merge_all(self.ws, apply=True)
        self.assertTrue((s / "overview.md").is_file())

    # --- step stubs -------------------------------------------------------------

    def test_stub_is_folded_into_its_target_not_deleted(self):
        """No stub sentence appears in its target, so dropping one loses content."""
        s = self.scope()
        write(s / "steps" / "02-intake.md", "# Internal Step 02\n\n**Updated:** 2026-01-01\n\n## Overview\n\nbody\n")
        write(s / "step_02_intake.md", "# Step 02 - Intake\n\n**Type:** agent\n\nOnly-here framing sentence.\n")

        M.fold_step_stubs(self.ws, apply=True)
        target = (s / "steps" / "02-intake.md").read_text(encoding="utf-8")
        self.assertFalse((s / "step_02_intake.md").exists())
        self.assertIn("Only-here framing sentence.", target)
        self.assertIn("**Type:** agent", target)
        self.assertIn("body", target)

    def test_stub_with_no_target_is_promoted_whole(self):
        s = self.scope()
        write(s / "step_01_orphan.md", "# Step 01\n\nreal content, no pack\n")
        actions = M.fold_step_stubs(self.ws, apply=True)
        promoted = s / "steps" / "01-orphan.md"
        self.assertTrue(promoted.is_file())
        self.assertIn("real content, no pack", promoted.read_text(encoding="utf-8"))
        self.assertEqual(actions[0]["action"], "promoted")

    def test_folding_twice_does_not_duplicate_the_brief(self):
        """Session-start runs this every time; it has to be a no-op after the first."""
        s = self.scope()
        write(s / "steps" / "02-intake.md", "# Step 02\n\n## Overview\n\nbody\n")
        write(s / "step_02_intake.md", "# Step 02\n\nframing\n")
        M.fold_step_stubs(self.ws, apply=True)
        first = (s / "steps" / "02-intake.md").read_text(encoding="utf-8")
        M.fold_step_stubs(self.ws, apply=True)
        self.assertEqual(first, (s / "steps" / "02-intake.md").read_text(encoding="utf-8"))
        self.assertEqual(first.count("framing"), 1)

    def test_top_level_step_files_are_not_touched(self):
        """`plan/step_12_*.md` are map rows, not stubs - a different layer entirely."""
        write(self.ws / "plan" / "step_12_evidence.md", "# Step 12\n\nmap row\n")
        M.fold_step_stubs(self.ws, apply=True)
        self.assertTrue((self.ws / "plan" / "step_12_evidence.md").is_file())

    # --- section folds ----------------------------------------------------------

    def test_numbered_sections_fold_back_into_their_parent(self):
        write(self.ws / "plan" / "main_plan.md", "# Main\n\nlead\n\n## Sections held in `main_plan/`\n\n- 7. Arch\n")
        write(self.ws / "plan" / "main_plan" / "07-architecture.md", "# 7. Architecture\n\narch text\n")
        write(self.ws / "plan" / "main_plan" / "08-deploy.md", "# 8. Deployment\n\ndeploy text\n")

        M.fold_sections(self.ws, apply=True)
        doc = (self.ws / "plan" / "main_plan.md").read_text(encoding="utf-8")
        self.assertFalse((self.ws / "plan" / "main_plan").exists())
        self.assertIn("arch text", doc)
        self.assertIn("deploy text", doc)
        self.assertIn("lead", doc)
        self.assertNotIn("Sections held in", doc)
        self.assertLess(doc.index("arch text"), doc.index("deploy text"))

    def test_a_real_subtree_is_not_mistaken_for_a_split_document(self):
        """`products/` sits next to no parent file, but a folder with non-section
        content must survive even when one does."""
        write(self.ws / "plan" / "things.md", "# Things\n\nlead\n")
        write(self.ws / "plan" / "things" / "01-part.md", "# 1. Part\n\np\n")
        write(self.ws / "plan" / "things" / "notes.md", "# Notes\n\nnot a section\n")
        M.fold_sections(self.ws, apply=True)
        self.assertTrue((self.ws / "plan" / "things" / "notes.md").is_file())


if __name__ == "__main__":
    unittest.main()
