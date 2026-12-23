"""`loop migrate workspace`: a workspace with the separate files becomes one record per scope, and reads the same."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import doubts  # noqa: E402
import loop_write as lw  # noqa: E402
import migrate_workspace as mw  # noqa: E402
import task_file as tf  # noqa: E402

TODAY = date(2026, 12, 18)
LONG = "Keep every capture for seven years " + "and say so in the contract " * 30

TASKS = """version: 1
project: Demo
tasks:
- id: TASK-001
  title: Build the capture service
  status: done
  gate: G-BUILD-01
  acceptance:
    - It stores a capture
  detail: |
    A long story about how it was built.
    Second line of the story.
- id: TASK-002
  title: Discount applies to the invoice total
  status: in_progress
  gate: G-BUILD-01
  blocked_by: [DQ-002]
  founder_note_20261209: keep the old price list
  progress: |
    API done.
    UI pending.
  evidence: see the load test
  acceptance:
    - Total shows the discount
# ---- later
- id: TASK-003
  title: Export to CSV
  status: todo
"""
GATES = """gates:
  G-BUILD-01:
    name: Build gate
    status: blocked
    criteria:
      - Tests pass
  G-INIT-01:
    name: Init gate
    status: passed
"""
DECISIONS = f"""# Decision Log

One decision per entry.

## D-001: Datastore
- **Date:** 2026-12-05
- **Decision:** Postgres for the ledger
- **Detail:** `plan/archive/DECISIONS_DETAIL.md`

## D-002: Rounding
- **Date:** 2026-12-01
- **Decision:** Round to 2 decimals on TASK-002
- **Supersedes:** DQ-003

## D-003: Old datastore
- **Date:** 2025-12-01
- **Status:** superseded by D-001
- **Decision:** SQLite for the ledger

## D-004: A decision with no field

We keep the old exporter until the new one ships.

## D-005: Retention
- **Date:** 2026-12-02
- **Decision:** {LONG}

## D-006: Naming
- **Date:** 2026-12-03
- **Decision:** TASK-002 and TASK-003 share one price module
"""
DOUBTS = """# Doubts

## Open

### DQ-001: Which clinics pilot first?
- **Status:** open (P0 for pilot)
- **Question:** Which clinics pilot first?
- **Default if unavailable:** the two in Pune
- **Ask:** Dana (clinic ops)

### DQ-002: Price rule for bundles?
- **Status:** open
- **Blocking:** yes
- **Depends on:** DQ-001

### DQ-003: Rounding mode?
- **Status:** open

### DQ-004: Nice to have export formats
- **Status:** open (commercial only - does not block the build)

### DQ-007: Later maybe
- **Status:** deferred
- **Deferral:** after the pilot

### DQ-006 - A heading the parser never read
- **Why it matters:** its heading has no colon after the id

## Resolved

### DQ-005: Region?
- **Status:** resolved
- **Resolution (2026-11-02):** eu-west

### DQ-008 (dropped) An old one, with no colon after its id either
- **Status:** resolved
- **Resolution (2026-10-01):** dropped
"""
EVIDENCE = """# Evidence

### E-001: Capture service load test
- **Date:** 2026-12-10
- **Finding:** p95 180 ms at 50 rps for TASK-002
- **Type:** benchmark
- **Confidence:** high

### E-002: Shops count their stock by hand
- **Date checked:** 2026-02-01 - **Confidence:** medium
- **Type:** interview
- **Sourcing:** `plan/archive/EVIDENCE_DETAIL.md`
"""
HANDOFF = """# Handoff

## New 2026-12-15 (/develop-product) - Discount API merged

- **Blocks:** UI review
- **Next:** wire the total

