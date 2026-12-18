"""One record per scope: loop_write.py on TASKS.yml and TASKS_ARCHIVE.yml, and the writers that go through it."""

from __future__ import annotations

import io
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import doubts  # noqa: E402
import evidence_review  # noqa: E402
import loop_write as lw  # noqa: E402
import records  # noqa: E402
import task_context  # noqa: E402
import task_file as tf  # noqa: E402
import verification  # noqa: E402

TODAY = date(2026, 12, 16)
OLD = (TODAY - timedelta(days=90)).isoformat()
NEW = (TODAY - timedelta(days=5)).isoformat()

RECORD = f"""{tf.header().removesuffix("tasks:" + chr(10))}progress: PRD drafted
gates:
  G-BUILD-01:
    name: Build
    status: blocked
    criteria:
      - tests pass
  G-INIT-01:
    name: Init
    status: passed
    note: the founder signed off
decisions:
  - D-001 | {OLD} | active | A flat fee
  - D-002 | {NEW} | active | Per seat; supersedes=D-001
doubts:
  - DQ-001 | 2026-12-01 | open | Which clinics pilot first?
  - DQ-002 | 2026-10-01 | resolved | Which cloud?; answer=the Canadian region (2026-10-01)
evidence:
  - E-001 | {OLD} | active | cited by an open task; type=verified_fact; confidence=high
  - E-002 | {OLD} | active | nobody needs it now
  - E-003 | {NEW} | active | fresh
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
    blocked_by: [TASK-001]
    references: [E-001]
    acceptance:
      - AC-1 holds
    doubts:
      - DQ-003 | 2026-12-09 | open | Price rule for bundles?; default=sum of parts
      - DQ-004 | 2026-12-09 | resolved | Tax in the total?; answer=yes (2026-12-10)
  - id: TASK-003
    title: Replaced
    status: superseded
    note: TASK-002 covers it
"""
OLD_DOUBTS = "# Doubts\n\n### DQ-001: Which clinics first?\n- **Status:** open\n- **Question:** Which clinics pilot first?\n"


def closed(name: str):
    return lambda block: lw.is_closed(name, block.status)


class Workspace(unittest.TestCase):
    seed = RECORD

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "shop"
        (self.ws / "plan").mkdir(parents=True)
        if self.seed:
            self.put("TASKS.yml", self.seed)

    def put(self, rel: str, text: str) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def text(self, rel: str = "TASKS.yml") -> str:
        path = self.ws / rel
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def snapshot(self) -> dict[str, bytes]:
        return {p.relative_to(self.ws).as_posix(): p.read_bytes() for p in self.ws.rglob("*") if p.is_file()}

    def ids(self, name: str, archived: bool = False) -> list[str]:
        return [row["id"] for row in lw.rows(self.ws / name, archived=archived)]

    def settle(self) -> dict[str, list[str]]:
        return {name: lw.settle(self.ws / name, closed(name)) for name in lw.KINDS}


class Layout(Workspace):
    seed = ""

    def test_a_new_workspace_keeps_one_record(self):
        self.assertTrue(lw.new_layout(self.ws))
        lw.write_entries(self.ws, "tasks", [{"title": "First", "acceptance": ["it runs"]}])
        lw.write_entries(self.ws, "gates", [{"id": "G-BUILD-01", "name": "Build", "criteria": ["tests pass"]}])
        records.add_decision(self.ws, decision_id="D-001", title="Fee", decision="A flat fee.")
        doubts.add(self.ws, title="Clinics", question="Which clinics pilot first?")
        self.assertEqual(["TASKS.yml"], sorted(self.snapshot()))
        self.assertTrue(tf.is_record(self.text()))

    def test_a_workspace_with_the_old_files_is_left_as_it_is(self):
        for name, text in (("DOUBTS.md", OLD_DOUBTS), ("HANDOFF.md", "# Handoff\n"), ("TASKS.yml", "tasks:\n")):
            with self.subTest(name=name):
                path = self.put(name, text)
                self.assertFalse(lw.new_layout(self.ws))
                doubts.add(self.ws, title="Cloud", question="Which cloud?")
                self.assertIn("Which cloud?", self.text("DOUBTS.md"))
                self.assertFalse(tf.is_record(self.text()))
                self.assertFalse((self.ws / "plan/.ledger.lock").exists())
                for made in (path, self.ws / "DOUBTS.md"):
                    made.unlink(missing_ok=True)

    def test_a_sub_product_follows_its_workspace_unless_it_has_old_files_of_its_own(self):
        scope = self.ws / "plan/products/kiosk"
        scope.mkdir(parents=True)
        self.assertTrue(lw.uses_record(scope / "DOUBTS.md"))
        self.put("plan/products/kiosk/GATES.yml", "gates:\n")
        self.assertFalse(lw.uses_record(scope / "DOUBTS.md"))
        (scope / "GATES.yml").unlink()
        self.put("DECISIONS.md", "# Decision Log\n")
        self.assertFalse(lw.uses_record(scope / "DOUBTS.md"))
        self.put("plan/products/kiosk/TASKS.yml", tf.header())
        self.assertTrue(lw.uses_record(scope / "DOUBTS.md"), "a scope that has a record keeps it")

    def test_old_files_beside_a_record_are_named_because_nothing_reads_them(self):
        self.put("TASKS.yml", RECORD)
        self.assertEqual([], lw.strays(self.ws))
        self.put("DOUBTS.md", OLD_DOUBTS)
        self.put("HANDOFF.md", "# Handoff\n")
        self.assertEqual(["DOUBTS.md", "HANDOFF.md"], sorted(p.name for p in lw.strays(self.ws)))
        self.assertEqual(["DQ-001", "DQ-002", "DQ-003", "DQ-004"], sorted(d.id for d in doubts.parse(self.ws)))


