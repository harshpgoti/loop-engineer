"""Upkeep: what leaves a scope's open record by code alone, what stays in it, and what comes back."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import doubts  # noqa: E402
import loop_write as lw  # noqa: E402
import task_file as tf  # noqa: E402
import upkeep  # noqa: E402

TODAY = date(2026, 12, 16)
OLD = (TODAY - timedelta(days=90)).isoformat()
NEW = (TODAY - timedelta(days=5)).isoformat()

RECORD = tf.header().removesuffix("tasks:\n") + f"""progress: PRD drafted
gates:
  G-BUILD-01:
    name: Build
    status: blocked
    criteria:
      - tests pass
  G-INIT-01:
    name: Init
    status: passed
decisions:
  - D-001 | {OLD} | active | A flat fee
  - D-002 | {NEW} | active | Per seat; supersedes=D-001
  - D-003 | {OLD} | active | Invoices in CAD
  - D-004 | {OLD} | active | Card payments only
  - D-005 | | active | Written with no date
  - D-006 | {OLD} | proposed | Per clinic instead; supersedes=D-002
  - D-007 | {OLD} | active | Pune first; supersedes=DQ-005
  - D-009 | {NEW} | active | Per seat for clinics only; supersedes=D-002 in part
  - D-011 | {NEW} | Proposed | Free for the first clinic; supersedes=D-004
doubts:
  - DQ-001 | 2026-12-01 | open | Which clinics pilot first?
  - DQ-002 | 2026-10-01 | resolved | Which cloud?; answer=the Canadian region (2026-10-01)
  - DQ-005 | 2026-11-01 | open | Which city first?
evidence:
  - E-001 | {OLD} | active | cited by an open task; type=verified_fact; confidence=high
  - E-002 | {OLD} | active | nobody needs it now
  - E-003 | {NEW} | active | fresh
  - E-004 | | active | written with no date
  - E-005 | 13.12.2026 | active | dated as a person writes a date
tasks:
  - id: TASK-001
    title: Old work
    status: done
    priority: P1
    acceptance:
      - it works
    verified_by: V-0001-aaaaaa
  - id: TASK-002
    title: Current work
    status: in_progress
    gate: G-BUILD-01
    references: [E-001, D-004]
    acceptance:
      - AC-1 holds
    decisions:
      - D-010 | {OLD} | active | Round half up
    evidence:
      - E-010 | {OLD} | active | the rounding table
    doubts:
      - DQ-003 | 2026-12-09 | open | Price rule for bundles?
      - DQ-004 | 2026-12-09 | resolved | Tax in the total?; answer=yes (2026-12-10)
  - id: TASK-003
    title: Replaced
    status: superseded
