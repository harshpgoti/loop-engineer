"""A pack reads the same whether it is a folder or one document."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pack_doc  # noqa: E402


class BothShapes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _folder(self) -> Path:
        root = self.ws / "features" / "002-voice"
        root.mkdir(parents=True)
        (root / "spec.md").write_text("# Spec\n\nThe voice channel accepts inbound calls.\n", encoding="utf-8")
        (root / "tasks.md").write_text("# Tasks\n\n- [ ] TASK-1 wire the bridge\n", encoding="utf-8")
        return root

    def _merged(self) -> Path:
        root = self.ws / "features" / "002-voice"
        root.parent.mkdir(parents=True, exist_ok=True)
        pack_doc.doc_path(root).write_text(
            "# 002 Voice\n\n**Updated:** 2026-01-01\n\n"
            "## Spec\n\nThe voice channel accepts inbound calls.\n\n"
            "## Tasks\n\n- [ ] TASK-1 wire the bridge\n",
            encoding="utf-8",
        )
        return root

    def test_a_legacy_folder_still_reads(self):
        root = self._folder()
        self.assertIn("inbound calls", pack_doc.read_section(root, "Spec", "spec.md"))

    def test_a_merged_document_reads_the_same(self):
        root = self._merged()
        self.assertIn("inbound calls", pack_doc.read_section(root, "Spec", "spec.md"))

    def test_both_shapes_agree(self):
        """Callers must not be able to tell which shape they are on."""
        merged = self._merged()
        from_merged = pack_doc.read_section(merged, "Tasks", "tasks.md")
        pack_doc.doc_path(merged).unlink()
        folder = self._folder()
        from_folder = pack_doc.read_section(folder, "Tasks", "tasks.md")
        self.assertIn("TASK-1 wire the bridge", from_merged)
        self.assertIn("TASK-1 wire the bridge", from_folder)

    def test_a_section_stops_at_the_next_heading(self):
        root = self._merged()
        spec = pack_doc.read_section(root, "Spec", "spec.md")
        self.assertNotIn("TASK-1", spec, "a section must not bleed into the next")

    def test_a_missing_section_is_empty_not_an_error(self):
        self.assertEqual("", pack_doc.read_section(self._merged(), "Research", "research.md"))

    def test_an_empty_section_does_not_count_as_present(self):
        """The folder shape let an empty scaffold file stand in for content."""
        root = self.ws / "features" / "003-empty"
        root.parent.mkdir(parents=True, exist_ok=True)
        pack_doc.doc_path(root).write_text("# 003\n\n## Spec\n\n## Tasks\n\n- [ ] real\n", encoding="utf-8")
        self.assertFalse(pack_doc.has_section(root, "Spec", "spec.md"))
        self.assertTrue(pack_doc.has_section(root, "Tasks", "tasks.md"))

    def test_is_merged_distinguishes_the_shapes(self):
        self.assertTrue(pack_doc.is_merged(self._merged()))
        pack_doc.doc_path(self.ws / "features" / "002-voice").unlink()
        self.assertFalse(pack_doc.is_merged(self._folder()))

    def test_render_round_trips_through_read(self):
        root = self.ws / "features" / "004-new"
        root.parent.mkdir(parents=True, exist_ok=True)
        doc = pack_doc.render("004 New", "**Updated:** 2026-01-01", pack_doc.FEATURE_SECTIONS,
                              {"spec": "A written spec.", "tasks": "- [ ] TASK-9"})
        pack_doc.doc_path(root).write_text(doc, encoding="utf-8")
        self.assertEqual("A written spec.", pack_doc.read_section(root, "Spec", "spec.md"))
        self.assertIn("TASK-9", pack_doc.read_section(root, "Tasks", "tasks.md"))
        self.assertFalse(pack_doc.has_section(root, "Research", "research.md"),
                         "an unwritten section must not read as present")


if __name__ == "__main__":
    unittest.main()