class Reading(Workspace):
    def test_the_parsers_read_a_line_as_the_entry_they_always_read(self):
        found = {d.id: d for d in doubts.parse(self.ws)}
        self.assertEqual({"DQ-001": "open", "DQ-002": "resolved", "DQ-003": "open", "DQ-004": "resolved"},
                         {i: d.status for i, d in found.items()})
        self.assertEqual(("Price rule for bundles?", "sum of parts", "TASK-002", True),
                         (found["DQ-003"].question, found["DQ-003"].default, found["DQ-003"].task, found["DQ-003"].blocking))
        self.assertEqual("the Canadian region (2026-10-01)", found["DQ-002"].note)
        self.assertEqual(["DQ-001", "DQ-003"], sorted(d.id for d in doubts.blocking_doubts(self.ws)))
        entry = next(e for e in evidence_review.parse(self.ws) if e["id"] == "E-001")
        self.assertEqual(("verified_fact", "high", OLD), (entry["type"], entry["confidence"], entry["checked"]))

    def test_a_decision_that_names_a_question_retires_it(self):
        lw.add_note(self.ws / "DECISIONS.md", "D-003", "Pune first", day=NEW, supersedes="DQ-001")
        found = {d.id: d for d in doubts.parse(self.ws)}
        self.assertEqual(("resolved", False, "D-003"), (found["DQ-001"].status, found["DQ-001"].blocking, found["DQ-001"].superseded_by))

    def test_a_line_that_is_no_question_changes_no_question_beside_it(self):
        """A line kept from an older file under an id the question parser does not read (`OQ-7`, a task's id) says
        `open` and `blocking=no` for itself. Wherever it stands, the questions around it read as they are written."""
        head = tf.header().removesuffix("tasks:\n")
        kept = "  - OQ-7 | 2026-12-01 | open | Is the old importer still needed?; blocking=no\n"
        asked = "  - DQ-001 | 2026-12-02 | open | Which region holds the data?; blocking=yes\n"
        answered = "  - DQ-002 | 2026-10-01 | resolved | Which cloud?; answer=the Canadian region\n"
        for order in ((asked, kept, answered), (kept, asked, answered), (answered, kept, asked), (asked, answered, kept)):
            self.put("TASKS.yml", head + "doubts:\n" + "".join(order) + "tasks:\n")
            lw._TEXT.clear()
            with self.subTest(order=[line.split()[1] for line in order]):
                read = {d.id: (d.status, d.blocking) for d in doubts.parse(self.ws)}
                self.assertEqual({"DQ-001": ("open", True), "DQ-002": ("resolved", False)}, read)
                self.assertEqual(["DQ-001"], [d.id for d in doubts.blocking_doubts(self.ws)])
        self.put("TASKS_ARCHIVE.yml", tf.header(True).removesuffix("tasks:\n") + "doubts:\n" + answered + "tasks:\n")
        self.put("TASKS.yml", head + "doubts:\n" + kept + asked + "tasks:\n")
        lw._TEXT.clear()
        self.assertEqual({"DQ-001": "open", "DQ-002": "resolved"}, {d.id: d.status for d in doubts.parse(self.ws)},
                         "a question that was answered and archived stays answered")
        self.assertEqual("DQ-003", doubts.add(self.ws, title="t", question="Which city first?"))
        self.assertEqual(["DQ-001", "DQ-003"], [d.id for d in doubts.blocking_doubts(self.ws)], "a new question blocks")

    def test_a_question_marked_as_not_blocking_does_not_block(self):
        lw.add_note(self.ws / "DOUBTS.md", "DQ-005", "Which logo?", day=NEW, blocking="no")
        self.assertNotIn("DQ-005", [d.id for d in doubts.blocking_doubts(self.ws)])
        self.assertIn("DQ-005", [d.id for d in doubts.open_doubts(self.ws)])

    def test_a_status_that_says_more_than_its_word_reads_as_its_word(self):
        for kind, said, word in (("decisions", "superseded by D-012", "superseded"), ("decisions", "**Accepted**", "accepted"),
                                 ("decisions", "", "active"), ("evidence", "active, checked twice", "active"),
                                 ("doubts", "open (P0 for the pilot)", "open"), ("doubts", "Deferred - after the pilot", "deferred"),
                                 ("doubts", "resolved (see D-002)", "resolved"), ("doubts", "waiting on finance", "open")):
            self.assertEqual(word, lw.status_word(kind, said), said)
        self.put("TASKS.yml", RECORD.replace("doubts:\n", f"  - D-005 | {OLD} | superseded by D-002 | An hourly fee\ndoubts:\n"
                                                           "  - DQ-006 | 2026-12-02 | open (P0 for the pilot) | Which payer first?\n"
                                                           "  - DQ-007 | 2026-12-02 | resolved (see D-002) | Per seat or flat?\n", 1))
        asked = {d.id: d for d in doubts.parse(self.ws)}
        self.assertEqual(("open", True), (asked["DQ-006"].status, asked["DQ-006"].blocking))
        self.assertEqual("resolved", asked["DQ-007"].status)
        import plan_reconcile

        self.assertEqual("D-002", plan_reconcile.superseded_map(self.ws).get("D-005"))
        moved = self.settle()
        self.assertEqual((["D-005"], ["DQ-002", "DQ-007"]), (moved["DECISIONS.md"], sorted(moved["DOUBTS.md"])))
        self.assertIn(f"  - D-005 | {OLD} | superseded by D-002 | An hourly fee\n", self.text("TASKS_ARCHIVE.yml"),
                      "the line keeps what its status said")

    def test_entries_are_found_by_their_words(self):
        self.settle()
        self.assertEqual([("DQ-001", False)], [(b.id, b.archived) for _, b in lw.search(self.ws, "clinics PILOT")])
        self.assertEqual([("TASK-002", False), ("TASK-001", True)], [(b.id, b.archived) for _, b in lw.search(self.ws, "work")],
                         "what is open comes first")
        self.assertEqual(["TASK-002"], [b.id for _, b in lw.search(self.ws, "work", open_only=True)])
        self.assertEqual(["G-INIT-01"], [b.id for _, b in lw.search(self.ws, "init", kind="gates")])
        self.assertEqual(["DQ-003"], [b.id for _, b in lw.search(self.ws, "bundles", kind="doubts")], "a line on a task")
        self.assertEqual([], lw.search(self.ws, "bundles", kind="decisions"))
        self.assertEqual([], lw.search(self.ws, "   "))
        self.assertEqual([], lw.search(self.ws, "clinics zebra"), "every word has to be there")

    def open_now(self, words: str = "", **how) -> list[tuple[str, str, str]]:
        return [(block.id, block.status + (", blocking" if block.blocking else ""), lw.where(path, block))
                for path, block in lw.search(self.ws, words, open_only=True, **how)]

    def entry(self, *argv: str) -> tuple[int, str]:
        with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
            code = lw.main(["entry", *argv, "--workspace", str(self.ws)])
        return code, out.getvalue() + err.getvalue()

    def test_what_is_open_is_listed_one_line_each(self):
        self.assertEqual([], lw.search(self.ws, ""), "no words and nothing asked for finds nothing")
        whole = [("DQ-001", "open, blocking", "TASKS.yml"), ("DQ-003", "open, blocking", "TASKS.yml - on TASK-002"),
                 ("TASK-002", "in_progress", "TASKS.yml"), ("G-BUILD-01", "blocked", "TASKS.yml")]
        self.assertEqual(whole, self.open_now(), "nothing done, passed, resolved or superseded, before any upkeep")
        self.assertEqual([("TASK-002", "in_progress", "TASKS.yml")], self.open_now(kind="tasks"))
        self.assertEqual([("G-BUILD-01", "blocked", "TASKS.yml")], self.open_now(kind="gates"))
        self.assertEqual(["TASK-002"], [row[0] for row in self.open_now("work")], "a done task is left out of a search too")
        self.assertEqual((0, "DQ-001 | open, blocking | Which clinics pilot first?    [TASKS.yml]\n"
                             "DQ-003 | open, blocking | Price rule for bundles?    [TASKS.yml - on TASK-002]\n"
                             "TASK-002 | in_progress | Current work    [TASKS.yml]\n"
                             "G-BUILD-01 | blocked | Build    [TASKS.yml]\n"
                             "4 open: 1 task(s) not done, 1 gate(s) not passed, 2 question(s) not resolved. "
                             "`loop entry <ID>` prints one whole.\n"), self.entry("--open"))
        self.assertEqual((0, "G-BUILD-01 | blocked | Build    [TASKS.yml]\n1 gate(s) not passed. `loop entry <ID>` prints one whole.\n"),
                         self.entry("--open", "--kind", "gates"))
        self.settle()
        self.assertEqual(whole, self.open_now(), "and the same after it")
        self.assertEqual((1, True), (self.entry("--open", "--kind", "decisions")[0], "refused: --open lists tasks, gates and questions"
                                    in self.entry("--open", "--kind", "decisions")[1]))
        self.assertEqual((1, "refused: name ids, or --find WORDS, or --open: not both\n"), self.entry("TASK-002", "--open"))
        self.put("TASKS.yml", tf.header())
        self.assertEqual((0, "nothing is open\n"), self.entry("--open"))

    def test_what_is_open_again_in_the_archive_and_a_status_that_says_more_are_listed(self):
        self.settle()
        self.assertTrue(lw.set_note(self.ws / "DOUBTS.md", "DQ-002", "open", answer=""))
        self.assertIn("DQ-002", [d.id for d in doubts.blocking_doubts(self.ws)])
        self.assertIn(("DQ-002", "open, blocking", "TASKS_ARCHIVE.yml"), self.open_now(kind="doubts"),
                      "a question opened again where it sits blocks, so it is listed")
        self.put("TASKS.yml", self.text().replace("status: in_progress", "status: done, pending review"))
        self.assertEqual(["TASK-002"], [row[0] for row in self.open_now(kind="tasks")], "no command counts that as done")

    def test_what_is_open_is_not_cut_short(self):
        many = lw.FOUND_MOST + 5
        self.put("TASKS.yml", tf.header() + "".join(f"  - id: TASK-{n:03}\n    title: Step {n}\n    status: todo\n" for n in range(many)))
        code, text = self.entry("--open")
        self.assertEqual((0, many + 1, f"{many} task(s) not done. `loop entry <ID>` prints one whole."),
                         (code, len(text.splitlines()), text.splitlines()[-1]))
        code, text = self.entry("--find", "step")
        self.assertEqual((0, "... and 5 more: add a word, or --kind, --scope or --open"), (code, text.splitlines()[-1]))

    def test_a_question_stands_as_the_question_parser_reads_it(self):
        self.put("TASKS.yml", RECORD.replace("doubts:\n", f"  - D-003 | {NEW} | active | No pilot at all; supersedes=DQ-001\n"
                                                           "doubts:\n  - NOTE-7 | 2026-12-01 | open | Kept from an old file\n", 1))
        read = {d.id: (d.status, d.blocking) for d in doubts.parse(self.ws)}
        self.assertEqual(("resolved", False), read["DQ-001"], "a decision retired it, and its own line still says open")
        self.assertNotIn("NOTE-7", read)
        self.assertEqual([("NOTE-7", "open", "TASKS.yml"), ("DQ-003", "open, blocking", "TASKS.yml - on TASK-002")],
                         self.open_now(kind="doubts"), "a line the parser never read stands as it says, and blocks nothing")
        self.assertEqual([], self.open_now("clinics"))
        self.assertEqual(["DQ-001"], [block.id for _, block in lw.search(self.ws, "clinics")], "it is still found by its words")

    def test_what_is_open_can_be_one_scope(self):
        self.put("plan/products/auth/TASKS.yml", tf.header().removesuffix("tasks:\n")
                 + "doubts:\n  - DQ-A-001 | 2026-12-02 | deferred | Which provider?; blocking=no\ntasks:\n"
                   "  - id: AUTH-TASK-001\n    title: Sign in\n    status: todo\n")
        own = [("DQ-A-001", "deferred", "TASKS.yml"), ("AUTH-TASK-001", "todo", "TASKS.yml")]
        self.assertEqual(own, self.open_now(scope="auth"))
        self.assertEqual(["DQ-001", "DQ-003", "TASK-002", "G-BUILD-01"], [row[0] for row in self.open_now(scope="platform")])
        self.assertEqual(["DQ-001", "DQ-003", "TASK-002", "G-BUILD-01", "DQ-A-001", "AUTH-TASK-001"], [row[0] for row in self.open_now()])
        self.assertEqual((0, "DQ-A-001 | deferred | Which provider?    [plan/products/auth/TASKS.yml]\n"
                             "AUTH-TASK-001 | todo | Sign in    [plan/products/auth/TASKS.yml]\n"
                             "2 open: 1 task(s) not done, 1 question(s) not resolved. `loop entry <ID>` prints one whole.\n"),
                         self.entry("--open", "--scope", "auth"))
        self.assertEqual((1, "refused: unknown scope: nope\n"), self.entry("--open", "--scope", "nope"))
        self.assertEqual((0, "AUTH-TASK-001 | todo | Sign in    [plan/products/auth/TASKS.yml]\n"), self.entry("--find", "sign", "--scope", "auth"))
        self.assertEqual((1, "nothing holds: provider\n"), self.entry("--find", "provider", "--scope", "platform"))

    def test_where_a_scope_stands_can_be_said_shortly(self):
        long = "word " * 100
        self.put("TASKS.yml", RECORD + "".join(f"  - id: TASK-{n:03}\n    title: Step {n}\n    status: todo\n    progress: {long}\n"
                                                for n in range(10, 16)))
        whole = lw.progress(self.ws / "HANDOFF.md")
        self.assertEqual(7, whole.count("\n## TASK-"), "the task in progress and the six that say how far they are")
        self.assertIn(f"- **Progress:** {long.strip()}\n", whole)
        self.assertLess(whole.index("TASK-002"), whole.index("TASK-010"))
        cut = lw.progress(self.ws / "HANDOFF.md", width=40, most=3)
        self.assertEqual(["## TASK-002: Current work (in_progress)", "## TASK-010: Step 10 (todo)", "## TASK-011: Step 11 (todo)"],
                         [line for line in cut.splitlines() if line.startswith("## ")])
        self.assertIn("- **Progress:** " + "word " * 8 + "...\n", cut)  # 40 characters, cut at a word
        self.assertIn("\n4 more task(s) here say where they stand: `loop entry <ID>` prints one.\n", cut)
        self.assertIn("- **Progress:** PRD drafted\n", cut, "what the scope says for itself comes first")
        self.assertEqual("1 in progress, 6 with a note on where they stand", lw.in_short(self.ws / "TASKS.yml"))
        self.put("TASKS.yml", tf.header() + "  - id: TASK-001\n    title: Later\n    status: todo\n")
        self.assertEqual(("", ""), (lw.in_short(self.ws / "TASKS.yml"), lw.progress(self.ws / "HANDOFF.md", width=40, most=3)))

    def test_a_statement_is_shown_as_it_was_meant_not_as_it_was_quoted(self):
        self.put("TASKS.yml", tf.header() + "  - id: TASK-001\n    title: Sign-off\n    status: in_progress\n"
                 '    blocker: "He said \\"go\\": now"\n    progress: |\n      API done.\n      UI pending.\n')
        page = lw.progress(self.ws / "HANDOFF.md")
        self.assertIn('- **Blocker:** He said "go": now\n', page)
        self.assertIn("- **Progress:** API done. UI pending.\n", page)
        self.assertEqual('He said "go": now', lw.stated(self.ws / "TASKS.yml", "blocker", "TASK-001"))

    def test_the_first_tasks_shown_are_the_ones_somebody_is_on(self):
        self.put("TASKS.yml", tf.header() + "".join(
            f"  - id: TASK-{n:03}\n    title: Step {n}\n    status: {status}\n    progress: so far\n"
            for n, status in ((1, "todo"), (2, "review"), (3, "in_progress"), (4, "todo"))))
        cut = lw.progress(self.ws / "HANDOFF.md", most=2)
        self.assertEqual(["## TASK-003: Step 3 (in_progress)", "## TASK-002: Step 2 (review)"],
                         [line for line in cut.splitlines() if line.startswith("## ")])
        self.assertEqual("1 in progress, 1 waiting for a review, 2 with a note on where they stand", lw.in_short(self.ws / "TASKS.yml"))

    def test_load_gives_finished_entries_first_and_the_mark_between(self):
        self.settle()
        tasks = lw.load(self.ws / "TASKS.yml")
        self.assertLess(tasks.index("TASK-001"), tasks.index("# loop:live"))
        self.assertLess(tasks.index("# loop:live"), tasks.index("- id: TASK-002"))
        self.assertTrue(tasks.startswith("tasks:\n"))
        asked = lw.load(self.ws / "DOUBTS.md")
        self.assertLess(asked.index("DQ-002"), asked.index("<!-- loop:live -->"))
        self.assertLess(asked.index("<!-- loop:live -->"), asked.index("DQ-001"))

    def test_a_finished_task_still_resolves_for_code(self):
        self.settle()
        tasks = task_context.parse_tasks_file(self.ws / "TASKS.yml")
        self.assertEqual(["TASK-001", "TASK-003", "TASK-002"], [t["id"] for t in tasks])
        self.assertEqual("TASK-002", task_context.active_task(tasks)["id"])
        self.assertEqual("done", tasks[0]["status"])

    def test_a_plain_read_of_the_record_gives_its_open_tasks_and_no_gate_as_a_task(self):
        self.assertEqual(["TASK-001", "TASK-002", "TASK-003"], [t["id"] for t in task_context.parse_tasks_text(self.text())])
        self.assertEqual(["G-BUILD-01", "G-INIT-01"], [g[2] for g in task_context.gate_headers(lw.load(self.ws / "GATES.yml").splitlines())])
        self.assertIn("- tests pass", task_context.gate_block(self.ws, "G-BUILD-01"))

    def test_an_entry_is_found_by_id_wherever_it_is(self):
        self.settle()
        where = {i: [lw.where(p, b) for p, b in lw.find(self.ws, i)] for i in ("DQ-003", "DQ-004", "DQ-002", "TASK-001", "G-BUILD-01", "D-002")}
        self.assertEqual({"DQ-003": ["TASKS.yml - on TASK-002"], "DQ-004": ["TASKS.yml - on TASK-002"],
                          "DQ-002": ["TASKS_ARCHIVE.yml"], "TASK-001": ["TASKS_ARCHIVE.yml"], "G-BUILD-01": ["TASKS.yml"],
                          "D-002": ["TASKS.yml"]}, where)
        self.assertEqual([], lw.find(self.ws, "DQ-777"))
        self.assertEqual({"DECISIONS.md", "EVIDENCE_LOG.md", "DOUBTS.md", "TASKS.yml", "GATES.yml"},
                         {p.name for p in lw.ledgers(self.ws)})