"""
GONE = {"TASK-001", "TASK-003", "G-INIT-01", "DQ-002", "DQ-005", "D-001", "E-002"}


class Upkeep(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="upkeep-test-", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "shop"
        (self.ws / "plan").mkdir(parents=True)
        (self.ws / "TASKS.yml").write_text(RECORD, encoding="utf-8", newline="\n")
        patch = mock.patch.dict(os.environ)
        patch.start()
        self.addCleanup(patch.stop)
        for name in ("LOOP_WORKSPACE", "LOOP_UNATTENDED", "LOOP_RUN_ID"):
            os.environ.pop(name, None)

    def sides(self) -> tuple[set[str], set[str]]:
        """The ids in the open record and in the archive file, wherever they are written."""
        found = [block for path in lw.ledgers(self.ws) for block in lw.read(path) if block.id]
        return {b.id for b in found if not b.archived}, {b.id for b in found if b.archived}

    def snapshot(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.ws.glob("*.yml")}

    def test_what_is_finished_leaves_the_open_record(self):
        everything = self.sides()[0]
        moved, warnings = upkeep.archive_finished(self.ws, TODAY)
        left, past = self.sides()
        self.assertEqual((len(GONE), []), (moved, warnings))
        self.assertEqual((everything - GONE, GONE), (left, past))

    def test_a_decision_that_stands_stays_however_old_it_is(self):
        upkeep.archive_finished(self.ws, TODAY)
        left, past = self.sides()
        for ident, why in (("D-002", "a proposal and a part replacement do not replace it"),
                           ("D-003", "90 days old and named by nothing: it is still in force"),
                           ("D-004", "an open task names it"), ("D-005", "no date"), ("D-006", "nobody decided it yet"),
                           ("D-007", "90 days old: the question it retired is what left"), ("D-009", "5 days old"),
                           ("D-011", "only proposed, however it is spelled")):
            self.assertIn(ident, left, why)
        self.assertIn("D-001", past, "the one another decision replaced")

    def test_a_finding_stays_while_it_is_fresh_named_or_undated(self):
        upkeep.archive_finished(self.ws, TODAY)
        left = self.sides()[0]
        for ident in ("E-001", "E-003", "E-004", "E-005"):
            self.assertIn(ident, left)

    def test_sixty_days_are_counted_to_the_day(self):
        day = date.fromisoformat(OLD)
        upkeep.archive_finished(self.ws, day + timedelta(days=upkeep.EVIDENCE_DAYS))
        self.assertIn("E-002", self.sides()[0], "60 days old is not older than 60 days")
        upkeep.archive_finished(self.ws, day + timedelta(days=upkeep.EVIDENCE_DAYS + 1))
        self.assertIn("E-002", self.sides()[1])

    def test_a_line_on_a_task_never_moves_by_itself(self):
        upkeep.archive_finished(self.ws, TODAY)
        doing = next(b.text for b in lw.live(self.ws / "TASKS.yml") if b.id == "TASK-002")
        for ident in ("D-010", "E-010", "DQ-003", "DQ-004"):
            self.assertIn(f"      - {ident} |", doing)

    def test_a_second_run_changes_nothing(self):
        upkeep.archive_finished(self.ws, TODAY)
        before = self.snapshot()
        self.assertEqual((0, []), upkeep.archive_finished(self.ws, TODAY))
        self.assertEqual(before, self.snapshot())

    def test_what_open_work_names_again_comes_back(self):
        upkeep.archive_finished(self.ws, TODAY)
        self.assertIn("E-002", self.sides()[1])
        lw.write_entries(self.ws, "tasks", [{"title": "Bill in CAD", "acceptance": ["follows D-003 and rests on E-002"]}])
        upkeep.archive_finished(self.ws, TODAY)
        left, past = self.sides()
        self.assertIn("E-002", left)
        self.assertNotIn("E-002", past)
        self.assertIn("D-001", past, "what another decision replaced stays where it went")

    def test_an_archived_finding_a_standing_decision_rests_on_is_still_due_for_review(self):
        import evidence_review

        record = self.ws / "TASKS.yml"
        text = record.read_text(encoding="utf-8")
        record.write_text(text.replace("Invoices in CAD", "Invoices in CAD, per E-002")
                          .replace("nobody needs it now", "nobody needs it now; type=assumption; review=2026-11-01"),
                          encoding="utf-8", newline="\n")
        upkeep.archive_finished(self.ws, TODAY)
        self.assertIn("E-002", self.sides()[1], "no open task, gate or question names it")
        self.assertIn("D-003", self.sides()[0], "the decision that rests on it is 90 days old and still in force")
        self.assertEqual(["E-002"], [entry["id"] for entry in evidence_review.due_in_play(self.ws, today=TODAY.isoformat())],
                         "so its review date is still named at a session start")

    def test_a_decision_in_the_archive_still_decides(self):
        import chain_router
        import plan_reconcile

        counted = len(chain_router._decisions(self.ws))
        upkeep.archive_finished(self.ws, TODAY)
        asked = {d.id: d for d in doubts.parse(self.ws)}
        self.assertEqual(("resolved", "D-007"), (asked["DQ-005"].status, asked["DQ-005"].superseded_by))
        self.assertEqual(["DQ-001", "DQ-003"], sorted(d.id for d in doubts.blocking_doubts(self.ws)))
        self.assertEqual("D-002", plan_reconcile.superseded_map(self.ws).get("D-001"))
        self.assertEqual(counted, len(chain_router._decisions(self.ws)), "a chain counts the decisions of both files")
        self.assertEqual(1, len(lw.find(self.ws, "D-003")))

    def test_a_finished_task_is_kept_short(self):
        upkeep.archive_finished(self.ws, TODAY)
        past = (self.ws / "TASKS_ARCHIVE.yml").read_text(encoding="utf-8")
        self.assertIn("  - id: TASK-001\n    title: Old work\n    status: done\n    acceptance:\n      - it works\n"
                      "    verified_by: V-0001-aaaaaa\n", past)
        self.assertNotIn("priority", past)

    def test_the_line_says_what_moved_and_nothing_when_nothing_did(self):
        self.assertEqual(f"upkeep: {len(GONE)} finished entries moved to TASKS_ARCHIVE.yml", upkeep.run(self.ws, today=TODAY))
        self.assertEqual("", upkeep.run(self.ws, today=TODAY))

    def test_what_a_killed_write_left_is_swept_once_it_is_old(self):
        old, new = self.ws / ".TASKS.yml.4242.part", self.ws / ".TASKS_ARCHIVE.yml.4243.part"
        for part in (old, new):
            part.write_text("half a record\n", encoding="utf-8")
        os.utime(old, (0, 0))
        upkeep.archive_finished(self.ws, TODAY)
        self.assertEqual((False, True), (old.exists(), new.exists()), "one a write may still be on is left")

    def test_an_unattended_run_moves_nothing(self):
        before = self.snapshot()
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):
            self.assertEqual("", upkeep.run(self.ws, today=TODAY))
        self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()
