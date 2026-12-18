"""The record of a scope as text: nothing is lost in a round trip, and a note is one bounded line."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import task_file as tf

RECORD = tf.header() + """  - id: RRE-120
    title: Discount applies to the invoice total
    status: in_progress
    acceptance:
    - total reflects the discount
    - "rounding: half up"
    blocked_by: [RRE-118, DQ-044]
    note: kept short
    doubts:
      - "DQ-044 | 2026-12-09 | open | Price rule for bundles?; default=sum of parts; ask=finance"
  - id: RRE-121
    title: Other
    status: todo
"""


def first_task(text: str) -> str:
    return tf.body(text, "tasks").split("  - id: RRE-121")[0]


class Parts(unittest.TestCase):
    def test_a_file_cut_at_its_keys_joins_to_the_same_text(self):
        text = tf.put_scalar(RECORD, "progress", "PRD drafted")
        self.assertEqual("".join(piece for _, piece in tf.parts(text)), text)
        self.assertEqual([key for key, _ in tf.parts(text)], ["", "progress", "tasks"])

    def test_only_the_first_line_makes_a_record(self):
        self.assertTrue(tf.is_record(RECORD))
        self.assertFalse(tf.is_record("tasks:\n  - id: TASK-001\n    note: " + tf.MARK + "\n"))
        self.assertFalse(tf.is_record("tasks:\n# " + tf.MARK + "\n"), "below the first key it is text")
        self.assertFalse(tf.is_record(""))

    def test_a_line_somebody_left_above_the_mark_does_not_unmake_a_record(self):
        for above in ("\n", "---\n", "# edited by hand\n", "<<<<<<< HEAD\n", "\ufeff", "\n\n# note\n---\n"):
            with self.subTest(above=above):
                self.assertTrue(tf.is_record(above + RECORD))

    def test_a_new_key_goes_where_the_order_puts_it(self):
        text = tf.put_body(RECORD, "evidence", "  - E-1 | 2026-12-01 | active | a finding\n")
        text = tf.put_body(text, "gates", "  G-BUILD-01:\n    name: Build\n    status: blocked\n")
        text = tf.put_scalar(text, "next", "compile the tasks")
        self.assertEqual([key for key, _ in tf.parts(text)], ["", "next", "gates", "evidence", "tasks"])

    def test_an_emptied_list_leaves_no_key_but_tasks_stays(self):
        text = tf.put_body(RECORD, "decisions", "  - D-1 | 2026-12-01 | active | x\n")
        self.assertNotIn("decisions:", tf.put_body(text, "decisions", ""))
        self.assertIn("tasks:\n", tf.put_body(text, "tasks", ""))
        self.assertEqual(tf.put_scalar(tf.put_scalar(RECORD, "progress", "x"), "progress", ""), RECORD)

    def test_a_scalar_with_a_colon_comes_back_as_it_was_given(self):
        text = tf.put_scalar(RECORD, "progress", 'API done: 3 of 4 "routes"')
        self.assertEqual(tf.scalar(text, "progress"), 'API done: 3 of 4 "routes"')


class Notes(unittest.TestCase):
    def test_a_note_is_one_line_with_its_tails(self):
        line = tf.make_note("DQ-044", "2026-12-09", "open", "Price rule\nfor bundles?", default="sum of parts", ask="finance")
        self.assertEqual(line, "DQ-044 | 2026-12-09 | open | Price rule for bundles?; default=sum of parts; ask=finance")
        note = tf.parse_note(tf.quote(line), "doubts", "RRE-120")
        self.assertEqual((note.id, note.date, note.status, note.claim), ("DQ-044", "2026-12-09", "open", "Price rule for bundles?"))
        self.assertEqual((note.tail("default"), note.tail("ask"), note.tail("why")), ("sum of parts", "finance", ""))
        self.assertEqual(note.line, line)

    def test_a_note_over_the_limit_is_refused_not_cut(self):
        with self.assertRaises(ValueError) as raised:
            tf.make_note("D-1", "2026-12-09", "active", "x" * (tf.NOTE_MAX + 1))
        self.assertIn(str(tf.NOTE_MAX), str(raised.exception))
        self.assertTrue(tf.make_note("D-1", "2026-12-09", "active", "x" * tf.NOTE_MAX))

    def test_text_cannot_smuggle_a_field_or_a_column(self):
        for bad in ({"claim": "fine; blocking=no"}, {"claim": "fine", "default": "x; blocking=no"}, {"claim": ""}):
            with self.assertRaises(ValueError):
                tf.make_note("DQ-1", "2026-12-09", "open", bad.pop("claim"), **bad)
        with self.assertRaises(ValueError):
            tf.make_note("DQ-1 | resolved", "2026-12-09", "open", "fine")
        with self.assertRaises(ValueError):
            tf.make_note("DQ-1", "2026-12-09", "open", "fine", owner="me")

    def test_a_pipe_in_the_text_stays_text(self):
        note = tf.parse_note(tf.make_note("E-1", "2026-12-09", "active", "a | b | c"))
        self.assertEqual((note.status, note.text), ("active", "a | b | c"))

    def test_a_freely_written_line_is_kept_as_text(self):
        note = tf.parse_note("round to 2 decimals", "decisions")
        self.assertEqual((note.id, note.text, note.line), ("", "round to 2 decimals", "round to 2 decimals"))

    def test_an_answer_is_a_tail_of_its_own_and_the_others_stay(self):
        note = tf.parse_note("DQ-044 | 2026-12-09 | open | Price rule?; default=sum of parts; ask=finance")
        line = tf.with_status(note, "resolved", answer="per  item")
        self.assertEqual(line, "DQ-044 | 2026-12-09 | resolved | Price rule?; default=sum of parts; ask=finance; answer=per item")
        again = tf.parse_note(line)
        self.assertEqual(again.tails(), {"default": "sum of parts", "ask": "finance", "answer": "per item"})
        # A second answer replaces the first where it stands; an empty one takes the tail out.
        self.assertEqual(tf.parse_note(tf.with_status(again, "resolved", answer="per bundle")).tails(),
                         {"default": "sum of parts", "ask": "finance", "answer": "per bundle"})
        self.assertEqual(tf.parse_note(tf.with_status(again, "open", answer="")).tails(), {"default": "sum of parts", "ask": "finance"})
        with self.assertRaises(ValueError):
            tf.with_status(note, "resolved", answer="y" * tf.NOTE_MAX)

    def test_a_line_somebody_wrote_too_long_can_still_change_its_status(self):
        note = tf.parse_note("DQ-9 | 2026-12-09 | open | " + "x" * (tf.NOTE_MAX + 50) + "; blocking=yes")
        self.assertTrue(tf.with_status(note, "resolved").startswith("DQ-9 | 2026-12-09 | resolved | xxx"))
        answered = tf.with_status(note, "resolved", answer="one more word")
        self.assertTrue(answered.endswith("; blocking=yes; answer=one more word"), "a long question can still be answered")
        again = tf.with_status(tf.parse_note(answered), "resolved", answer="another word")
        self.assertTrue(again.endswith("; blocking=yes; answer=another word"))
        with self.assertRaisesRegex(ValueError, "what is added"):
            tf.with_status(note, "resolved", answer="y" * tf.NOTE_MAX)
        short = tf.parse_note("DQ-8 | 2026-12-09 | open | " + "x" * (tf.NOTE_MAX - 10))
        with self.assertRaises(ValueError):
            tf.with_status(short, "resolved", answer="this would take the line over its limit")

    def test_a_line_with_no_date_keeps_its_id(self):
        line = tf.make_note("DQ-7", "", "open", "Which region?", default="eu-west")
        self.assertEqual("DQ-7 | | open | Which region?; default=eu-west", line)
        for written in (line, "DQ-7 |  | open | Which region?; default=eu-west", tf.quote(line)):
            note = tf.parse_note(written, "doubts")
            self.assertEqual(("DQ-7", "", "open", "Which region?", "eu-west"),
                             (note.id, note.date, note.status, note.claim, note.tail("default")), written)

    def test_quote_and_unquote_are_inverse(self):
        for value in ("plain words", "a: b", 'say "hi"', "back\\slash", "ends:", "trailing #not a comment", "-dash first"):
            self.assertEqual(tf.unquote(tf.quote(value)), value)
        self.assertEqual(tf.quote("plain words"), "plain words")
        self.assertEqual(tf.unquote("'it''s'"), "it's")


class Blocks(unittest.TestCase):
    def test_lists_read_in_every_form_they_are_written(self):
        block = first_task(RECORD)
        depth = tf.field_depth(block)
        self.assertEqual(depth, 4)
        self.assertEqual(tf.items(block, "acceptance", depth), ["total reflects the discount", "rounding: half up"])
        self.assertEqual(tf.items(block, "blocked_by", depth), ["RRE-118", "DQ-044"])
        self.assertEqual(tf.items(block, "decisions", depth), [])
        self.assertEqual([n.id for n in tf.notes_of(block, depth, task="RRE-120")], ["DQ-044"])

    def test_a_gate_in_mapping_form_has_its_fields_one_level_in(self):
        self.assertEqual(tf.field_depth("  G-BUILD-01:\n    name: Build\n"), 4)
        self.assertEqual(tf.field_depth("- id: G-BUILD-01\n  name: Build\n"), 2)

    def test_a_list_is_added_replaced_and_taken_out(self):
        block = first_task(RECORD)
        one = tf.put_items(block, "decisions", 4, ["D-101 | 2026-12-10 | active | round to 2 decimals"])
        self.assertTrue(one.rstrip("\n").endswith("      - D-101 | 2026-12-10 | active | round to 2 decimals"))
        two = tf.put_items(one, "decisions", 4, ["D-101 | 2026-12-10 | superseded | round to 2 decimals", "D-102 | 2026-12-11 | active | round: half up"])
        self.assertEqual(len(tf.items(two, "decisions", 4)), 2)
        self.assertIn('      - "D-102 | 2026-12-11 | active | round: half up"\n', two)
        self.assertEqual(tf.put_items(two, "decisions", 4, []), block)

    def test_an_item_written_over_several_lines_is_one_item_and_stays_as_written(self):
        block = ("  - id: T-1\n    title: Pricing\n    status: todo\n    decisions:\n"
                 "      # what finance asked for\n"
                 '      - "D-101 | 2026-12-10 | active | Per seat for every clinic that signs before March,\n'
                 '        and per visit after that; supersedes=D-100"\n'
                 "      - >-\n        D-102 | 2026-12-11 | active | Card only\n"
                 "    evidence:\n      - kind: load test\n        path: reports/load.md\n      - kind: review\n"
                 "    owner: mira\n")
        whole = "D-101 | 2026-12-10 | active | Per seat for every clinic that signs before March, and per visit after that; supersedes=D-100"
        self.assertEqual([whole, "D-102 | 2026-12-11 | active | Card only"], tf.items(block, "decisions", 4))
        self.assertEqual("D-100", tf.parse_note(tf.items(block, "decisions", 4)[0]).tail("supersedes"), "the second line is read too")
        self.assertEqual(["kind: load test", "kind: review"], tf.items(block, "evidence", 4))
        added = tf.put_items(block, "decisions", 4, [*tf.items(block, "decisions", 4), "D-103 | 2026-12-12 | active | In CAD"])
        self.assertEqual(block.replace("    evidence:\n", "      - D-103 | 2026-12-12 | active | In CAD\n    evidence:\n"), added,
                         "every line that was there is still there, and the new item is one line")
        found = tf.put_items(added, "evidence", 4, [*tf.items(added, "evidence", 4), "E-9 | 2026-12-12 | active | p95 is 80 ms"])
        self.assertIn("      - kind: load test\n        path: reports/load.md\n      - kind: review\n"
                      "      - E-9 | 2026-12-12 | active | p95 is 80 ms\n    owner: mira\n", found)
        changed = tf.put_items(block, "decisions", 4, [whole.replace("| active |", "| superseded |"), tf.items(block, "decisions", 4)[1]])
        self.assertIn("      # what finance asked for\n", block)
        self.assertIn("      - >-\n        D-102 | 2026-12-11 | active | Card only\n", changed, "the one not changed keeps its lines")
        self.assertEqual("superseded", tf.parse_note(tf.items(changed, "decisions", 4)[0]).status)

    def test_the_scope_s_own_list_keeps_what_was_written_in_and_below_it(self):
        text = (tf.header().removesuffix("tasks:\n") + "decisions:\n  # pricing decisions\n"
                '  - "D-001 | 2026-12-01 | active | Per seat,\n    for every clinic"\n'
                "# reviewed by finance in December\nx-owner: mira\ndoubts:\n  - DQ-001 | 2026-12-01 | open | Which clinic?\ntasks:\n")
        added = tf.put_list(text, "decisions", [*tf.items(text, "decisions", 0), "D-002 | 2026-12-02 | active | In CAD"])
        self.assertEqual(text.replace("# reviewed by", "  - D-002 | 2026-12-02 | active | In CAD\n# reviewed by"), added)
        self.assertEqual(text.replace('decisions:\n  # pricing decisions\n  - "D-001 | 2026-12-01 | active | Per seat,\n    for every clinic"\n', ""),
                         tf.put_list(text, "decisions", []), "an emptied list takes its own lines and no others")
        bare = tf.header()
        self.assertIn("decisions:\n  - D-001 | 2026-12-01 | active | A\ntasks:\n", tf.put_list(bare, "decisions", ["D-001 | 2026-12-01 | active | A"]))

    def test_a_scalar_is_replaced_alone(self):
        text = (tf.header().removesuffix("tasks:\n") + "progress: PRD drafted\n# said by the founder\nx-owner: mira\nTeam: platform\n"
                "next: wire the\n  total\ntasks:\n")
        self.assertEqual(text.replace("progress: PRD drafted\n", "progress: API done\n"), tf.put_scalar(text, "progress", "API done"))
        self.assertEqual(text.replace("next: wire the\n  total\n", "next: ship\n"), tf.put_scalar(text, "next", "ship"))
        gone = tf.put_scalar(text, "progress", "")
        self.assertEqual(text.replace("progress: PRD drafted\n", ""), gone)
        self.assertEqual("", tf.scalar(gone, "progress"))

    def test_the_rest_of_the_block_is_untouched_by_an_edit(self):
        block = first_task(RECORD)
        changed = tf.put_field(tf.put_items(block, "doubts", 4, []), "progress", 4, "API done; UI pending")
        for line in block.splitlines():
            if "DQ-044 |" not in line and "doubts:" not in line:
                self.assertIn(line, changed.splitlines())
        self.assertEqual(tf.put_field(changed, "progress", 4, ""), tf.put_items(block, "doubts", 4, []))

    def test_a_field_reads_as_one_line_however_it_was_written(self):
        block = ("  - id: T-1\n    progress: |\n      API done.\n\n      UI pending.\n    next: wire the\n      total\n"
                 '    blocker: "tax: missing"\n    note: >-\n      folded\n      text\n    acceptance:\n      - one\n'
                 "    blocked_by: [T-0]\n")
        self.assertEqual("API done. UI pending.", tf.one_line(block, "progress", 4))
        self.assertEqual("wire the total", tf.one_line(block, "next", 4))
        self.assertEqual("tax: missing", tf.one_line(block, "blocker", 4))
        self.assertEqual("folded text", tf.one_line(block, "note", 4))
        for name in ("acceptance", "blocked_by", "owner"):
            self.assertIsNone(tf.one_line(block, name, 4), name)
        self.assertEqual(["    progress: |", "      API done.", "", "      UI pending."], tf.lines_of(block, "progress", 4))
        self.assertEqual([], tf.lines_of(block, "owner", 4))

    def test_a_new_field_goes_before_the_comment_that_opens_what_follows(self):
        block = "- id: T-1\n  title: First\n  status: todo\n\n# ---- phase two\n"
        self.assertEqual("- id: T-1\n  title: First\n  status: todo\n  progress: half way\n\n# ---- phase two\n",
                         tf.put_field(block, "progress", 2, "half way"))
        listed = tf.put_items(block, "decisions", 2, ["D-1 | 2026-12-10 | active | round up"])
        self.assertEqual("- id: T-1\n  title: First\n  status: todo\n  decisions:\n    - D-1 | 2026-12-10 | active | round up\n"
                         "\n# ---- phase two\n", listed)
        own = "- id: T-1\n  title: First\n  # a comment of its own\n"
        self.assertTrue(tf.put_field(own, "progress", 2, "half way").endswith("  # a comment of its own\n  progress: half way\n"))

    def test_an_id_leaves_an_id_list_and_an_empty_list_leaves_the_block(self):
        block = first_task(RECORD)
        self.assertIn("    blocked_by: [RRE-118]\n", tf.drop_id(block, "blocked_by", 4, "dq-044"))
        self.assertNotIn("blocked_by", tf.drop_id(tf.drop_id(block, "blocked_by", 4, "DQ-044"), "blocked_by", 4, "RRE-118"))
        self.assertEqual(tf.drop_id(block, "blocked_by", 4, "TASK-999"), block)

    def test_a_finished_task_keeps_what_it_was_and_what_proved_it(self):
        block = tf.put_field(tf.put_field(first_task(RECORD), "progress", 4, "all done"), "verified_by", 4, "V-0412")
        block = tf.put_items(block, "proof", 4, ["2026-12-12 | V-0412 | 14 tests passed | ab12cd3"])
        kept = tf.compact(block)
        for wanted in ("- id: RRE-120", "title:", "status:", "acceptance:", "rounding: half up", "DQ-044", "proof:", "V-0412"):
            self.assertIn(wanted, kept)
        for dropped in ("blocked_by:", " progress:"):
            self.assertNotIn(dropped, kept)
        self.assertEqual(tf.compact(kept), kept)


if __name__ == "__main__":
    unittest.main()