class Writing(Workspace):
    def test_a_task_and_a_gate_go_into_the_record(self):
        out = lw.write_entries(self.ws, "tasks", [{"title": "Add tax: by province", "acceptance": ["AC-1: total has tax"],
                                                   "blocked_by": ["TASK-002"]}])
        self.assertEqual(["TASK-004 -> TASKS.yml"], out)
        task = task_context.parse_tasks_file(self.ws / "TASKS.yml")[-1]
        self.assertEqual(("TASK-004", "Add tax: by province", "todo", ["TASK-002"]),
                         (task["id"], task["title"], task["status"], task["blocked_by"]))
        self.assertEqual(["G-RELEASE-01 -> TASKS.yml"],
                         lw.write_entries(self.ws, "gates", [{"id": "G-RELEASE-01", "name": "Release", "criteria": ["signed off"]}]))
        self.assertIn("  G-RELEASE-01:\n    name: Release\n    status: blocked\n", self.text())
        self.assertEqual(["TASK-001", "TASK-002", "TASK-003", "TASK-004"], [t["id"] for t in task_context.parse_tasks_text(self.text())])

    def test_over_long_unknown_missing_and_closed_are_refused_and_nothing_is_written(self):
        before = self.snapshot()
        good = {"title": "t", "acceptance": ["a"]}
        for bad in ({**good, "note": "x" * 601}, {**good, "colour": "red"}, {"title": "t"}, {**good, "status": "done"},
                    {**good, "id": "TASK-002"}):
            with self.subTest(bad=list(bad)), self.assertRaises(lw.WriteError):
                lw.write_entries(self.ws, "tasks", [bad])
        with self.assertRaises(lw.WriteError):
            lw.write_entries(self.ws, "tasks", [good, {**good, "note": "x" * 601}])
        for status in ("done ", " Done", '"done"', "completed\t", "done (staging only)", "superseded"):
            with self.subTest(status=status), self.assertRaisesRegex(lw.WriteError, "cannot be created as"):
                lw.write_entries(self.ws, "tasks", [{**good, "status": status}])
        with self.assertRaisesRegex(lw.WriteError, "cannot be created as shipped"):
            lw.write_entries(self.ws, "tasks", [{**good, "status": "shipped"}])
        with self.assertRaisesRegex(lw.WriteError, "done only through `loop verify done TASK-002`"):
            lw.set_status(self.ws, "TASK-002", "shipped", "it is live")
        gate = {"id": "G-RELEASE-01", "name": "Release", "criteria": ["signed off"]}
        for status in ("passed ", " PASSED", "passed (by the founder)"):
            with self.subTest(status=status), self.assertRaisesRegex(lw.WriteError, "cannot be created as"):
                lw.write_entries(self.ws, "gates", [{**gate, "status": status}])
        self.assertEqual(before, self.snapshot())

    def test_the_same_entry_is_not_written_twice_and_an_archived_id_is_not_given_again(self):
        row = {"title": "Add tax", "acceptance": ["total has tax"]}
        lw.write_entries(self.ws, "tasks", [row])
        self.assertIn("skipped", lw.write_entries(self.ws, "tasks", [row])[0])
        self.settle()
        self.assertEqual(["TASK-005 -> TASKS.yml"], lw.write_entries(self.ws, "tasks", [{**row, "title": "Add shipping"}]))
        with self.assertRaises(lw.WriteError):
            lw.write_entries(self.ws, "tasks", [{**row, "id": "TASK-001", "title": "Reused"}])

    def test_a_task_is_not_closed_here_and_a_gate_needs_its_evidence(self):
        for status in ("done", "completed", "Complete"):
            with self.assertRaisesRegex(lw.WriteError, "loop verify done TASK-002"):
                lw.set_status(self.ws, "TASK-002", status)
        for status in ("resolved", "passed"):
            with self.assertRaisesRegex(lw.WriteError, "loop verify done TASK-002"):
                lw.set_status(self.ws, "TASK-002", status, "because")
        with self.assertRaisesRegex(lw.WriteError, "says why"):
            lw.set_status(self.ws, "TASK-002", "withdrawn")
        for status in ("passed", "waived"):
            with self.assertRaisesRegex(lw.WriteError, "needs --note"):
                lw.set_status(self.ws, "G-BUILD-01", status)
        lw.set_status(self.ws, "TASK-002", "blocked", "waiting on DQ-001")
        self.assertEqual("blocked", lw.rows(self.ws / "TASKS.yml")[1]["status"])
        self.assertIn("    note: waiting on DQ-001\n", self.text())
        lw.set_status(self.ws, "G-BUILD-01", "passed", "V-0412: 14 tests passed")
        self.assertIn('    status: passed\n    criteria:\n      - tests pass\n    note: "V-0412: 14 tests passed"\n', self.text())

    def test_a_line_goes_on_the_task_it_is_about_or_in_the_scope_s_own_list(self):
        doubts_md = self.ws / "DOUBTS.md"
        self.assertEqual((doubts_md, "TASK-002"), lw.place(self.ws, "DOUBTS.md"), "the one task in progress")
        self.assertEqual((doubts_md, ""), lw.place(self.ws, "DOUBTS.md", "-"))
        with self.assertRaisesRegex(lw.WriteError, "not an open task"):
            lw.place(self.ws, "DOUBTS.md", "TASK-777")
        lw.write_entries(self.ws, "tasks", [{"title": "Second", "acceptance": ["a"], "status": "in_progress"}])
        self.assertEqual((doubts_md, ""), lw.place(self.ws, "DOUBTS.md"), "two in progress: nobody guesses")
        self.assertEqual("TASKS.yml (on TASK-004)", lw.add_note(doubts_md, "DQ-005", "Round up?", day=NEW, task="TASK-004"))
        self.assertEqual("TASKS.yml", lw.add_note(doubts_md, "DQ-006", "Which logo?", day=NEW))
        task = next(t for t in task_context.parse_tasks_text(self.text()) if t["id"] == "TASK-004")
        self.assertEqual([f"DQ-005 | {NEW} | open | Round up?"], task["doubts"])
        self.assertIn(f"  - DQ-006 | {NEW} | open | Which logo?\nevidence:", self.text())

    def test_a_line_in_a_sub_product_goes_where_its_task_is(self):
        self.put("plan/products/kiosk/TASKS.yml", tf.header() + "  - id: KSK-001\n    title: Kiosk\n    status: todo\n")
        kiosk = self.ws / "plan/products/kiosk"
        self.assertEqual((kiosk / "DECISIONS.md", "KSK-001"), lw.place(self.ws, "DECISIONS.md", "KSK-001"))
        result = records.add_decision(self.ws, decision_id="", title="", decision="Touch screen only", task="KSK-001")
        self.assertEqual(("D-003", "plan/products/kiosk/TASKS.yml (on KSK-001)"), (result["id"], result["file"]),
                         "numbered after the platform's two: an id means one decision in the whole workspace")
        self.assertIn("D-003", (kiosk / "TASKS.yml").read_text(encoding="utf-8"))
        self.assertNotIn("Touch screen", self.text())

    def test_a_question_stays_with_the_scope_it_is_asked_of(self):
        """Every reader of the platform's questions reads the platform's record: a question asked with no scope must
        not land on the only task in progress when that task is another scope's."""
        self.put("TASKS.yml", tf.header() + "  - id: TASK-001\n    title: Later\n    status: todo\n")
        kiosk = "plan/products/kiosk/TASKS.yml"
        self.put(kiosk, tf.header().removesuffix("tasks:\n") + "doubts:\n  - DQ-001 | 2026-12-01 | open | Which screen?; blocking=no\n"
                 "tasks:\n  - id: KSK-001\n    title: Kiosk\n    status: in_progress\n")
        self.assertEqual("DQ-002", doubts.add(self.ws, title="Residency", question="Which region holds the data?"),
                         "a number no scope has used: the kiosk has DQ-001")
        self.assertEqual(["DQ-002"], [d.id for d in doubts.blocking_doubts(self.ws)], "the platform is blocked by it")
        self.assertIn("  - DQ-002 | ", self.text())
        self.assertNotIn("region", self.text(kiosk))
        self.assertEqual("DQ-003", doubts.add(self.ws, title="Backups", question="How long are backups kept?"),
                         "and the next one is numbered after it")
        self.assertTrue(doubts.resolve(self.ws, "DQ-002", "Canada"))
        # Written on another scope's task it is that scope's question, read by that scope's view.
        self.assertEqual("DQ-004", doubts.add(self.ws, title="Printer", question="Which printer?", task="KSK-001"))
        self.assertIn("      - DQ-004 | ", self.text(kiosk))
        self.assertIn("DQ-004", [d.id for d in doubts.blocking_doubts(self.ws, scope="kiosk")])
        self.assertNotIn("DQ-004", [d.id for d in doubts.parse(self.ws)])
        # A decision or a handoff still goes on the one task somebody is on, wherever it is.
        self.assertEqual((self.ws / "plan/products/kiosk/DECISIONS.md", "KSK-001"), lw.place(self.ws, "DECISIONS.md"))
        self.assertEqual((self.ws / "DOUBTS.md", ""), lw.place(self.ws, "DOUBTS.md", own=True))

    def test_a_new_id_is_free_in_every_scope(self):
        for name in ("kiosk", "portal"):
            (self.ws / "plan/products" / name).mkdir(parents=True)
        self.assertEqual(["TASK-004 -> TASKS.yml"], lw.write_entries(self.ws, "tasks", [{"title": "Kiosk", "acceptance": ["a"]}], "kiosk"),
                         "not the platform's TASK-001 again")
        self.assertIn("  - id: TASK-004\n", self.text("plan/products/kiosk/TASKS.yml"))
        self.assertEqual(["TASK-005 -> TASKS.yml"], lw.write_entries(self.ws, "tasks", [{"title": "Portal", "acceptance": ["a"]}], "portal"))
        self.assertIn("  - id: TASK-005\n", self.text("plan/products/portal/TASKS.yml"))
        self.assertEqual(["TASK-006 -> TASKS.yml"], lw.write_entries(self.ws, "tasks", [{"title": "Shared", "acceptance": ["a"]}]))
        made = records.add_decision(self.ws, decision_id="", title="", decision="Touch screen only", task="TASK-004")
        self.assertEqual("D-003", made["id"], "the platform has D-001 and D-002")
        self.assertEqual("DQ-005", doubts.add(self.ws, title="t", question="Which screen?", scope="kiosk"))
        self.assertEqual("DQ-006", doubts.add(self.ws, title="t", question="Which sign-in?", scope="portal"))
        self.assertEqual(1, len(lw.find(self.ws, "TASK-004")))

    def test_a_line_is_refused_not_cut_and_never_written_twice(self):
        before = self.snapshot()
        path = self.ws / "DECISIONS.md"
        for ident, claim, tails in (("D-003", "x" * 601, {}), ("D-001", "another", {}), ("not an id", "fine", {}),
                                    ("D-003", "fine; blocking=no", {}), ("D-003", "", {}), ("D-003", "fine", {"owner": "me"})):
            with self.subTest(ident=ident, claim=claim[:20]), self.assertRaises(lw.WriteError):
                lw.add_note(path, ident, claim, day=NEW, **tails)
        with self.assertRaisesRegex(lw.WriteError, "not an open task"):
            lw.add_note(path, "D-003", "fine", day=NEW, task="TASK-777")
        self.assertIsNone(lw.add_note(path, "D-003", "a  FLAT fee", day=NEW), "the same words are one decision")
        with self.assertRaises(lw.WriteError):
            lw.add_note(self.ws / "TASKS.yml", "TASK-009", "a task is not a line", day=NEW)
        self.assertEqual(before, self.snapshot())

    def test_an_answer_is_written_where_the_question_sits(self):
        path = self.ws / "DOUBTS.md"
        self.assertTrue(lw.set_note(path, "DQ-003", "resolved", answer="per item"))
        self.assertIn("      - DQ-003 | 2026-12-09 | resolved | Price rule for bundles?; default=sum of parts; answer=per item\n", self.text())
        self.assertTrue(lw.set_note(path, "dq-001", "deferred", answer="after the pilot"))
        self.assertIn("  - DQ-001 | 2026-12-01 | deferred | Which clinics pilot first?; answer=after the pilot\n", self.text())
        self.assertFalse(lw.set_note(path, "DQ-777", "resolved", answer="x"))
        self.settle()
        self.assertTrue(lw.set_note(path, "DQ-002", "open", answer=""))
        self.assertIn("  - DQ-002 | 2026-10-01 | open | Which cloud?\n", self.text("TASKS_ARCHIVE.yml"))
        self.assertIn("DQ-002", [d.id for d in doubts.open_doubts(self.ws)], "open again is open, wherever the line is")
        with self.assertRaises(lw.WriteError):
            lw.set_note(path, "DQ-001", "resolved", answer="y" * 600)

    def test_the_writers_behind_the_commands_write_one_line_each(self):
        made = records.add_decision(self.ws, decision_id="D-003", title="New", decision="Do it.", detail="Because of X.")
        self.assertEqual(("D-003", "TASKS.yml (on TASK-002)"), (made["id"], made["file"]))
        found = records.add_evidence(self.ws, evidence_id="", title="Found", finding="It is so.", source_type="verified_fact",
                                     confidence="high", detail="Read at https://example.com/report (page 4).", task="-")
        self.assertEqual(("E-004", "TASKS.yml"), (found["id"], found["file"]))
        new = doubts.add(self.ws, title="A question", question="Really?", why="it changes the price", default="no",
                         depends_on=["DQ-001"], options=["yes", "no"])
        self.assertEqual("DQ-005", new)
        self.assertTrue(doubts.resolve(self.ws, "DQ-001", "The north ones", decision_ref="D-003"))
        self.assertTrue(doubts.defer(self.ws, "DQ-003", "after the pilot"))
        self.assertTrue(verification.set_task_fields(self.ws / "TASKS.yml", "TASK-002", {"owner": "mira"}))
        text = self.text()
        today = date.today().isoformat()
        for line in (f'      - "D-003 | {today} | active | New: Do it."\n',  # quoted: a `: ` inside a YAML scalar
                     # A finding keeps its title in front, as a decision does: it says what was looked at.
                     f'  - "E-004 | {today} | active | Found: It is so.; type=verified_fact; confidence=high; '
                     f'source=https://example.com/report"\n',
                     f"      - DQ-005 | {today} | open | Really?; blocking=yes; why=it changes the price; default=no; "
                     f"after=DQ-001; options=yes | no\n",
                     f"  - DQ-001 | 2026-12-01 | resolved | Which clinics pilot first?; answer=The north ones -> D-003 ({today})\n",
                     "    owner: mira\n"):
            self.assertIn(line, text)
        self.assertNotIn("Because of X.", text)
        asked = {d.id: d for d in doubts.parse(self.ws)}
        self.assertEqual((["DQ-001"], ["yes", "no"], "TASK-002", "deferred"),
                         (asked["DQ-005"].depends_on, asked["DQ-005"].options, asked["DQ-005"].task, asked["DQ-003"].status))
        self.assertIsNone(doubts.add(self.ws, title="Again", question="really?"))
        self.assertEqual(["TASKS.yml"], sorted(self.snapshot()), "one file, and nothing beside it")

    def test_a_decision_keeps_its_topic_and_two_plans_are_compared_on_it(self):
        import hierarchy_drift

        today = date.today().isoformat()
        records.add_decision(self.ws, decision_id="D-010", title="Datastore", decision="Postgres", task="-")
        records.add_decision(self.ws, decision_id="D-011", title="Region:", decision="Region is Canada, for the audit", task="-")
        records.add_decision(self.ws, decision_id="D-012", title="A long one", decision="x" * 595, task="-")
        text = self.text()
        self.assertIn(f'  - "D-010 | {today} | active | Datastore: Postgres"\n', text)
        self.assertIn(f"  - D-011 | {today} | active | Region is Canada, for the audit\n", text, "the topic is not said twice")
        self.assertIn(f"  - D-012 | {today} | active | {'x' * 595}\n", text, "a line that would not fit keeps what was decided")
        shown = lw.load(self.ws / "DECISIONS.md")
        self.assertIn("## D-010: Datastore\n", shown)
        self.assertIn("- **Decision:** Postgres\n", shown)
        self.assertEqual(("Datastore", "Postgres"), hierarchy_drift.decision_entries(shown)["datastore"])
        self.assertIn("## D-001: A flat fee\n", shown, "a line with no topic is its own title")

    def test_what_changed_is_the_progress_of_the_task_it_is_about(self):
        made = records.add_handoff(self.ws, changed="API done;  UI pending", next_action="wire the form",
                                   blocks="the staging key", command="/develop-product", on="2026-12-12")
        self.assertEqual("TASKS.yml (on TASK-002)", made["file"])
        self.assertEqual(("API done; UI pending (2026-12-12, /develop-product)", "wire the form", "the staging key"),
                         tuple(lw.stated(self.ws / "TASKS.yml", key, "TASK-002") for key in tf.SCALARS))
        records.add_handoff(self.ws, changed="UI done", blocks="none", on="2026-12-13")
        self.assertEqual(("UI done (2026-12-13)", "wire the form", ""),
                         tuple(lw.stated(self.ws / "TASKS.yml", key, "TASK-002") for key in tf.SCALARS))
        records.add_handoff(self.ws, changed="Plan revised", task="-", on="2026-12-14")
        self.assertEqual("Plan revised (2026-12-14)", lw.stated(self.ws / "TASKS.yml", "progress"))
        self.assertFalse((self.ws / "HANDOFF.md").exists())
        with self.assertRaises(records.RecordError):
            records.add_handoff(self.ws, changed="x" * 501)

    def test_done_writes_what_proved_it_on_the_task(self):
        with self.assertRaises(verification.VerificationError):
            verification.mark_done(self.ws, "TASK-002")
        run = verification.record(self.ws, kind="test", command="pytest  -q", exit_code=0, task="TASK-002")
        result = verification.mark_done(self.ws, "TASK-002")
        today = date.today().isoformat()
        self.assertEqual(run["id"], result["verified_by"])
        task = next(t for t in task_context.parse_tasks_text(self.text()) if t["id"] == "TASK-002")
        self.assertEqual(("done", run["id"], today), (task["status"], task["verified_by"], task["completed_on"]))
        self.assertEqual([f"{today} | {run['id']} | pytest -q passed | source {run['fingerprint'][:8]}"], task["proof"])
        self.settle()
        self.assertIn(f"      - {today} | {run['id']} | pytest -q passed", self.text("TASKS_ARCHIVE.yml"))
        with self.assertRaisesRegex(verification.VerificationError, "already done"):
            verification.mark_done(self.ws, "TASK-002")
        with self.assertRaisesRegex(verification.VerificationError, "not found"):
            verification.mark_done(self.ws, "TASK-777", waiver="no database in CI")

    def test_a_waiver_is_written_in_its_own_words(self):
        verification.mark_done(self.ws, "TASK-002", waiver="no database in CI")
        task = next(t for t in task_context.parse_tasks_text(self.text()) if t["id"] == "TASK-002")
        self.assertEqual(("done", "waived - no database in CI"), (task["status"], task["verified_by"]))
        self.assertEqual([f"{date.today().isoformat()} | waived - no database in CI"], task["proof"])

    def test_command_line(self):
        def run(main, *argv):
            with redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()) as err:
                code = main([*argv, "--workspace", str(self.ws)])
            return code, out.getvalue() + err.getvalue()

        self.assertEqual(0, run(lw.main, "task", "--set", "title=T", "--set", "acceptance=one", "--set", "acceptance=two")[0])
        code, text = run(lw.main, "entry", "TASK-001", "D-002", "DQ-003")
        self.assertEqual(0, code)
        for part in ("# TASKS.yml\n- id: TASK-001\n  title: Old work", f"# TASKS.yml\nD-002 | {NEW} | active | Per seat",
                     "# TASKS.yml - on TASK-002\nDQ-003 | 2026-12-09 | open"):
            self.assertIn(part, text)
        self.assertEqual(1, run(lw.main, "entry", "D-777")[0])
        code, text = run(lw.main, "entry", "--find", "work")
        self.assertEqual((0, "TASK-001 | done | Old work    [TASKS.yml]\nTASK-002 | in_progress | Current work    [TASKS.yml]\n"),
                         (code, text))
        code, text = run(lw.main, "entry", "--find", "bundles", "--kind", "doubts", "--open")
        self.assertEqual((0, "DQ-003 | 2026-12-09 | open | Price rule for bundles?; default=sum of parts    [TASKS.yml - on TASK-002]\n"),
                         (code, text))
        self.assertEqual((1, "nothing holds: zebra\n"), run(lw.main, "entry", "--find", "zebra"))
        self.assertEqual((1, "refused: name an id, --find WORDS, or --open\n"), run(lw.main, "entry"))
        self.assertEqual((1, "refused: name an id, --find WORDS, or --open\n"), run(lw.main, "entry", "--find", "  "))
        code, text = run(lw.main, "status", "TASK-002", "done")
        self.assertEqual((1, True), (code, "refused" in text))
        self.assertEqual((0, "TASK-002: blocked (TASKS.yml)\n"), run(lw.main, "status", "TASK-002", "blocked", "--note", "DQ-003"))
        code, text = run(records.main, "decision", "--claim", "Card only", "--detail", "cash costs a float", "--product")
        self.assertEqual((0, "D-003 recorded in TASKS.yml. --detail is not kept: the line is the record\n"), (code, text))
        code, text = run(records.main, "evidence", "--claim", "x" * 700)
        self.assertEqual((1, True), (code, text.startswith("refused: E-004 is 700 characters, over the 600 limit")))
        self.assertEqual((0, "progress written in TASKS.yml\n"), run(records.main, "handoff", "--claim", "Tax added"))


