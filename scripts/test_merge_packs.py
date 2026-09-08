#!/usr/bin/env python3
"""Tests for merge_packs - the one module here that deletes files.

Every test asks the same question in a different shape: after the fold, is the text
still reachable? A merge that loses a paragraph is worse than no merge at all, and the
two bugs this module actually shipped (dropping per-file preambles, then dropping pack
preambles - 130 paragraphs) were both invisible to a file count.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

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
