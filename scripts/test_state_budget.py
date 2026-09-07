"""A ceiling is only worth having if it cannot lose a fact.

Every test here is a preservation invariant. The module's whole claim is that it
shrinks a file without summarizing it, so the tests that matter are the ones that
prove every byte it removes from a state file is readable somewhere else.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import state_budget as sb  # noqa: E402


def _entry(date: str, body: str = "Something happened.") -> str:
    return f"## New {date} (/plan-loop) - a change landed\n\n{body}\n"


def _handoff(count: int, body_size: int = 200) -> str:
    """Newest-first dated entries, the way every skill in the chain appends."""
    head = "# Handoff - Test Product\n\n"
    entries = [_entry(f"2026-09-{(count - i) % 28 + 1:02d}", "x" * body_size) for i in range(count)]
    return head + "\n".join(entries)


class SplitLedger(unittest.TestCase):
    def test_separates_dated_entries_from_preamble(self):
        head, entries = sb.split_ledger(_handoff(4))
        self.assertIn("# Handoff", head)
        self.assertEqual(len(entries), 4)

    def test_standing_sections_between_entries_do_not_swallow_later_entries(self):
        """The bug that made a 52-entry rotation still measure 57KB.

        Standing sections accumulate *between* dated entries, not above them. If an
        undated heading ends entry parsing, every entry below it becomes
        un-rotatable preamble and the ceiling can never be met.
        """
        text = (
            "# Handoff\n\n"
            + _entry("2026-09-05")
            + "\n## Working rules for this product\n\nNever commit secrets.\n\n"
            + _entry("2026-09-04")
            + _entry("2026-09-03")
        )
        head, entries = sb.split_ledger(text)
        self.assertEqual(len(entries), 3, "entries below a standing section must stay rotatable")
        self.assertIn("Working rules", head)
        self.assertIn("Never commit secrets", head)

    def test_undated_heading_is_standing_and_survives_rotation(self):
        text = "# H\n\n## Next action\n\nShip it.\n\n" + "\n".join(_entry(f"2026-09-{i:02d}") for i in range(1, 20))
        plan = sb.plan_ledger(text, ceiling=1_000)
        self.assertIn("Next action", plan["head"])
        self.assertIn("Ship it", plan["head"])

    def test_date_anywhere_in_heading_marks_an_entry(self):
        """Real handoffs write `## Previous handoff (2026-08-24)`, not only `## New <date>`."""
        text = "# H\n\n## Previous handoff (2026-08-24)\n\nold news\n"
        _, entries = sb.split_ledger(text)
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["date"], "2026-08-24")


class Preservation(unittest.TestCase):
    """Nothing this module removes from a file may become unreachable."""

    def test_every_removed_entry_is_written_to_the_sink(self):
        plan = sb.plan_ledger(_handoff(30), ceiling=2_000)
        removed = {e["text"] for e in plan["move"]}
        written = {e["text"] for e in plan["sink_writes"]}
        self.assertTrue(removed <= written, "a rotated entry must be in sink_writes")

    def test_a_trimmed_entry_is_also_written_to_the_sink_in_full(self):
        """Trimming is the one path that could silently lose text. It must not."""
        text = "# H\n\n" + _entry("2026-09-05", "y" * 9_000)
        plan = sb.plan_ledger(text, ceiling=50_000, entry_max=500)
        self.assertEqual(plan["trimmed"], 1)
        self.assertEqual(len(plan["move"]), 0, "the entry stays inline, trimmed")
        full = "".join(e["text"] for e in plan["sink_writes"])
        self.assertIn("y" * 9_000, full, "the full body must reach the sink verbatim")

    def test_no_entry_body_is_rewritten(self):
        """Kept-and-untrimmed entries are byte-identical. This module never edits prose."""
        text = _handoff(3, body_size=50)
        plan = sb.plan_ledger(text, ceiling=100_000)
        for entry in plan["keep"]:
            self.assertEqual(entry["inline"], entry["text"])


class Ceilings(unittest.TestCase):
    def test_rotation_brings_a_ledger_under_its_ceiling(self):
        text = _handoff(60, body_size=400)
        ceiling = 4_000
        plan = sb.plan_ledger(text, ceiling=ceiling)
        rebuilt = plan["head"] + "".join(e["inline"] for e in plan["keep"])
        self.assertLessEqual(len(rebuilt), ceiling + sb.LEDGER_ENTRY_MAX * sb.LEDGER_KEEP_MIN)
        self.assertTrue(plan["move"])

    def test_keep_min_wins_over_the_ceiling(self):
        """A handoff that shows nothing recent has failed, however small it is."""
        plan = sb.plan_ledger(_handoff(10, body_size=5_000), ceiling=10)
        self.assertEqual(len(plan["keep"]), sb.LEDGER_KEEP_MIN)

    def test_newest_entries_are_the_ones_kept(self):
        text = "# H\n\n" + _entry("2026-09-09", "newest") + _entry("2026-09-01", "oldest")
        plan = sb.plan_ledger(text, ceiling=10, keep_min=1)
        self.assertEqual(plan["keep"][0]["date"], "2026-09-09")
        self.assertEqual(plan["move"][0]["date"], "2026-09-01")

    def test_a_file_already_inside_its_ceiling_is_left_alone(self):
        plan = sb.plan_ledger(_handoff(2, body_size=50), ceiling=100_000)
        self.assertEqual(plan["move"], [])
        self.assertEqual(plan["trimmed"], 0)


class TrimEntry(unittest.TestCase):
    def test_heading_is_never_cut(self):
        entry = {"lines": ["## New 2026-09-05 - a long heading that matters for finding this\n", "body " * 500]}
        entry["text"] = "".join(entry["lines"])
        inline, trimmed = sb.trim_entry(entry, max_bytes=200)
        self.assertTrue(trimmed)
        self.assertIn("a long heading that matters", inline)

    def test_cut_lands_on_a_boundary_not_mid_word(self):
        entry = {"lines": ["## 2026-09-05\n", "First sentence here. Second sentence here. " * 100]}
        entry["text"] = "".join(entry["lines"])
        inline, _ = sb.trim_entry(entry, max_bytes=300)
        self.assertTrue(inline.rstrip().endswith("[...]"))
        self.assertNotIn("Firs\n", inline)

    def test_marks_the_cut_so_a_reader_knows_to_look(self):
        entry = {"lines": ["## 2026-09-05\n", "z" * 5_000]}
        entry["text"] = "".join(entry["lines"])
        inline, _ = sb.trim_entry(entry, max_bytes=300)
        self.assertIn("[...]", inline)


class EnforceOnDisk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def _spec(self, ceiling: int) -> dict:
        return {"bytes": ceiling, "shape": "ledger", "sink": "plan/archive/HANDOFF_LOG.md", "why": "test"}

    def test_dry_run_writes_nothing(self):
        path = self.ws / "HANDOFF.md"
        original = _handoff(40, body_size=500)
        path.write_text(original, encoding="utf-8")
        sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(2_000), apply=False)
        self.assertEqual(path.read_text(encoding="utf-8"), original)
        self.assertFalse((self.ws / "plan" / "archive").exists())

    def test_apply_shrinks_the_file_and_fills_the_sink(self):
        path = self.ws / "HANDOFF.md"
        path.write_text(_handoff(40, body_size=500), encoding="utf-8")
        before = path.stat().st_size
        result = sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(2_000), apply=True)
        self.assertEqual(result["action"], "rotate")
        self.assertLess(path.stat().st_size, before)
        sink = self.ws / "plan" / "archive" / "HANDOFF_LOG.md"
        self.assertTrue(sink.is_file())
        self.assertGreater(sink.stat().st_size, 0)

    def test_apply_backs_up_before_rewriting(self):
        path = self.ws / "HANDOFF.md"
        original = _handoff(40, body_size=500)
        path.write_text(original, encoding="utf-8")
        result = sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(2_000), apply=True)
        backup = self.ws / result["backup"]
        self.assertTrue(backup.is_file())
        self.assertEqual(backup.read_text(encoding="utf-8"), original, "backup must be the pre-run file")

    def test_rotation_leaves_a_pointer_to_the_sink(self):
        path = self.ws / "HANDOFF.md"
        path.write_text(_handoff(40, body_size=500), encoding="utf-8")
        sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(2_000), apply=True)
        text = path.read_text(encoding="utf-8")
        self.assertIn("plan/archive/HANDOFF_LOG.md", text, "a short handoff must say why it is short")

    def test_second_run_is_idempotent(self):
        """Enforcement runs at closeout. Running it twice must not churn the file."""
        path = self.ws / "HANDOFF.md"
        path.write_text(_handoff(40, body_size=500), encoding="utf-8")
        sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(20_000), apply=True)
        first = path.read_text(encoding="utf-8")
        sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(20_000), apply=True)
        self.assertEqual(path.read_text(encoding="utf-8"), first)

    def test_absent_file_is_reported_not_crashed(self):
        result = sb.enforce_ledger(self.ws, "HANDOFF.md", self._spec(1_000), apply=True)
        self.assertEqual(result["action"], "absent")


class Measure(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_states_track_the_ceiling(self):
        (self.ws / "memories").mkdir()
        (self.ws / "memories" / "SOUL.md").write_text("x" * 100, encoding="utf-8")
        (self.ws / "HANDOFF.md").write_text("x" * 999_999, encoding="utf-8")
        rows = {r["file"]: r for r in sb.measure(self.ws)}
        self.assertEqual(rows["memories/SOUL.md"]["state"], "ok")
        self.assertEqual(rows["HANDOFF.md"]["state"], "over")
        self.assertEqual(rows["DECISIONS.md"]["state"], "absent", "a missing file is a finding, not a pass")

    def test_near_fires_before_the_wall(self):
        (self.ws / "CONTEXT.md").write_text("x" * int(8_000 * 0.9), encoding="utf-8")
        rows = {r["file"]: r for r in sb.measure(self.ws)}
        self.assertEqual(rows["CONTEXT.md"]["state"], "near")

    def test_core_boot_cost_counts_only_the_core_read_order(self):
        (self.ws / "CONTEXT.md").write_text("x" * 1_000, encoding="utf-8")
        (self.ws / "DECISIONS.md").write_text("x" * 500_000, encoding="utf-8")
        actual, budget = sb.core_boot_cost(self.ws)
        self.assertEqual(actual, 1_000, "DECISIONS is on-demand and must not inflate boot cost")
        self.assertGreater(budget, 0)

    def test_every_ceiling_declares_why_it_exists(self):
        """No voodoo constants: a ceiling nobody can justify gets raised on the first complaint."""
        for rel, spec in sb.CEILINGS.items():
            self.assertTrue(spec.get("why"), f"{rel} has no stated reason")
            self.assertIn(spec["shape"], ("ledger", "bullets", "entries", "flat"))
            if spec["shape"] in sb.SPLITTERS:
                self.assertIn("sink", spec, f"{rel} rotates but declares no sink")


if __name__ == "__main__":
    unittest.main()


class BulletShape(unittest.TestCase):
    """`memories/MEMORY.md` grows as dated bullets, not `##` sections."""

    def _memory(self, count: int, body: int = 300) -> str:
        head = "# Memory\n\n> Warning kept by the user.\n\n## Recent\n\n"
        items = [f"- **2026-09-{(count - i) % 28 + 1:02d} something happened**\n  {'d' * body}\n" for i in range(count)]
        return head + "".join(items)

    def test_top_level_bullets_are_entries(self):
        head, entries = sb.split_bullets(self._memory(5))
        self.assertEqual(len(entries), 5)
        self.assertIn("## Recent", head)

    def test_continuation_lines_stay_with_their_bullet(self):
        text = "# M\n\n## Recent\n\n- **2026-09-05 x**\n  continued line\n  another\n"
        _, entries = sb.split_bullets(text)
        self.assertEqual(len(entries), 1)
        self.assertIn("continued line", entries[0]["text"])
        self.assertIn("another", entries[0]["text"])

    def test_a_heading_ends_the_bullet_run_and_joins_the_head(self):
        """A hand-written section below the bullets must never rotate."""
        text = "# M\n\n## Recent\n\n- **2026-09-05 x**\n\n## Standing rules\n\nNever delete this.\n"
        head, entries = sb.split_bullets(text)
        self.assertEqual(len(entries), 1)
        self.assertIn("Never delete this", head)

    def test_the_user_s_own_warning_block_is_never_rotated(self):
        text = self._memory(40)
        plan = sb.plan_ledger(text, ceiling=2_200, shape="bullets")
        self.assertIn("Warning kept by the user", plan["head"])

    def test_rotation_preserves_every_bullet(self):
        text = self._memory(40)
        plan = sb.plan_ledger(text, ceiling=2_200, shape="bullets")
        reachable = "".join(e["inline"] for e in plan["keep"]) + "".join(e["text"] for e in plan["sink_writes"])
        for entry in sb.split_bullets(text)[1]:
            self.assertIn(entry["text"].split("\n")[0], reachable)

    def test_end_to_end_shrinks_memory_without_losing_a_bullet(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        ws = Path(tmp.name)
        (ws / "memories").mkdir()
        original = self._memory(40)
        (ws / "memories" / "MEMORY.md").write_text(original, encoding="utf-8")
        spec = sb.CEILINGS["memories/MEMORY.md"]
        result = sb.enforce_ledger(ws, "memories/MEMORY.md", spec, apply=True)
        self.assertEqual(result["action"], "rotate")
        now = (ws / "memories" / "MEMORY.md").read_text(encoding="utf-8")
        sink = (ws / spec["sink"]).read_text(encoding="utf-8")
        self.assertLess(len(now), len(original))
        for line in original.splitlines():
            if line.startswith("- **"):
                self.assertTrue(line in now or line in sink, f"lost bullet: {line[:40]}")


class Sprawl(unittest.TestCase):
    """The count budget. Reference is the signal; age only describes a finding."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        (self.ws / "plan").mkdir()
        self.addCleanup(self.tmp.cleanup)

    def _write(self, rel: str, text: str = "x\n", age_days: int = 0):
        p = self.ws / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        if age_days:
            import os, time
            t = time.time() - age_days * 86_400
            os.utime(p, (t, t))
        return p

    def test_a_referenced_file_is_never_reported_however_old(self):
        """Quiet is not abandoned.

        Fourteen `plan/*.md` files on the real workspace were untouched for over a
        week and every one was live - HANDOFF told the reader to open one before
        touching row 12. Reporting on age alone would have proposed retiring them.
        """
        self._write("plan/main_plan.md", "See `plan/LIMITS.md` before row 12.\n")
        self._write("plan/LIMITS.md", "limits\n", age_days=90)
        self.assertEqual([], sb.sprawl(self.ws))

    def test_an_unreferenced_old_file_is_abandoned(self):
        self._write("plan/main_plan.md", "# Plan\n")
        self._write("plan/AUDIT_2026-01-01.md", "one-shot report\n", age_days=40)
        rows = sb.sprawl(self.ws)
        self.assertEqual(1, len(rows))
        self.assertEqual("abandoned", rows[0]["verdict"])

    def test_an_unreferenced_new_file_is_only_unlinked(self):
        """Written this session and not wired up yet is a normal mid-session state."""
        self._write("plan/main_plan.md", "# Plan\n")
        self._write("plan/FRESH.md", "just written\n")
        self.assertEqual("unlinked", sb.sprawl(self.ws)[0]["verdict"])

    def test_a_reference_that_survives_only_in_the_archive_does_not_keep_a_file_live(self):
        self._write("plan/main_plan.md", "# Plan\n")
        self._write("plan/archive/OLD_LOG.md", "mentions `plan/GONE.md`\n")
        self._write("plan/GONE.md", "nothing live points here\n", age_days=30)
        self.assertEqual(["plan/GONE.md"], [r["file"] for r in sb.sprawl(self.ws)])

    def test_loop_owned_and_step_files_are_exempt(self):
        """A generated view is allowed to sit untouched; being quiet is its job."""
        self._write("plan/main_plan.md", "# Plan\n")
        for name in ("PROD-GAP.md", "RETIRED.md", "step_07_thing.md", "AUTO_SKILLS.md"):
            self._write(f"plan/{name}", "generated\n", age_days=60)
        self.assertEqual([], sb.sprawl(self.ws))

    def test_nested_scope_packs_are_not_sprawl(self):
        """`plan/products/<slug>/` is structure, not loose reports."""
        self._write("plan/main_plan.md", "# Plan\n")
        self._write("plan/products/auth/overview.md", "scope pack\n", age_days=60)
        self.assertEqual([], sb.sprawl(self.ws))

    def test_report_never_deletes(self):
        self._write("plan/main_plan.md", "# Plan\n")
        orphan = self._write("plan/ORPHAN.md", "keep me\n", age_days=99)
        sb.sprawl(self.ws)
        sb.render_report(self.ws)
        self.assertTrue(orphan.is_file(), "sprawl reports; it must never remove a document")