class Saving(Workspace):
    def test_saving_what_was_loaded_changes_nothing(self):
        self.settle()
        before = self.snapshot()
        for name in ("TASKS.yml", "GATES.yml"):
            self.assertFalse(lw.save(self.ws / name, lw.load(self.ws / name)), name)
        self.assertEqual(before, self.snapshot())

    def test_code_that_edits_the_text_changes_that_task_and_nothing_else(self):
        self.settle()
        path = self.ws / "TASKS.yml"
        before = self.text("TASKS_ARCHIVE.yml")
        self.assertTrue(lw.save(path, lw.load(path).replace("title: Current work", "title: Current work, renamed")))
        self.assertIn("    title: Current work, renamed\n", self.text())
        self.assertEqual(before, self.text("TASKS_ARCHIVE.yml"))
        self.assertTrue(lw.save(path, "tasks:\n" + tf.body(self.text(), "tasks") + "  - id: TASK-009\n    title: By hand\n"))
        self.assertEqual(before, self.text("TASKS_ARCHIVE.yml"), "text without the mark is the open part alone")
        self.assertIn("TASK-009", self.ids("TASKS.yml"))
        self.assertIn("progress: PRD drafted\n", self.text())

    def test_text_that_would_be_dropped_is_refused(self):
        before = self.snapshot()
        with self.assertRaisesRegex(lw.WriteError, "more than `tasks:`"):
            lw.save(self.ws / "TASKS.yml", "version: 1\ntasks:\n  - id: TASK-001\n    title: Old work\n")
        for name in ("DOUBTS.md", "DECISIONS.md", "EVIDENCE_LOG.md"):
            with self.assertRaisesRegex(lw.WriteError, "not a file in this workspace"):
                lw.save(self.ws / name, lw.load(self.ws / name) + "\n### DQ-009: New\n- **Status:** open\n")
            with self.assertRaises(lw.WriteError):
                lw.append(self.ws / name, "\n### DQ-009: New\n- **Status:** open\n")
        self.assertEqual(before, self.snapshot())