## New 2026-12-01 - Planning closed
"""


def make_workspace(root: Path) -> Path:
    ws = root / "product" / ".loop-engineer"
    (ws / "plan" / "products" / "auth").mkdir(parents=True)
    for name, text in (("TASKS.yml", TASKS), ("GATES.yml", GATES), ("DECISIONS.md", DECISIONS), ("DOUBTS.md", DOUBTS),
                       ("EVIDENCE_LOG.md", EVIDENCE), ("HANDOFF.md", HANDOFF), ("STATUS.md", "# Status\n"),
                       ("CURRENT_STATE.md", "# Current state\n"), ("CONTEXT.md", "# Context\n"),
                       ("plan/main_plan.md", "# Plan\n\nSee plan/AUTH_NOTES.md.\n"),
                       ("plan/AUTH_NOTES.md", "# Auth notes\n\n" + "auth again. " * 6),
                       ("plan/products/auth/TASKS.yml", "tasks:\n  - id: AUTH-001\n    title: Login\n    status: todo\n"),
                       ("plan/products/auth/DOUBTS.md", "# Doubts\n\n### DQ-A-001: SSO provider?\n- **Status:** open\n- **Blocking:** no\n"),
                       (".loop-workspace-version", '{"version": 9}\n')):
        (ws / name).write_text(text, encoding="utf-8", newline="\n")
    return ws


def files_of(ws: Path) -> dict[str, bytes]:
    return {p.relative_to(ws).as_posix(): p.read_bytes() for p in sorted(ws.rglob("*")) if p.is_file()}


def asked(ws: Path) -> dict[str, tuple]:
    return {d.id: (d.status, d.blocking and d.status != "resolved", tuple(d.depends_on), d.default, d.delegated,
                   bool(d.superseded_by)) for d in doubts._parse_file(ws, ws / "DOUBTS.md", "platform")}


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="loop-migrate-test-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.ws = make_workspace(self.tmp)
        self.backups = self.tmp / "backups"
        patch = mock.patch.dict(os.environ, {"LOOP_ENGINEER_HOME": str(self.tmp / "home")})
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("LOOP_WORKSPACE", "LOOP_RUN_ID", "LOOP_UNATTENDED"):
            os.environ.pop(name, None)

    def convert(self) -> dict:
        return mw.convert(self.ws, today=TODAY, backup_dir=self.backups)

    def open_text(self, scope: str = "") -> str:
        return (self.ws / scope / "TASKS.yml").read_text(encoding="utf-8")

    def archive_text(self) -> str:
        return (self.ws / "TASKS_ARCHIVE.yml").read_text(encoding="utf-8")

    def task(self, ident: str) -> str:
        return next(b.text for b in lw.live(self.ws / "TASKS.yml") if b.id == ident)


class Converting(Base):
    def test_a_dry_run_writes_nothing(self):
        before = files_of(self.ws)
        report = mw.dry_run(self.ws, today=TODAY)
        self.assertEqual(before, files_of(self.ws))
        self.assertEqual({".", "plan/products/auth"}, set(report["scopes"]))
        self.assertEqual("", report["backup"])
        self.assertFalse(self.backups.exists())

    def test_every_old_file_becomes_the_record_and_goes(self):
        report = self.convert()
        left = set(files_of(self.ws))
        self.assertEqual({"TASKS.yml", "TASKS_ARCHIVE.yml", "CONTEXT.md", "CURRENT_STATE.md", "plan/main_plan.md",
                          "plan/AUTH_NOTES.md", "plan/products/auth/TASKS.yml", ".loop-workspace-version",
                          "plan/archive/HANDOFF_LOG.md"}, left)
        self.assertFalse((self.ws / ".loop").exists(), "the mark of a run under way is gone, and its folder was never needed")
        self.assertTrue(tf.is_record(self.open_text()))
        self.assertTrue(tf.is_record(self.open_text("plan/products/auth")))
        self.assertIn("STATUS.md", report["generated"])
        self.assertEqual({"DECISIONS.md", "DOUBTS.md", "EVIDENCE_LOG.md", "GATES.yml", "HANDOFF.md",
                          "plan/products/auth/DOUBTS.md"}, set(report["removed"]))

    def test_the_originals_are_in_one_zip_outside_the_workspace(self):
        before = files_of(self.ws)
        report = self.convert()
        bundle = Path(report["backup"])
        # Resolved on both sides: a temp folder is often not spelled as it resolves (C:/Users/RUNNER~1 on CI).
        self.assertEqual(self.backups.resolve(), bundle.parent.resolve())
        self.assertFalse(bundle.resolve().is_relative_to(self.ws.resolve()))
        with zipfile.ZipFile(bundle) as held:
            names = set(held.namelist())
            self.assertEqual({"DECISIONS.md", "DOUBTS.md", "EVIDENCE_LOG.md", "GATES.yml", "HANDOFF.md", "TASKS.yml",
                              "STATUS.md", "plan/products/auth/DOUBTS.md", "plan/products/auth/TASKS.yml",
                              mw.MANIFEST, mw.STARTED}, names)
            for name in names - {mw.MANIFEST, mw.STARTED}:
                self.assertEqual(before[name], held.read(name), name)

    def test_a_backup_inside_the_workspace_is_refused_before_anything_changes(self):
        before = files_of(self.ws)
        with self.assertRaises(mw.MigrationError):
            mw.convert(self.ws, today=TODAY, backup_dir=self.ws / "backups")
        self.assertEqual(before, files_of(self.ws))

    def test_a_line_sits_on_the_one_task_it_belongs_to(self):
        self.convert()
        doing = self.task("TASK-002")
        for ident in ("D-002", "E-001", "DQ-002"):  # each names TASK-002 alone, or TASK-002 alone names it
            self.assertIn(f"- \"{ident} |" if ident != "DQ-002" else f"- {ident} |", doing, ident)
        own = {note.id for name in ("DECISIONS.md", "DOUBTS.md", "EVIDENCE_LOG.md") for note in lw.notes(self.ws / name)
               if not note.task}
        self.assertIn("D-001", own, "it names no task")
        self.assertIn("D-006", own, "it names two tasks, so it is the scope's own")
        self.assertIn("DQ-001", own)

    def test_every_entry_is_found_again_under_its_id(self):
        self.convert()
        for ident in ("TASK-001", "TASK-002", "TASK-003", "G-BUILD-01", "G-INIT-01", "D-001", "D-002", "D-003", "D-004",
                      "D-005", "D-006", "DQ-001", "DQ-002", "DQ-003", "DQ-004", "DQ-005", "DQ-006", "DQ-007", "DQ-008", "E-001",
                      "E-002", "AUTH-001", "DQ-A-001"):
            self.assertEqual(1, len(lw.find(self.ws, ident)), ident)

    def test_questions_gate_as_they_did(self):
        before = asked(self.ws)
        self.assertEqual(("open", True), before["DQ-001"][:2])
        self.assertEqual(("open", False), before["DQ-004"][:2], "its status says it does not block")
        self.assertEqual(("resolved", False), before["DQ-003"][:2], "D-002 retires it")
        self.convert()
        after = asked(self.ws)
        self.assertEqual(before, {ident: row for ident, row in after.items() if ident in before})
        self.assertEqual(("DQ-001",), after["DQ-002"][2])
        self.assertEqual("the two in Pune", after["DQ-001"][3])
        self.assertTrue(after["DQ-001"][4], "Dana holds the answer, not the user")
        self.assertEqual("deferred", after["DQ-007"][0])
        self.assertEqual({"DQ-001", "DQ-002"}, {d.id for d in doubts.blocking_doubts(self.ws)})

    def test_a_heading_the_parser_never_read_is_kept_and_does_not_block(self):
        self.assertEqual(set(), {"DQ-006", "DQ-008"} & set(asked(self.ws)))
        report = self.convert()
        self.assertEqual(("open", False), asked(self.ws)["DQ-006"][:2])
        self.assertEqual(("resolved", False), asked(self.ws)["DQ-008"][:2], "what it says of itself is kept")
        for ident in ("DQ-006", "DQ-008"):
            self.assertEqual(1, report["scopes"]["."]["stats"][("unread", ident)], "and both are named to be looked at")

    def test_what_a_status_says_beyond_its_word_is_kept(self):
        self.convert()
        text = self.open_text() + self.archive_text()
        self.assertIn("DQ-001 | | open (P0 for pilot) | Which clinics pilot first?; default=the two in Pune; "
                      "ask=Dana (clinic ops); blocking=yes", text)
        self.assertIn("D-003 | 2025-12-01 | superseded by D-001 | Old datastore: SQLite for the ledger", text)
        import plan_reconcile

        self.assertEqual("D-001", plan_reconcile.superseded_map(self.ws).get("D-003"))

    def test_tasks_and_gates_stay_as_written(self):
        self.convert()
        doing = self.task("TASK-002")
        for line in ("  blocked_by: [DQ-002]\n", "  founder_note_20261209: keep the old price list\n",
                     "  acceptance:\n    - Total shows the discount\n", "  gate: G-BUILD-01\n"):
            self.assertIn(line, doing)
        self.assertIn("version: 1\nproject: Demo\n", self.open_text())
        self.assertIn("  G-BUILD-01:\n    name: Build gate\n    status: blocked\n    criteria:\n      - Tests pass\n",
                      self.open_text())

    def test_a_task_field_the_record_reads_gets_the_records_shape(self):
        self.convert()
        doing = self.task("TASK-002")
        self.assertIn("  progress: API done. UI pending.\n", doing)
        self.assertIn("  evidence:\n    - see the load test\n", doing, "what stood there is the first item of the list")
        self.assertLess(doing.index("  decisions:\n"), doing.index("# ---- later"), "before the comment for what follows")

    def test_what_is_finished_goes_to_the_archive_short(self):
        report = self.convert()
        past, now = self.archive_text(), self.open_text()
        self.assertIn("- id: TASK-001\n  title: Build the capture service\n  status: done\n", past)
        self.assertNotIn("A long story", past + now)
        self.assertIn("G-INIT-01", past)
        self.assertIn("E-002 | 2026-02-01", past, "older than 60 days and named by no open work")
        self.assertIn("DQ-005 | 2026-11-02 | resolved | Region?; answer=eu-west", past)
        self.assertNotIn("TASK-001", now)
        self.assertGreaterEqual(report["archived"], 5)

    def test_a_decision_is_never_cut(self):
        report = self.convert()
        kept = next(note for note in lw.notes(self.ws / "DECISIONS.md") if note.id == "D-005")
        self.assertEqual("Retention: " + " ".join(LONG.split()), kept.claim)
        self.assertGreater(len(kept.text), lw.NOTE_MAX)
        self.assertEqual(1, report["scopes"]["."]["stats"]["lines longer than one line's limit"])

    def test_an_entry_with_no_field_keeps_its_title_and_first_paragraph(self):
        self.convert()
        kept = next(note for note in lw.notes(self.ws / "DECISIONS.md") if note.id == "D-004")
        self.assertEqual("A decision with no field: We keep the old exporter until the new one ships.", kept.claim)
        self.assertEqual("", kept.date)

    def test_the_words_come_from_the_field_named_so_not_from_one_that_only_starts_so(self):
        (self.ws / "DECISIONS.md").write_text(DECISIONS + "\n## D-012: Datastore choice\n- **Decision drivers:** cost, and what the team runs\n"
                                              "- **Decision date:** 2026-12-06\n- **Decision:** Postgres for the audit log\n",
                                              encoding="utf-8", newline="\n")
        report = self.convert()
        line = next(note for note in lw.notes(self.ws / "DECISIONS.md") if note.id == "D-012")
        self.assertEqual("Datastore choice: Postgres for the audit log", line.claim)
        fields = {key[1] for key in report["scopes"]["."]["stats"] if isinstance(key, tuple) and key[0] == "field"}
        self.assertLessEqual({"decision drivers", "decision date"}, fields, "what a line does not keep is said")

    def test_a_finding_is_reviewed_by_what_its_parser_read(self):
        import evidence_review

        (self.ws / "EVIDENCE_LOG.md").write_text(
            EVIDENCE + "\n### E-003: Vendor uptime\n- **Checked:** 2026-11-20\n"
            "- **Finding:** Our confidence in the vendor's numbers is limited\n- **Type:** vendor claim (unverified)\n"
            "- **Confidence:** low\n- **Review after:** 2027-01-15\n", encoding="utf-8", newline="\n")
        before = {row["id"]: row for row in evidence_review.parse(self.ws)}
        self.assertEqual(("vendor", "in", "", "2027-01-15"), tuple(before["E-003"][k] for k in ("type", "confidence", "checked", "review_after")),
                         "the parser takes the first `confidence` it meets, and gives no date to `Checked`")
        self.convert()
        lw._TEXT.clear()
        after = {row["id"]: row for row in evidence_review.parse(self.ws)}
        self.assertEqual(("vendor", "in", "2027-01-15"), tuple(after["E-003"][k] for k in ("type", "confidence", "review_after")),
                         "read after as it was read before, right or wrong: the conversion changes no review")
        self.assertEqual("2026-11-20", after["E-003"]["checked"], "and the date of the entry is on its line now")
        for ident in ("E-001", "E-002"):
            self.assertEqual(tuple(before[ident][k] for k in ("type", "confidence", "checked", "review_after")),
                             tuple(after[ident][k] for k in ("type", "confidence", "checked", "review_after")))

    def test_a_review_that_would_change_stops_the_run(self):
        before = files_of(self.ws)
        view = mw._view

        def later(workspace):
            seen = view(workspace)
            if lw.in_record(Path(workspace) / "TASKS.yml"):
                seen["found"][(".", "E-001")] = [("benchmark", "low", "2026-12-10", "")]
            return seen

        with mock.patch.object(mw, "_view", later), self.assertRaisesRegex(mw.MigrationError, "finding E-001 of . would be reviewed"):
            self.convert()
        self.assertEqual(before, files_of(self.ws))

    def test_a_finding_keeps_what_decides_its_shelf_life(self):
        self.convert()
        import evidence_review

        rows = {row["id"]: row for row in evidence_review.parse(self.ws)}
        self.assertEqual(("benchmark", "high", "2026-12-10"), tuple(rows["E-001"][k] for k in ("type", "confidence", "checked")))
        self.assertEqual(("interview", "medium", "2026-02-01"), tuple(rows["E-002"][k] for k in ("type", "confidence", "checked")))

    def test_the_last_handoff_entry_is_where_the_scope_stands(self):
        self.convert()
        text = self.open_text()
        self.assertEqual("Discount API merged (2026-12-15, /develop-product)", tf.scalar(text, "progress"))
        self.assertEqual("wire the total", tf.scalar(text, "next"))
        self.assertEqual("UI review", tf.scalar(text, "blocker"))
        self.assertNotIn("Planning closed", text + self.archive_text())

    def test_a_scope_keeps_its_own_entries(self):
        self.convert()
        auth = self.open_text("plan/products/auth")
        self.assertIn("  - DQ-A-001 | | open | SSO provider?; blocking=no\n", auth)
        self.assertIn("  - id: AUTH-001\n    title: Login\n    status: todo\n", auth)
        self.assertNotIn("DQ-A-001", self.open_text())

    def test_what_is_left_alone(self):
        before = files_of(self.ws)
        self.convert()
        after = files_of(self.ws)
        for name in ("CONTEXT.md", "CURRENT_STATE.md", "plan/main_plan.md", "plan/AUTH_NOTES.md"):
            self.assertEqual(before[name], after[name], name)

    def test_a_conversion_that_would_change_what_a_command_reads_is_undone(self):
        before = files_of(self.ws)
        with mock.patch.object(mw, "_differences", return_value=["question DQ-001 would read differently"]):
            with self.assertRaises(mw.MigrationError) as raised:
                self.convert()
        self.assertIn("DQ-001", str(raised.exception))
        self.assertEqual(before, files_of(self.ws))
        self.assertEqual([], list(self.backups.glob("*.zip")), "no backup of a run that changed nothing")

    def test_the_check_sees_a_question_that_stops_blocking(self):
        before = mw._view(self.ws)
        self.convert()
        self.assertEqual([], mw._differences(before, mw._view(self.ws)))
        lw.set_note(self.ws / "DOUBTS.md", "DQ-001", "open", blocking="no")
        wrong = mw._differences(before, mw._view(self.ws))
        self.assertEqual(1, len(wrong))
        self.assertIn("DQ-001", wrong[0])

    def test_the_check_sees_an_entry_that_is_gone_and_a_task_that_moved(self):
        before = mw._view(self.ws)
        self.convert()
        text = self.open_text().replace("  status: in_progress\n", "  status: done\n")
        text = "\n".join(line for line in text.splitlines() if "D-006 |" not in line) + "\n"
        lw.put(self.ws / "TASKS.yml", text)
        wrong = " / ".join(mw._differences(before, mw._view(self.ws)))
        self.assertIn("D-006", wrong)
        self.assertIn("TASK-002 in_progress -> done", wrong)

    def test_a_second_run_finds_nothing_to_do(self):
        self.convert()
        before = files_of(self.ws)
        report = mw.convert(self.ws, today=TODAY, backup_dir=self.backups)
        self.assertEqual({}, report["scopes"])
        self.assertEqual(before, files_of(self.ws))

    def test_an_old_file_beside_a_record_is_folded_in_once(self):
        self.convert()
        (self.ws / "DOUBTS.md").write_text(
            "# Doubts\n\n### DQ-001: Which clinics pilot first?\n- **Status:** open\n\n"
            "### DQ-020: A new one?\n- **Status:** open\n- **Blocking:** no\n", encoding="utf-8")
        self.assertEqual([self.ws / "DOUBTS.md"], lw.strays(self.ws))
        report = mw.convert(self.ws, today=TODAY, backup_dir=self.backups)
        self.assertEqual(1, report["scopes"]["."]["stats"]["already in the record"])
        self.assertEqual(1, len(lw.find(self.ws, "DQ-001")))
        self.assertEqual(1, len(lw.find(self.ws, "DQ-020")))
        self.assertFalse((self.ws / "DOUBTS.md").exists())
        self.assertEqual([], lw.strays(self.ws))


    def test_the_same_number_with_other_words_is_another_entry_and_is_not_dropped(self):
        """Something that did not know the record wrote the old file again and counted from 001."""
        self.convert()
        (self.ws / "DOUBTS.md").write_text(
            "# Doubts\n\n### DQ-001: Which clinics pilot first?\n- **Status:** open\n\n"
            "### DQ-002: Card numbers\n- **Status:** open\n- **Blocking:** yes\n- **Question:** May we keep card numbers?\n",
            encoding="utf-8")
        report = mw.convert(self.ws, today=TODAY, backup_dir=self.backups)
        stats = report["scopes"]["."]["stats"]
        self.assertEqual(1, stats["already in the record"], "the one that says the same")
        again = [key for key in stats if isinstance(key, tuple) and key[0] == "renumbered"]
        self.assertEqual(1, len(again))
        new = again[0][3]
        self.assertNotIn(new, {"DQ-001", "DQ-002"})
        read = {d.id: (d.question, d.blocking) for d in doubts.parse(self.ws)}
        self.assertEqual(("May we keep card numbers?", True), read[new], "the new question is asked, and blocks")
        self.assertEqual("Price rule for bundles?", lw.find(self.ws, "DQ-002")[0][1].title, "the record's own DQ-002 is as it was")

    def test_a_gate_beside_the_record_with_other_lines_stops_the_run(self):
        self.convert()
        before = files_of(self.ws)
        (self.ws / "GATES.yml").write_text("gates:\n  G-BUILD-01:\n    name: Build gate\n    status: passed\n", encoding="utf-8")
        with self.assertRaisesRegex(mw.MigrationError, "G-BUILD-01 with other lines"):
            mw.convert(self.ws, today=TODAY, backup_dir=self.backups)
        after = files_of(self.ws)
        after.pop("GATES.yml")
        self.assertEqual(before, after)

    def test_decisions_a_sub_product_brought_stay_its_own(self):
        import hierarchy_drift

        (self.ws / "DECISIONS.md").write_text(
            DECISIONS + "\n<!-- absorbed:auth -->\n## Decisions from sub-product `auth` (absorbed 2026-08-24)\n\n"
            "Every entry below is scoped to `auth` unless it says otherwise.\n\n"
            "### D-A-001: Session length\n- **Date:** 2026-08-01\n- **Decision:** Sessions last 30 minutes\n\n"
            "### D-A-002: Password rules\n- **Date:** 2026-08-02\n- **Decision:** Twelve characters at least\n",
            encoding="utf-8", newline="\n")
        before = sorted(hierarchy_drift.decisions_labels(self.ws))
        self.assertNotIn("session length", " ".join(before).lower())
        report = self.convert()
        self.assertEqual(2, report["scopes"]["."]["stats"]["decisions that came with a sub-product"])
        self.assertEqual({"D-A-001": "auth", "D-A-002": "auth", "D-001": ""},
                         {n.id: n.tail("scope") for n in lw.notes(self.ws / "DECISIONS.md") if n.id in ("D-A-001", "D-A-002", "D-001")})
        # D-004 had no `Decision:` field in the old file, so the drift check never read it; it is a line now, and read.
        self.assertEqual(sorted([*before, "a-decision-with-no-field"]), sorted(hierarchy_drift.decisions_labels(self.ws)),
                         "the platform's decisions are the ones they were: none of the sub-product's is among them")
        self.assertNotIn("Session length", hierarchy_drift.platform_decisions(self.ws))

    def test_the_handoff_file_is_kept_whole_where_older_entries_go(self):
        (self.ws / "HANDOFF.md").write_text(HANDOFF + "\n## Working rules for this product\n\n- Synthetic data only.\n",
                                            encoding="utf-8", newline="\n")
        log = self.ws / "plan" / "archive" / "HANDOFF_LOG.md"
        log.parent.mkdir(parents=True)
        log.write_text("# Handoff log\n\nAn older entry.\n", encoding="utf-8", newline="\n")
        report = self.convert()
        kept = log.read_text(encoding="utf-8")
        self.assertTrue(kept.startswith("# Handoff log\n\nAn older entry.\n\n# HANDOFF.md as it was when the workspace was converted"))
        for part in ("## Working rules for this product\n\n- Synthetic data only.", "## New 2026-12-01 - Planning closed",
                     "## New 2026-12-15 (/develop-product) - Discount API merged"):
            self.assertIn(part, kept)
        self.assertEqual("plan/archive/HANDOFF_LOG.md", report["handoff_log"])
        mw.restore(self.ws, Path(report["backup"]))
        self.assertEqual("# Handoff log\n\nAn older entry.\n", log.read_text(encoding="utf-8"))

    def test_a_task_written_a_step_deeper_is_still_a_task_afterwards(self):
        (self.ws / "TASKS.yml").write_text(TASKS + "    - id: TASK-090\n      title: Appended a step deeper\n      status: in_progress\n",
                                           encoding="utf-8", newline="\n")
        import task_context

        self.assertIn("TASK-090", [t["id"] for t in task_context.parse_tasks_file(self.ws / "TASKS.yml")])
        self.convert()
        lw._TEXT.clear()
        self.assertIn(("TASK-090", "in_progress"), [(t["id"], t["status"]) for t in task_context.parse_tasks_file(self.ws / "TASKS.yml")])
        self.assertEqual(["TASKS.yml"], [lw.where(p, b) for p, b in lw.find(self.ws, "TASK-090")])


class Interrupted(Base):
    """A run that fails or is killed part way leaves the files as they were, or a zip that puts them back."""

    def test_a_file_that_cannot_be_removed_puts_everything_back(self):
        before = files_of(self.ws)
        real = Path.unlink

        def refuse(path, *args, **kwargs):
            if path == self.ws / "DOUBTS.md":
                raise PermissionError(32, "the file is open in another program")
            return real(path, *args, **kwargs)

        with mock.patch.object(Path, "unlink", refuse), self.assertRaises(PermissionError):
            self.convert()
        self.assertEqual(before, files_of(self.ws), "the two old files it had already removed are back")
        self.assertEqual([], list(self.backups.glob("*.zip")))
        self.assertTrue(self.convert()["backup"], "and the next run converts")

    def test_an_old_file_written_while_the_run_is_under_way_stops_it_and_is_left_as_written(self):
        import upkeep

        real = upkeep.archive_finished

        def meanwhile(workspace, today):
            with (Path(workspace) / "DECISIONS.md").open("a", encoding="utf-8", newline="\n") as handle:
                handle.write("\n## D-050: Written meanwhile\n- **Decision:** by another session\n")
            return real(workspace, today)

        before = files_of(self.ws)
        with mock.patch.object(upkeep, "archive_finished", meanwhile):
            with self.assertRaisesRegex(mw.MigrationError, "DECISIONS.md was written while this ran"):
                self.convert()
        after = files_of(self.ws)
        self.assertIn(b"D-050: Written meanwhile", after.pop("DECISIONS.md"), "the other session's decision is not lost")
        before.pop("DECISIONS.md")
        self.assertEqual(before, after)

    def test_a_run_that_was_killed_is_seen_and_is_put_back_from_its_zip(self):
        before = files_of(self.ws)
        with mock.patch.object(mw, "_differences", side_effect=KeyboardInterrupt), \
                mock.patch.object(mw, "_put_back", side_effect=RuntimeError("the process is gone")):
            with self.assertRaises(RuntimeError):
                self.convert()
        self.assertTrue(tf.is_record(self.open_text()), "the record was written, and the old files are still there")
        self.assertTrue((self.ws / "DECISIONS.md").is_file())
        bundle = next(self.backups.glob("*.zip"))
        for again in (lambda: self.convert(), lambda: mw.dry_run(self.ws, today=TODAY)):
            with self.assertRaisesRegex(mw.MigrationError, "did not finish"):
                again()
        with self.assertRaisesRegex(mw.MigrationError, "run that did not finish"):
            mw.restore(self.ws, bundle)
        mw.restore(self.ws, bundle, discard_changes=True)
        after = files_of(self.ws)
        self.assertEqual(9, json.loads(after.pop(".loop-workspace-version"))["version"])
        before.pop(".loop-workspace-version")
        self.assertEqual(before, after, "every file is as it was, and the mark of the unfinished run is gone")
        self.assertTrue(self.convert()["backup"])

    def test_a_zip_that_does_not_hold_what_its_list_says_restores_nothing(self):
        report = self.convert()
        held = files_of(self.ws)
        forged = self.tmp / "forged.zip"
        with zipfile.ZipFile(report["backup"]) as source, zipfile.ZipFile(forged, "w") as target:
            for name in source.namelist():
                target.writestr(name, b"# Decision Log\n\nsomething else\n" if name == "DECISIONS.md" else source.read(name))
        with self.assertRaisesRegex(mw.MigrationError, "does not hold DECISIONS.md as its own list says"):
            mw.restore(self.ws, forged, discard_changes=True)
        self.assertEqual(held, files_of(self.ws))


class Restoring(Base):
    def test_restore_puts_every_file_back(self):
        before = files_of(self.ws)
        report = self.convert()
        done = mw.restore(self.ws, Path(report["backup"]))
        after = files_of(self.ws)
        self.assertIn("removed TASKS_ARCHIVE.yml", done)
        self.assertEqual(9, json.loads(after.pop(".loop-workspace-version"))["version"])
        before.pop(".loop-workspace-version")
        self.assertEqual(before, after)

    def test_restore_stops_when_the_record_was_written_since(self):
        report = self.convert()
        import records

        records.add_decision(self.ws, decision_id="", title="Later", decision="Made after the conversion", task="-")
        held = files_of(self.ws)
        with self.assertRaises(mw.MigrationError) as raised:
            mw.restore(self.ws, Path(report["backup"]))
        self.assertIn("TASKS.yml", str(raised.exception))
        self.assertEqual(held, files_of(self.ws))
        mw.restore(self.ws, Path(report["backup"]), discard_changes=True)
        self.assertEqual(DECISIONS, (self.ws / "DECISIONS.md").read_text(encoding="utf-8"))

    def test_a_zip_this_command_did_not_make_is_refused(self):
        other = self.tmp / "other.zip"
        with zipfile.ZipFile(other, "w") as held:
            held.writestr("TASKS.yml", "tasks: []\n")
        before = files_of(self.ws)
        with self.assertRaises(mw.MigrationError):
            mw.restore(self.ws, other)
        self.assertEqual(before, files_of(self.ws))

    def test_a_zip_that_leads_outside_the_workspace_is_refused(self):
        bad = self.tmp / "bad.zip"
        with zipfile.ZipFile(bad, "w") as held:
            held.writestr("x", "x")
            held.writestr(mw.MANIFEST, json.dumps({"what": "one-record", "version": 9,
                                                   "files": {"../outside.txt": {"was": "0", "now": None}}}))
        with self.assertRaises(mw.MigrationError):
            mw.restore(self.ws, bad)
        self.assertFalse((self.ws.parent / "outside.txt").exists())
        # One whose list is true to what it holds: the name alone is what stops it.
        import hashlib

        data = b"written where no workspace file belongs\n"
        for name in ("../outside.txt", "CONTEXT.md:stream", "NUL"):
            with zipfile.ZipFile(bad, "w") as held:
                held.writestr(name, data)
                held.writestr(mw.MANIFEST, json.dumps({"what": "one-record", "version": 9,
                                                       "files": {name: {"was": hashlib.sha256(data).hexdigest(), "now": None}}}))
            with self.subTest(name=name), self.assertRaisesRegex(mw.MigrationError, "leads outside the workspace or is no file name"):
                mw.restore(self.ws, bad, discard_changes=True)
        self.assertFalse((self.ws.parent / "outside.txt").exists())


class CommandLine(Base):
    def run_main(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = mw.main(["--workspace", str(self.ws), *args])
        return code, out.getvalue()

    def test_the_dry_run_shows_the_conversion_and_changes_nothing(self):
        before = files_of(self.ws)
        code, said = self.run_main("--dry-run")
        self.assertEqual(0, code)
        self.assertEqual(before, files_of(self.ws))
        self.assertIn("Would apply 010 one_record", said)
        self.assertIn("Nothing was changed. Run again with --apply.", said)
        self.assertIn("CURRENT_STATE.md", said)

    def test_loop_migrate_workspace_by_itself_is_the_dry_run(self):
        before = files_of(self.ws)
        done = subprocess.run([sys.executable, str(Path(__file__).with_name("loop_cli.py")), "--workspace", str(self.ws), "migrate", "workspace"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                              env={**os.environ, "LOOP_AUTO_UPDATE": "off", "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"})
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("Would apply 010 one_record", done.stdout)
        self.assertEqual(before, files_of(self.ws))

    def test_a_call_with_no_flag_runs_what_an_update_may_and_never_converts(self):
        """An updater from before the one record calls the script with only --workspace."""
        (self.ws / ".loop-workspace-version").write_text('{"version": 8}\n', encoding="utf-8")
        before = files_of(self.ws)
        code, said = self.run_main()
        self.assertEqual((0, 9), (code, mw.load_version(self.ws)))
        after = files_of(self.ws)
        self.assertEqual({name: data for name, data in before.items() if name != ".loop-workspace-version"},
                         {name: data for name, data in after.items() if name != ".loop-workspace-version"})
        self.assertNotIn("010", said)
        self.assertNotIn("--apply", said, "nothing in what it prints tells an agent to convert")
        self.assertIn("Nothing converts by itself.", said)
        code, said = self.run_main()
        self.assertIn("up to date (version 9)", said)
        self.assertIn("Nothing converts by itself.", said)

    def test_an_unattended_run_converts_restores_and_moves_nothing(self):
        listed = self.tmp / "moves.txt"
        listed.write_text("plan/AUTH_NOTES.md -> plan/products/auth/AUTH_NOTES.md\n", encoding="utf-8")
        done = mw.convert(self.ws, backup_dir=self.backups)
        mw.restore(self.ws, Path(done["backup"]))
        before = files_of(self.ws)
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):
            for refused in (lambda: mw.convert(self.ws, backup_dir=self.backups), lambda: mw.convert(self.ws),
                            lambda: mw.restore(self.ws, Path(done["backup"]), discard_changes=True),
                            lambda: mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=True)):
                with self.assertRaisesRegex(mw.MigrationError, "an unattended run does not"):
                    refused()
            code, said = self.run_main("--apply", "--backup-dir", str(self.backups))
            self.assertEqual(1, code)
            self.assertIn("Stopped: an unattended run does not convert a workspace", said)
            self.assertEqual(0, self.run_main("--dry-run")[0], "looking is allowed")
            self.assertEqual([("plan/AUTH_NOTES.md", "plan/products/auth/AUTH_NOTES.md")],
                             mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=False)["moves"])
        self.assertEqual(before, files_of(self.ws))

    def test_a_workspace_with_nothing_of_the_older_layout_has_nothing_waiting(self):
        fresh = self.tmp / "fresh"
        (fresh / "plan").mkdir(parents=True)
        (fresh / "TASKS.yml").write_text(tf.header() + "  - id: TASK-001\n    title: First\n    status: todo\n", encoding="utf-8")
        (fresh / ".loop-workspace-version").write_text('{"version": 8}\n', encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = mw.main(["--workspace", str(fresh), "--apply", "--upto", "9"])  # what setup and an update run
        self.assertEqual((0, 10), (code, mw.load_version(fresh)))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            mw.main(["--workspace", str(fresh), "--dry-run"])
        self.assertIn("is up to date (version 10)", out.getvalue())

    def test_an_update_never_converts(self):
        (self.ws / ".loop-workspace-version").write_text('{"version": 8}\n', encoding="utf-8")
        code, _ = self.run_main("--apply", "--upto", "9")
        self.assertEqual(0, code)
        self.assertEqual(9, mw.load_version(self.ws))
        self.assertTrue((self.ws / "DECISIONS.md").is_file())
        self.assertFalse(tf.is_record(self.open_text()))

    def test_apply_converts_and_says_how_to_go_back(self):
        code, said = self.run_main("--apply", "--backup-dir", str(self.backups))
        self.assertEqual(0, code)
        self.assertEqual(10, mw.load_version(self.ws))
        self.assertIn("--restore", said)
        self.assertEqual(1, len(list(self.backups.glob("*-one-record-*.zip"))))
        code, said = self.run_main()
        self.assertIn("up to date (version 10)", said)

    def test_loop_scan_lists_loop_whether_or_not_a_conversion_waits(self):
        (self.ws / ".loop" / "left-behind").mkdir(parents=True)
        (self.ws / ".loop" / "left-behind" / "notes.txt").write_text("x", encoding="utf-8")
        for _ in ("a conversion waits", "nothing waits"):
            before = files_of(self.ws)
            code, said = self.run_main("--dry-run", "--loop-scan", "--full")
            self.assertEqual(0, code)
            self.assertIn("  .loop/left-behind", said)
            self.assertEqual(before, files_of(self.ws), "listing changes nothing")
            self.run_main("--apply", "--backup-dir", str(self.backups))
        self.assertIn("up to date (version 10)", said)
        self.assertNotIn(".loop - ", self.run_main("--dry-run")[1], "only when asked: it is slow on a large one")

    def test_a_stopped_run_says_why_and_fails(self):
        with mock.patch.object(mw, "_differences", return_value=["question DQ-001 would read differently"]):
            code, said = self.run_main("--apply", "--backup-dir", str(self.backups))
        self.assertEqual(1, code)
        self.assertIn("Stopped:", said)
        self.assertEqual(9, mw.load_version(self.ws))

    def test_the_list_names_the_conversion_last(self):
        code, said = self.run_main("--list")
        self.assertEqual(["008 organize_memory_layout", "009 retire_state_db", "010 one_record"], said.split("\n")[:3])
        _, said = self.run_main("--list", "--upto", "9")
        self.assertNotIn("010", said)


class PlanDocuments(Base):
    def test_a_document_is_only_proposed(self):
        before = files_of(self.ws)
        rows = {row["source"]: row for row in mw.plan_documents(self.ws)}
        self.assertEqual("plan/products/auth/AUTH_NOTES.md", rows["plan/AUTH_NOTES.md"]["target"])
        self.assertEqual("", rows["plan/main_plan.md"]["target"])
        self.assertEqual(before, files_of(self.ws))

    def test_an_approved_list_moves_a_document_and_writes_its_new_path(self):
        listed = self.tmp / "moves.txt"
        listed.write_text("# approved\nplan/AUTH_NOTES.md -> plan/products/auth/AUTH_NOTES.md\n", encoding="utf-8")
        before = files_of(self.ws)
        said = mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=False)
        self.assertEqual([("plan/AUTH_NOTES.md", "plan/products/auth/AUTH_NOTES.md")], said["moves"])
        self.assertEqual(before, files_of(self.ws), "nothing moves without --apply")
        done = mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=True)
        self.assertFalse((self.ws / "plan/AUTH_NOTES.md").exists())
        self.assertEqual(before["plan/AUTH_NOTES.md"], (self.ws / "plan/products/auth/AUTH_NOTES.md").read_bytes())
        self.assertIn("See plan/products/auth/AUTH_NOTES.md.", (self.ws / "plan/main_plan.md").read_text(encoding="utf-8"))
        self.assertEqual(["plan/main_plan.md"], done["rewritten"])
        mw.restore(self.ws, Path(done["backup"]))
        self.assertEqual(before, files_of(self.ws))

    def test_a_name_loop_reads_is_neither_moved_nor_taken_under_any_spelling(self):
        listed = self.tmp / "moves.txt"
        before = files_of(self.ws)
        (self.ws / "plan" / "OTHER.md").write_text("# Other\n", encoding="utf-8")
        before = files_of(self.ws)
        for bad in ("plan/Main_Plan.md -> plan/products/auth/notes.md", "plan/auth_notes.md -> plan/products/auth/notes.md",
                    "plan/AUTH_NOTES.md -> plan/products/auth/DECISIONS.md", "plan/AUTH_NOTES.md -> plan/products/auth/tasks.yml",
                    "plan/AUTH_NOTES.md -> plan/products/auth/notes.txt"):
            listed.write_text(bad + "\n", encoding="utf-8")
            with self.subTest(bad=bad), self.assertRaises(mw.MigrationError):
                mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=True)
            self.assertEqual(before, files_of(self.ws), bad)
        listed.write_text("plan/AUTH_NOTES.md -> plan/products/auth/Notes.md\nplan/OTHER.md -> plan/products/auth/notes.md\n", encoding="utf-8")
        with self.assertRaisesRegex(mw.MigrationError, "named twice"):
            mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=True)
        self.assertEqual(before, files_of(self.ws))

    def test_a_file_that_names_a_moved_document_keeps_its_line_endings_and_only_the_whole_path_changes(self):
        listed = self.tmp / "moves.txt"
        listed.write_text("plan/AUTH_NOTES.md -> plan/products/auth/AUTH_NOTES.md\n", encoding="utf-8")
        (self.ws / "plan" / "main_plan.md").write_bytes(
            b"\xef\xbb\xbf# Plan\r\n\r\nSee plan/AUTH_NOTES.md and ./plan/AUTH_NOTES.md.\r\nNot plan/AUTH_NOTES.md.bak\r\n")
        mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=True)
        self.assertEqual(b"\xef\xbb\xbf# Plan\r\n\r\nSee plan/products/auth/AUTH_NOTES.md and ./plan/products/auth/AUTH_NOTES.md.\r\n"
                         b"Not plan/AUTH_NOTES.md.bak\r\n", (self.ws / "plan" / "main_plan.md").read_bytes())

    def test_a_line_that_cannot_be_done_stops_the_whole_list(self):
        listed = self.tmp / "moves.txt"
        before = files_of(self.ws)
        for bad in ("plan/main_plan.md -> plan/products/auth/main_plan.md", "plan/AUTH_NOTES.md -> plan/products/nobody/A.md",
                    "plan/AUTH_NOTES.md -> ../AUTH_NOTES.md", "CONTEXT.md -> plan/products/auth/CONTEXT.md",
                    "plan/NONE.md -> plan/products/auth/NONE.md", "move the auth notes please"):
            listed.write_text(f"plan/AUTH_NOTES.md -> plan/products/auth/AUTH_NOTES.md\n{bad}\n", encoding="utf-8")
            with self.assertRaises(mw.MigrationError, msg=bad):
                mw.apply_plan_moves(self.ws, listed, backup_dir=self.backups, apply=True)
            self.assertEqual(before, files_of(self.ws), bad)


if __name__ == "__main__":
    unittest.main()