class PlanSplit(unittest.TestCase):
    """Progressive disclosure for the one boot file that cannot rotate."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)
        (self.ws / "plan").mkdir()
        self.addCleanup(self.tmp.cleanup)

    def _plan(self, sections: int, body: int = 5_000) -> str:
        out = ["# Main Plan - Test\n", "\n", "Preamble line.\n", "\n"]
        for i in range(1, sections + 1):
            out.append(f"## {i}. Section number {i}\n\n{'s' * body}\n\n")
        return "".join(out)

    def test_front_sections_are_the_ones_kept(self):
        """Order is meaning in a plan: the summary is at the top, reference behind it."""
        plan = sb.plan_split(self._plan(8), ceiling=12_000)
        self.assertEqual("1. Section number 1", plan["keep"][0]["title"])
        self.assertTrue(plan["move"])
        self.assertGreater(int(plan["move"][0]["title"].split(".")[0]), 1)

    def test_the_opening_section_survives_any_ceiling(self):
        """A plan whose opening is behind a link is a table of contents, not a plan."""
        plan = sb.plan_split(self._plan(5, body=50_000), ceiling=10)
        self.assertEqual(1, len(plan["keep"]))

    def test_no_section_body_is_rewritten(self):
        plan = sb.plan_split(self._plan(8), ceiling=12_000)
        for section in plan["keep"] + plan["move"]:
            self.assertIn("s" * 5_000, section["text"])

    def test_slug_is_numbered_and_readable(self):
        self.assertEqual("07-architecture", sb._slug("7. Architecture — master-level constraints"))
        self.assertEqual("10-success-measures", sb._slug("10. Success measures for the next 90 days"))
        self.assertEqual("08-deployment-infrastructure", sb._slug("8. Deployment & Infrastructure"))

    def test_dry_run_writes_nothing(self):
        path = self.ws / "plan" / "main_plan.md"
        original = self._plan(8)
        path.write_text(original, encoding="utf-8")
        sb.split_plan_file(self.ws, apply=False)
        self.assertEqual(original, path.read_text(encoding="utf-8"))
        self.assertFalse((self.ws / sb.PLAN_SPLIT_DIR).exists())

    def test_apply_shrinks_the_plan_and_writes_one_file_per_section(self):
        path = self.ws / "plan" / "main_plan.md"
        path.write_text(self._plan(8), encoding="utf-8")
        result = sb.split_plan_file(self.ws, apply=True)
        self.assertEqual("split", result["action"])
        self.assertLess(path.stat().st_size, 8 * 5_000)
        for rel in result["files"]:
            self.assertTrue((self.ws / rel).is_file(), f"missing section file: {rel}")

    def test_every_moved_section_is_recoverable_in_full(self):
        path = self.ws / "plan" / "main_plan.md"
        original = self._plan(8)
        path.write_text(original, encoding="utf-8")
        result = sb.split_plan_file(self.ws, apply=True)
        body = path.read_text(encoding="utf-8") + "".join(
            (self.ws / rel).read_text(encoding="utf-8") for rel in result["files"]
        )
        for i in range(1, 9):
            self.assertIn(f"Section number {i}", body, f"section {i} became unreachable")

    def test_the_front_page_indexes_what_it_moved(self):
        path = self.ws / "plan" / "main_plan.md"
        path.write_text(self._plan(8), encoding="utf-8")
        result = sb.split_plan_file(self.ws, apply=True)
        text = path.read_text(encoding="utf-8")
        for rel in result["files"]:
            self.assertIn(rel, text, "a split plan must say where its sections went")

    def test_a_moved_section_reads_as_a_document_not_a_fragment(self):
        path = self.ws / "plan" / "main_plan.md"
        path.write_text(self._plan(8), encoding="utf-8")
        result = sb.split_plan_file(self.ws, apply=True)
        first = (self.ws / result["files"][0]).read_text(encoding="utf-8")
        self.assertTrue(first.startswith("# "), "the section heading is promoted to a title")
        self.assertIn("plan/main_plan.md", first, "and points back at the plan it came from")

    def test_apply_backs_up_first(self):
        path = self.ws / "plan" / "main_plan.md"
        original = self._plan(8)
        path.write_text(original, encoding="utf-8")
        result = sb.split_plan_file(self.ws, apply=True)
        self.assertEqual(original, (self.ws / result["backup"]).read_text(encoding="utf-8"))

    def test_a_plan_inside_its_ceiling_is_untouched(self):
        path = self.ws / "plan" / "main_plan.md"
        path.write_text(self._plan(2, body=100), encoding="utf-8")
        self.assertEqual("within-ceiling", sb.split_plan_file(self.ws, apply=True)["action"])