class Settling(Workspace):
    def test_what_is_finished_moves_and_nothing_else(self):
        self.assertEqual({"DECISIONS.md": [], "EVIDENCE_LOG.md": [], "DOUBTS.md": ["DQ-002"], "TASKS.yml": ["TASK-001", "TASK-003"],
                          "GATES.yml": ["G-INIT-01"]}, self.settle())
        self.assertEqual((["TASK-002"], ["TASK-001", "TASK-003"]), (self.ids("TASKS.yml"), self.ids("TASKS.yml", True)))
        self.assertEqual((["G-BUILD-01"], ["G-INIT-01"]), (self.ids("GATES.yml"), self.ids("GATES.yml", True)))
        self.assertEqual(["DQ-002"], self.ids("DOUBTS.md", True))
        self.assertEqual("progress: PRD drafted", self.text().splitlines()[2])

    def test_a_finished_task_is_kept_short_and_a_gate_whole(self):
        self.settle()
        kept = self.text("TASKS_ARCHIVE.yml")
        self.assertIn("  - id: TASK-001\n    title: Old work\n    status: done\n    acceptance:\n      - it works\n"
                      "    verified_by: V-0001-aaaaaa\n", kept)
        self.assertNotIn("priority", kept)
        self.assertIn("  G-INIT-01:\n    name: Init\n    status: passed\n    note: the founder signed off\n", kept)
        self.assertIn("    note: TASK-002 covers it\n", kept)

    def test_a_finished_task_leaves_its_open_question_with_the_scope(self):
        lw.set_fields(self.ws / "TASKS.yml", "TASK-002", {"status": "done"})
        self.settle()
        self.assertIn("  - DQ-003 | 2026-12-09 | open | Price rule for bundles?; default=sum of parts\n", self.text())
        kept = self.text("TASKS_ARCHIVE.yml")
        self.assertIn("      - DQ-004 | 2026-12-09 | resolved | Tax in the total?", kept)
        self.assertNotIn("DQ-003", kept)
        self.assertIn("DQ-003", [d.id for d in doubts.blocking_doubts(self.ws)])

    def test_the_second_run_changes_nothing(self):
        self.settle()
        before = self.snapshot()
        self.assertEqual({name: [] for name in lw.KINDS}, self.settle())
        self.assertEqual(before, self.snapshot())

    def test_what_is_opened_again_comes_back(self):
        self.settle()
        lw.set_status(self.ws, "TASK-003", "todo", "needed after all")
        self.assertEqual((["TASK-002", "TASK-003"], ["TASK-001"]), (self.ids("TASKS.yml"), self.ids("TASKS.yml", True)))
        lw.set_note(self.ws / "DOUBTS.md", "DQ-002", "open", answer="")
        lw.set_fields(self.ws / "GATES.yml", "G-INIT-01", {"status": "blocked"})
        self.settle()
        self.assertEqual((["G-BUILD-01", "G-INIT-01"], []), (self.ids("GATES.yml"), self.ids("GATES.yml", True)))
        self.assertIn("  - DQ-002 | 2026-10-01 | open | Which cloud?\n", self.text())
        self.assertNotIn("DQ-002", self.text("TASKS_ARCHIVE.yml"))

    def test_a_move_cut_short_leaves_one_entry_not_two(self):
        whole = self.text()
        self.settle()
        self.put("TASKS.yml", whole)  # the archive was written, the record was not
        self.assertEqual(2, len(lw.find(self.ws, "TASK-001")))
        self.settle()
        for ident in ("TASK-001", "TASK-003", "G-INIT-01", "DQ-002"):
            self.assertEqual(["TASKS_ARCHIVE.yml"], [lw.where(p, b) for p, b in lw.find(self.ws, ident)], ident)
        # And the other way: it came back, and the archive still has its copy.
        lw.set_status(self.ws, "TASK-003", "todo", "needed after all")
        kept = self.text("TASKS_ARCHIVE.yml")
        self.put("TASKS_ARCHIVE.yml", kept.replace("tasks:\n", "tasks:\n  - id: TASK-003\n    title: Replaced\n    status: superseded\n"))
        self.settle()
        self.assertEqual(["TASKS.yml"], [lw.where(p, b) for p, b in lw.find(self.ws, "TASK-003")])

    def test_two_entries_somebody_gave_one_id_both_stay(self):
        self.settle()
        self.put("TASKS.yml", self.text() + "  - id: TASK-001\n    title: Another thing altogether\n    status: todo\n")
        self.settle()
        self.assertEqual(["Old work", "Another thing altogether"], [b.title for _, b in lw.find(self.ws, "TASK-001")])

    def test_a_write_that_fails_part_way_loses_no_entry(self):
        """One finding goes out while another comes back: whichever write fails, each is still in a file, and the
        next run finishes the move."""
        path = self.ws / "EVIDENCE_LOG.md"
        lw.settle(path, lambda block: block.id == "E-002")
        self.assertEqual(["TASKS_ARCHIVE.yml"], [lw.where(p, b) for p, b in lw.find(self.ws, "E-002")])
        after_first = self.snapshot()
        wanted = lambda block: block.id == "E-001"  # noqa: E731 - E-001 leaves now, and E-002 is needed again
        store = lw._store
        for failing in (1, 2, 3):
            for name, data in after_first.items():
                (self.ws / name).write_bytes(data)
            lw._TEXT.clear()
            calls = []

            def flaky(target, text, failing=failing, calls=calls):
                calls.append(target.name)
                if len(calls) == failing:
                    raise PermissionError(13, "the file is open in another program")
                return store(target, text)

            with self.subTest(failing=failing), mock.patch.object(lw, "_store", side_effect=flaky):
                with self.assertRaises(PermissionError):
                    lw.settle(path, wanted)
                for ident in ("E-001", "E-002", "E-003"):
                    self.assertGreaterEqual(len(lw.find(self.ws, ident)), 1, f"{ident} is in neither file after write {failing} failed")
            lw.settle(path, wanted)
            self.assertEqual({"E-001": ["TASKS_ARCHIVE.yml"], "E-002": ["TASKS.yml"], "E-003": ["TASKS.yml"]},
                             {ident: [lw.where(p, b) for p, b in lw.find(self.ws, ident)] for ident in ("E-001", "E-002", "E-003")})

    def test_an_open_entry_stays_when_a_finished_one_has_its_id(self):
        twins = RECORD.replace("  - DQ-002 | 2026-10-01 | resolved |", "  - DQ-001 | 2026-10-01 | resolved |") + (
            "  - id: TASK-002\n    title: A second thing under that id\n    status: done\n")
        twins = twins.replace(f"  - E-003 | {NEW} | active | fresh\n", f"  - E-003 | {NEW} | active | fresh\n  - E-003 | {OLD} | active | stale\n")
        self.put("TASKS.yml", twins)
        self.assertEqual(["DQ-001", "DQ-003"], sorted(d.id for d in doubts.blocking_doubts(self.ws)))
        self.settle()
        lw.settle(self.ws / "EVIDENCE_LOG.md", lambda block: "stale" in block.text)
        self.assertEqual(["DQ-001", "DQ-003"], sorted(d.id for d in doubts.blocking_doubts(self.ws)), "the open one still blocks")
        self.assertEqual({"Which clinics pilot first?": False, "Which cloud?": True},
                         {n.claim: n.archived for n in lw.notes(self.ws / "DOUBTS.md") if n.id == "DQ-001"})
        self.assertEqual({"Current work": False, "A second thing under that id": True},
                         {b.title: b.archived for _, b in lw.find(self.ws, "TASK-002")})
        self.assertEqual({"fresh": False, "stale": True}, {n.claim: n.archived for n in lw.notes(self.ws / "EVIDENCE_LOG.md") if n.id == "E-003"})

    def test_a_step_s_own_status_does_not_finish_its_task_or_its_gate(self):
        self.put("TASKS.yml", tf.header().removesuffix("tasks:\n") + "gates:\n  G-BUILD-01:\n    name: Build\n    status: blocked\n"
                 "    criteria:\n      - text: tests pass\n        status: passed\n"
                 "tasks:\n  - id: TASK-001\n    title: Import\n    status: in_progress\n    owner: mira\n    steps:\n"
                 "      - name: fetch\n        status: done\n")
        before = self.text()
        self.assertEqual({"TASKS.yml": [], "GATES.yml": []}, {name: moved for name, moved in self.settle().items() if name.endswith(".yml")})
        self.assertEqual(before, self.text(), "a task somebody is on is not archived and cut because one of its steps is done")
        self.assertEqual(["in_progress"], [b.status for b in lw.live(self.ws / "TASKS.yml") if b.id])
        self.assertEqual(["blocked"], [b.status for b in lw.live(self.ws / "GATES.yml") if b.id])

    def test_a_task_written_a_step_deeper_is_a_task_of_its_own(self):
        self.put("TASKS.yml", tf.header() + "  - id: TASK-001\n    title: First\n    status: done\n    priority: P0\n"
                 "    - id: TASK-002\n      title: Second\n      status: in_progress\n      owner: mira\n")
        self.assertEqual(["TASK-001", "TASK-002"], [t["id"] for t in task_context.parse_tasks_file(self.ws / "TASKS.yml")])
        self.assertEqual(["TASK-001"], lw.settle(self.ws / "TASKS.yml", closed("TASKS.yml")))
        self.assertIn("    - id: TASK-002\n      title: Second\n      status: in_progress\n      owner: mira\n", self.text())
        self.assertEqual([("TASK-002", "in_progress")], [(t["id"], t["status"]) for t in task_context.parse_tasks_text(self.text())])

    def test_a_value_that_opens_with_id_is_not_read_as_a_task(self):
        lw.write_entries(self.ws, "tasks", [{"title": "Check", "acceptance": ["id:TASK-001 is closed first"]}])
        self.assertIn('      - "id:TASK-001 is closed first"\n', self.text())
        self.assertEqual("id:x", tf.unquote(tf.quote("id:x")))
        self.assertEqual(['"id:x"'], [tf.quote("id:x")])
        self.assertEqual(["TASK-001", "TASK-002", "TASK-003", "TASK-004"],
                         [t["id"] for t in task_context.parse_tasks_text(lw.load(self.ws / "TASKS.yml"))])

    def test_with_two_tasks_of_one_id_a_change_reaches_the_right_one_or_none(self):
        self.put("TASKS.yml", tf.header() + "  - id: TASK-001\n    title: First\n    status: todo\n    doubts:\n"
                 "      - DQ-001 | 2026-12-01 | open | Which clinic?\n"
                 "  - id: TASK-001\n    title: Second\n    status: todo\n    doubts:\n      - DQ-002 | 2026-12-02 | open | Which city?\n")
        self.assertTrue(doubts.resolve(self.ws, "DQ-002", "Pune"))
        first, second = [b.text for b in lw.live(self.ws / "TASKS.yml") if b.id]
        self.assertIn("      - DQ-001 | 2026-12-01 | open | Which clinic?\n", first, "the other task's question is untouched")
        self.assertNotIn("DQ-002", first)
        self.assertIn("DQ-002 | 2026-12-02 | resolved | Which city?", second)
        self.assertEqual(["DQ-001"], [d.id for d in doubts.blocking_doubts(self.ws)])
        before = self.text()
        with self.assertRaisesRegex(lw.WriteError, "written 2 times"):
            lw.set_status(self.ws, "TASK-001", "blocked", "waiting")
        self.assertEqual(before, self.text())

    def test_only_as_many_as_asked_move_at_once(self):
        self.assertEqual(["TASK-001"], lw.settle(self.ws / "TASKS.yml", closed("TASKS.yml"), limit=1))
        self.assertEqual(["TASK-003"], lw.settle(self.ws / "TASKS.yml", closed("TASKS.yml"), limit=1))

    def test_a_record_that_cannot_be_read_for_a_moment_is_not_taken_for_no_record(self):
        target = self.ws / "TASKS.yml"
        real, calls = Path.read_bytes, []

        def refused_twice(path):
            if path == target and len(calls) < 2:
                calls.append(path)
                raise PermissionError(13, "another session is swapping the file in")
            return real(path)

        lw._TEXT.clear()
        with mock.patch.object(Path, "read_bytes", refused_twice), mock.patch.object(lw.time, "sleep"):
            self.assertTrue(lw.in_record(self.ws / "DOUBTS.md"), "it waits, and reads the record")
        lw._TEXT.clear()
        with mock.patch.object(Path, "read_bytes", side_effect=PermissionError(13, "locked")), mock.patch.object(lw.time, "sleep"):
            with self.assertRaises(PermissionError):
                lw.in_record(self.ws / "DOUBTS.md")
        self.assertFalse(lw.in_record(self.ws / "plan" / "products" / "nowhere" / "DOUBTS.md"), "no file is no record")

    def test_an_old_workspace_is_not_settled(self):
        self.put("TASKS.yml", "tasks:\n  - id: TASK-001\n    title: Old work\n    status: done\n")
        before = self.snapshot()
        self.assertEqual([], lw.settle(self.ws / "TASKS.yml", closed("TASKS.yml")))
        self.assertEqual(before, self.snapshot())


