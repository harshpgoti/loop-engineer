"""A record written in its final shape never needs compacting.

These tests are the write-time contract: the claim stays small and inline, the
argument goes to the archive in the same operation, and a record that would not stay
bounded is refused rather than accepted and cleaned up later.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import records  # noqa: E402
import state_archive  # noqa: E402


class WriteShape(unittest.TestCase):
    """The separate files of a workspace from before the one record. `test_record_layout.py` has the record's own."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.ws / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")

    def test_the_claim_is_inline_and_the_argument_is_not(self):
        records.add_decision(
            self.ws, decision_id="D-M-001", title="Use Postgres",
            decision="Postgres is the datastore for every service.",
            detail="x" * 9000,
        )
        inline = (self.ws / "DECISIONS.md").read_text(encoding="utf-8")
        archive = (self.ws / records.DECISIONS_DETAIL).read_text(encoding="utf-8")
        self.assertIn("Postgres is the datastore", inline)
        self.assertNotIn("x" * 9000, inline, "the argument must not land inline")
        self.assertIn("x" * 9000, archive, "and must be in the archive in full")

    def test_an_oversized_claim_is_refused_not_truncated(self):
        """Refusing is the whole point - accepting and compacting later is the old way."""
        with self.assertRaises(records.RecordError) as caught:
            records.add_decision(
                self.ws, decision_id="D-M-002", title="Too long",
                decision="y" * (records.CLAIM_MAX + 1),
            )
        self.assertIn("--detail", str(caught.exception), "the refusal must say where the text belongs")
        self.assertFalse((self.ws / "DECISIONS.md").is_file(), "nothing is written on refusal")

    def test_fields_the_chain_reads_are_written(self):
        """hierarchy_drift reads Decision:, doubts.supersessions reads Supersedes:."""
        records.add_decision(
            self.ws, decision_id="D-M-003", title="Replace the queue",
            decision="SQS replaces the in-process queue.", supersedes="D-M-001",
        )
        t = (self.ws / "DECISIONS.md").read_text(encoding="utf-8")
        self.assertIn("- **Date:**", t)
        self.assertIn("- **Decision:**", t)
        self.assertIn("- **Supersedes:** D-M-001", t)

    def test_evidence_keeps_type_and_confidence_inline(self):
        records.add_evidence(
            self.ws, evidence_id="E-M-010", title="Denial rates",
            finding="Roughly 12% of claims are denied on first submission.",
            source_type="industry report", confidence="medium", detail="z" * 5000,
        )
        t = (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8")
        self.assertIn("- **Type:** industry report", t)
        self.assertIn("- **Confidence:** medium", t)
        self.assertNotIn("z" * 5000, t)

    def test_a_duplicate_id_is_refused(self):
        records.add_decision(self.ws, decision_id="D-M-004", title="One", decision="First.")
        with self.assertRaises(records.RecordError):
            records.add_decision(self.ws, decision_id="D-M-004", title="Two", decision="Second.")

    def test_a_malformed_id_is_refused(self):
        with self.assertRaises(records.RecordError):
            records.add_decision(self.ws, decision_id="decision-7", title="x", decision="y.")


class NothingLeftToCompact(unittest.TestCase):
    """The claim this module makes: write it right and the janitor finds nothing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.ws / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")  # a workspace from before the one record

    def test_a_hundred_written_decisions_stay_under_the_read_ceiling(self):
        for i in range(1, 101):
            records.add_decision(
                self.ws, decision_id=f"D-M-{i:03d}", title=f"Decision {i}",
                decision=f"Decision {i} settles a real question in one paragraph of prose.",
                detail="argument " * 400,
            )
        size = (self.ws / "DECISIONS.md").stat().st_size
        import state_budget
        self.assertLess(size, state_budget.CEILINGS["DECISIONS.md"]["bytes"],
                        "100 well-written decisions must fit the ceiling with no compaction")

    def test_compaction_finds_nothing_to_do(self):
        for i in range(1, 61):
            records.add_decision(
                self.ws, decision_id=f"D-M-{i:03d}", title=f"Decision {i}",
                decision=f"Decision {i} in one paragraph.", detail="argument " * 300,
            )
        report = state_archive.compact_decisions(self.ws)
        self.assertEqual([], report.get("compacted", []),
                         "records written in final shape leave the compactor nothing to move")


if __name__ == "__main__":
    unittest.main()


class NormalizeLegacy(unittest.TestCase):
    """Records written before the writer existed, brought into the same shape."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _legacy(self, n: int = 4) -> str:
        out = ["# Evidence Log\n", "\nSome preamble prose about how this file works.\n"]
        for i in range(1, n + 1):
            out.append(
                f"\n## {chr(64 + i)}. Section grouping {i}\n"
                f"\n### E-M-{i:03d}: Finding number {i}\n"
                f"- **Date:** 2026-01-0{i}\n"
                f"- **Finding:** A short finding stated in one sentence.\n"
                f"- **Type:** report\n"
                f"- **Confidence:** high\n\n"
                f"{'sourcing detail ' * 200}\n"
            )
        return "".join(out)

    def test_lettered_section_headings_survive(self):
        """The bug this guards: non-record `##` headings were parsed, then never written back."""
        (self.ws / "EVIDENCE_LOG.md").write_text(self._legacy(4), encoding="utf-8")
        records.normalize(self.ws, "evidence")
        now = (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8")
        for i in range(1, 5):
            self.assertIn(f"## {chr(64 + i)}. Section grouping {i}", now, "a grouping heading was dropped")
        self.assertIn("Some preamble prose", now, "the preamble was dropped")

    def test_the_claim_stays_and_the_sourcing_moves(self):
        (self.ws / "EVIDENCE_LOG.md").write_text(self._legacy(3), encoding="utf-8")
        records.normalize(self.ws, "evidence")
        now = (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8")
        archive = (self.ws / records.EVIDENCE_DETAIL).read_text(encoding="utf-8")
        self.assertIn("A short finding stated in one sentence.", now)
        self.assertIn("- **Confidence:** high", now)
        self.assertNotIn("sourcing detail " * 50, now)
        self.assertIn("sourcing detail " * 50, archive)

    def test_every_id_stays_inline(self):
        (self.ws / "EVIDENCE_LOG.md").write_text(self._legacy(6), encoding="utf-8")
        records.normalize(self.ws, "evidence")
        now = (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8")
        for i in range(1, 7):
            self.assertIn(f"E-M-{i:03d}", now, "a citation target left the file")

    def test_a_record_with_no_claim_field_is_left_alone(self):
        """Trimming one would leave a heading with nothing under it."""
        text = "# Evidence Log\n\n### E-M-900: Old freeform\n\n" + ("prose " * 400) + "\n"
        (self.ws / "EVIDENCE_LOG.md").write_text(text, encoding="utf-8")
        records.normalize(self.ws, "evidence")
        self.assertEqual(text, (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8"))

    def test_a_short_record_is_left_alone(self):
        text = "# Evidence Log\n\n### E-M-901: Short\n- **Finding:** Already small.\n"
        (self.ws / "EVIDENCE_LOG.md").write_text(text, encoding="utf-8")
        self.assertEqual([], records.normalize(self.ws, "evidence")["normalized"])

    def test_normalize_is_idempotent(self):
        (self.ws / "EVIDENCE_LOG.md").write_text(self._legacy(5), encoding="utf-8")
        records.normalize(self.ws, "evidence")
        once = (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8")
        records.normalize(self.ws, "evidence")
        self.assertEqual(once, (self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8"))

    def test_normalize_all_runs_once_per_shape_version(self):
        """It is a migration, not a per-session sweep."""
        (self.ws / "EVIDENCE_LOG.md").write_text(self._legacy(5), encoding="utf-8")
        first = records.normalize_all(self.ws)
        self.assertTrue(first)
        self.assertTrue((self.ws / records.SHAPE_MARKER).is_file())
        self.assertEqual([], records.normalize_all(self.ws), "a second run must be a no-op")

    def test_nothing_is_unrecoverable(self):
        original = self._legacy(6)
        (self.ws / "EVIDENCE_LOG.md").write_text(original, encoding="utf-8")
        records.normalize(self.ws, "evidence")
        import re as _re
        def n(s): return _re.sub(r"\s+", " ", s).strip()
        hay = n((self.ws / "EVIDENCE_LOG.md").read_text(encoding="utf-8")) + " || " + n(
            (self.ws / records.EVIDENCE_DETAIL).read_text(encoding="utf-8")
        )
        for para in [p for p in original.split("\n\n") if len(n(p).split()) >= 8]:
            self.assertIn(n(para)[:120], hay, f"unrecoverable: {n(para)[:60]}")


class HandoffWriter(unittest.TestCase):
    """The ledger that reached 165KB with no writer at all."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        (self.ws / "HANDOFF.md").write_text(
            "# Handoff\n\n## Working rules\n\nKeep these forever.\n\n"
            + "".join(f"## New 2026-09-0{i} (/plan-loop) - entry {i}\n\n{'z' * 2000}\n\n" for i in range(1, 7)),
            encoding="utf-8",
        )

    def test_an_entry_is_bounded_at_write(self):
        r = records.add_handoff(self.ws, changed="A short statement of what changed.",
                                blocks="Nothing.", next_action="The next step.")
        self.assertLess(r["entry_bytes"], records.HANDOFF_FIELD_MAX * 3)

    def test_the_ledger_shrinks_on_write_not_at_closeout(self):
        before = (self.ws / "HANDOFF.md").stat().st_size
        records.add_handoff(self.ws, changed="Something changed.")
        self.assertLess((self.ws / "HANDOFF.md").stat().st_size, before,
                        "overflow must leave during the write, not wait for a sweep")

    def test_an_oversized_field_is_refused(self):
        with self.assertRaises(records.RecordError) as caught:
            records.add_handoff(self.ws, changed="q" * (records.HANDOFF_FIELD_MAX + 1))
        self.assertIn("belongs in the decision or evidence record", str(caught.exception))

    def test_standing_sections_survive(self):
        records.add_handoff(self.ws, changed="Something changed.")
        self.assertIn("Keep these forever.", (self.ws / "HANDOFF.md").read_text(encoding="utf-8"))

    def test_pushed_entries_are_kept_in_full(self):
        original = (self.ws / "HANDOFF.md").read_text(encoding="utf-8")
        records.add_handoff(self.ws, changed="Something changed.")
        now = (self.ws / "HANDOFF.md").read_text(encoding="utf-8")
        log = (self.ws / records.HANDOFF_LOG).read_text(encoding="utf-8")
        for line in original.splitlines():
            if line.startswith("## New "):
                self.assertTrue(line in now or line in log, f"lost: {line[:40]}")

    def test_repeated_writes_do_not_grow_the_ledger(self):
        """The property that makes closeout rotation unnecessary."""
        for i in range(25):
            records.add_handoff(self.ws, changed=f"Change number {i}.", next_action="Carry on.")
        size = (self.ws / "HANDOFF.md").stat().st_size
        self.assertLess(size, 12_000, f"25 writes left the ledger at {size} bytes")


class MemoryWriter(unittest.TestCase):
    """The last core-read file to get a writer."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        (self.ws / "memories").mkdir()
        (self.ws / "memories" / "MEMORY.md").write_text(
            "# Memory\n\n> A warning the user keeps.\n\n## Recent\n\n"
            + "".join(f"- **2026-09-0{i}** bullet {i} {'z' * 200}\n" for i in range(1, 9)),
            encoding="utf-8",
        )
        self.addCleanup(self.tmp.cleanup)

    def test_a_bullet_is_bounded_at_write(self):
        r = records.add_memory(self.ws, note="A short thing a future session must know.")
        self.assertLess(r["bullet_bytes"], records.MEMORY_BULLET_MAX + 40)

    def test_an_oversized_bullet_is_refused(self):
        with self.assertRaises(records.RecordError) as caught:
            records.add_memory(self.ws, note="q" * (records.MEMORY_BULLET_MAX + 1))
        self.assertIn("decision or evidence record", str(caught.exception))

    def test_the_users_own_sections_survive(self):
        records.add_memory(self.ws, note="Something worth remembering.")
        self.assertIn("A warning the user keeps.",
                      (self.ws / "memories" / "MEMORY.md").read_text(encoding="utf-8"))

    def test_pushed_bullets_are_kept_in_full(self):
        original = (self.ws / "memories" / "MEMORY.md").read_text(encoding="utf-8")
        records.add_memory(self.ws, note="New thing.")
        now = (self.ws / "memories" / "MEMORY.md").read_text(encoding="utf-8")
        log = (self.ws / records.MEMORY_LOG).read_text(encoding="utf-8")
        for line in original.splitlines():
            if line.startswith("- **"):
                self.assertTrue(line in now or line in log, f"lost: {line[:40]}")

    def test_repeated_writes_do_not_grow_the_file(self):
        from memory_paths import MEMORY_CHAR_LIMIT
        for i in range(30):
            records.add_memory(self.ws, note=f"Change number {i} that a later session needs.")
        self.assertLessEqual((self.ws / "memories" / "MEMORY.md").stat().st_size, MEMORY_CHAR_LIMIT)