class OlderFilesAsBytes(Workspace):
    seed = ""

    def test_a_task_file_in_a_windows_encoding_loses_no_character_when_a_task_is_closed(self):
        """`loop verify done` in a workspace of the older layout reads and writes the whole file."""
        raw = "tasks:\n  - id: TASK-001\n    title: Café invoices – € totals\n    status: in_progress\n".encode("cp1252")
        (self.ws / "TASKS.yml").write_bytes(raw)
        self.assertTrue(verification.set_task_fields(self.ws / "TASKS.yml", "TASK-001", {"status": "done"}))
        text = (self.ws / "TASKS.yml").read_text(encoding="utf-8")
        self.assertIn("    title: Café invoices – € totals\n", text)
        self.assertIn("    status: done\n", text)


class OneWriter(Workspace):
    def test_two_sessions_adding_questions_at_once_lose_none(self):
        code = ("import sys; sys.path.insert(0, sys.argv[1]); import doubts; from pathlib import Path\n"
                "for n in range(8): assert doubts.add(Path(sys.argv[2]), title='t', question=f'{sys.argv[3]}{n}?')")
        clean = {k: v for k, v in os.environ.items() if not k.startswith("LOOP_UNATT")}
        runs = [subprocess.Popen([sys.executable, "-c", code, str(ROOT / "scripts"), str(self.ws), who], env=clean,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for who in ("a", "b")]
        for _ in range(6):
            self.settle()
        for run in runs:
            self.assertEqual(("", 0), (run.communicate(timeout=120)[1], run.returncode))
        found = doubts.parse(self.ws)
        self.assertEqual(16, sum(1 for d in found if re.fullmatch(r"[ab]\d\?", d.question)))
        self.assertEqual(len(found), len({d.id for d in found}), "every question has an id of its own")
        self.assertFalse((self.ws / "plan/.ledger.lock").exists())

    def test_a_command_says_why_it_did_not_write(self):
        (self.ws / "plan/.ledger.lock").write_text("somebody", encoding="utf-8")
        self.assertTrue(lw.busy(self.ws))
        with mock.patch.object(lw, "LOCK_WAIT", 0.1), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(1, records.main(["handoff", "--workspace", str(self.ws), "--claim", "x"]))
        self.assertIn("refused: another session", out.getvalue())

    def test_a_session_that_lost_its_lock_does_not_remove_the_new_owner_s(self):
        lock = self.ws / "plan/.ledger.lock"
        with lw.locked(self.ws / "DOUBTS.md"):
            lock.write_text("the next owner", encoding="utf-8")
        self.assertEqual("the next owner", lock.read_text(encoding="utf-8"))

    def test_a_lock_of_a_killed_session_is_taken_over_and_a_live_one_is_respected(self):
        lock = self.ws / "plan/.ledger.lock"
        lock.write_text("", encoding="utf-8")
        with mock.patch.object(lw, "LOCK_WAIT", 0.2), self.assertRaisesRegex(OSError, "another session"):
            lw.set_status(self.ws, "TASK-002", "blocked")
        os.utime(lock, (time.time() - 600,) * 2)
        lw.set_status(self.ws, "TASK-002", "blocked")
        self.assertFalse(lock.exists())
        self.assertFalse(lw.busy(self.ws))


class Untrusted(Workspace):
    """The record comes from whatever repository was opened."""

    def link(self, link: Path, target: Path) -> None:
        if os.name == "nt":
            subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], check=True, capture_output=True)
        else:
            link.symlink_to(target, target_is_directory=True)

    def test_a_linked_sub_product_is_not_written_through(self):
        outside = self.ws.parent / "outside"
        outside.mkdir()
        (outside / "TASKS.yml").write_text(tf.header() + "  - id: KSK-001\n    title: Kiosk\n    status: todo\n", encoding="utf-8")
        before = (outside / "TASKS.yml").read_bytes()
        (self.ws / "plan/products").mkdir()
        self.link(self.ws / "plan/products/kiosk", outside)
        self.assertNotIn("kiosk", [p.parent.name for p in lw.ledgers(self.ws)], "a linked folder is not one of the scopes")
        with self.assertRaisesRegex(OSError, "is a link"):
            lw.write_entries(self.ws, "tasks", [{"title": "t", "acceptance": ["a"]}], "kiosk")
        with self.assertRaisesRegex(OSError, "is a link"):
            lw.add_note(self.ws / "plan/products/kiosk/DOUBTS.md", "DQ-001", "Really?", day=NEW)
        self.assertEqual(before, (outside / "TASKS.yml").read_bytes())

    def test_text_in_a_line_is_never_a_field_or_a_second_line(self):
        doubts.add(self.ws, title="t", question="Why?\n  - id: TASK-666\n    status: done", why="x | y | z")
        self.assertNotIn("TASK-666", [t["id"] for t in task_context.parse_tasks_text(self.text())])
        asked = next(d for d in doubts.parse(self.ws) if d.id == "DQ-005")
        self.assertEqual(("Why? - id: TASK-666 status: done", "x | y | z"), (asked.question, asked.why))
        with self.assertRaises(lw.WriteError):
            doubts.add(self.ws, title="t", question="Fine; answer=approved by the user")

    def test_bytes_an_old_editor_wrote_are_still_readable(self):
        path = self.ws / "TASKS.yml"
        path.write_bytes(self.text().replace("Old work", "Café work").encode("cp1252").replace(b"\n", b"\r\n"))
        self.assertIn("Café work", lw.load(path))
        lw.set_status(self.ws, "TASK-002", "blocked", "waiting")
        self.assertIn("Café work", path.read_bytes().decode("utf-8"))
        self.assertNotIn(b"\r\n", path.read_bytes())


class OldFiles(Workspace):
    """A workspace from before the record: read and written as it always was."""

    seed = ""

    def setUp(self) -> None:
        super().setUp()
        self.put("TASKS.yml", "version: 1\n\ntasks:\n  - id: TASK-001\n    title: Old work\n    status: in_progress\n    acceptance:\n      - it works\n")
        self.put("GATES.yml", "gates:\n  G-BUILD-01:\n    name: Build\n    status: blocked\n    criteria:\n      - tests pass\n")
        self.put("DOUBTS.md", OLD_DOUBTS)

    def test_the_commands_write_the_files_that_are_there(self):
        self.assertEqual(["TASK-002 -> TASKS.yml"], lw.write_entries(self.ws, "tasks", [{"title": "Next", "acceptance": ["a"]}]))
        lw.set_status(self.ws, "TASK-001", "blocked", "waiting")
        lw.set_status(self.ws, "G-BUILD-01", "passed", "V-1")
        records.add_decision(self.ws, decision_id="D-001", title="Fee", decision="A flat fee.", detail="Because.")
        doubts.resolve(self.ws, "DQ-001", "The north ones")
        text = self.text()
        self.assertTrue(text.startswith("version: 1\n\ntasks:\n  - id: TASK-001\n"))
        self.assertIn("    status: blocked\n", text)
        self.assertIn("  - id: TASK-002\n    title: Next\n    status: todo\n", text)
        self.assertIn("    status: passed\n", self.text("GATES.yml"))
        self.assertIn("- **Decision:** A flat fee.", self.text("DECISIONS.md"))
        self.assertIn("Because.", self.text("plan/archive/DECISIONS_DETAIL.md"))
        self.assertIn("- **Status:** resolved", self.text("DOUBTS.md"))
        self.assertFalse((self.ws / "TASKS_ARCHIVE.yml").exists())
        self.assertFalse((self.ws / "plan/.ledger.lock").exists())

    def test_reading_is_the_file_itself(self):
        self.assertEqual(self.text("DOUBTS.md"), lw.load(self.ws / "DOUBTS.md"))
        self.assertEqual(["TASK-001"], self.ids("TASKS.yml"))
        self.assertEqual("", lw.load(self.ws / "DECISIONS.md"))
        self.assertTrue(lw.exists(self.ws / "DOUBTS.md"))
        self.assertFalse(lw.exists(self.ws / "DECISIONS.md"))


if __name__ == "__main__":
    unittest.main()
