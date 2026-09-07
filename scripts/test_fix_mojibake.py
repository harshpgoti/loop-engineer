"""A repair that touches correct text is worse than the damage it fixes.

Most of these tests are about what the fixer must NOT change: text that merely looks
like mojibake, and text that is already right.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fix_mojibake as fm  # noqa: E402


class RepairRun(unittest.TestCase):
    def test_repairs_the_arrow_that_started_this(self):
        self.assertEqual("→", fm.repair_run("â†’"))

    def test_repairs_every_sequence_found_in_the_wild(self):
        cases = {
            "â€”": "—",   # em dash
            "â€“": "–",   # en dash
            "â€¦": "…",   # ellipsis
            "Â·": "·",         # middle dot
            "Â§": "§",         # section sign
            "Ã—": "×",         # multiplication sign
        }
        for broken, expected in cases.items():
            self.assertEqual(expected, fm.repair_run(broken), f"failed on {broken!r}")

    def test_repairs_text_encoded_twice(self):
        """`Ã‚Â§` is `§` put through the cycle two times."""
        self.assertEqual("§", fm.repair_run("Ã‚Â§"))

    def test_leaves_correct_text_alone(self):
        for good in ("→", "—", "§", "café", "naïve", "×"):
            self.assertIsNone(fm.repair_run(good), f"would have changed {good!r}")

    def test_a_repair_must_contract(self):
        """Mojibake is an expansion. Anything that grows is a misread, not a fix."""
        for run in ("â†’", "Â§"):
            fixed = fm.repair_run(run)
            self.assertLess(len(fixed), len(run))

    def test_rejects_a_repair_that_yields_control_characters(self):
        """Bytes that decode to a control character were never mojibake text."""
        # U+00C2 U+0081 round-trips to U+0081, which is a control character.
        self.assertIsNone(fm.repair_run("Â"))

    def test_a_lone_high_character_is_never_offered_for_repair(self):
        """The regex is the first guard.

        A single `Ã` in a name is not a run, so it never reaches the repairer -
        which matters because that character plus one more byte often *is* valid
        mojibake, and judging it in isolation would rewrite real text.
        """
        for text in ("Ã", "a Ã b", "Â"):
            fixed, found = fm.repair_text(text)
            self.assertEqual(text, fixed)
            self.assertEqual(0, sum(found.values()))


class RepairText(unittest.TestCase):
    def test_fixes_in_place_without_disturbing_the_rest(self):
        text = "SESSION-START â†’ RECALL â†’ PLAN\n\nplain line\n"
        fixed, found = fm.repair_text(text)
        self.assertEqual("SESSION-START → RECALL → PLAN\n\nplain line\n", fixed)
        self.assertEqual(2, sum(found.values()))

    def test_clean_text_is_returned_unchanged(self):
        text = "# Title\n\nA → B — C § D\n"
        fixed, found = fm.repair_text(text)
        self.assertEqual(text, fixed)
        self.assertEqual(0, sum(found.values()))

    def test_accented_prose_is_untouched(self):
        """Real accents share lead bytes with mojibake and must survive."""
        text = "Montréal café naïve résumé über Ontario\n"
        fixed, _ = fm.repair_text(text)
        self.assertEqual(text, fixed)

    def test_code_fences_and_paths_survive(self):
        text = "`plan/main_plan.md` â†’ `HANDOFF.md`\n"
        fixed, _ = fm.repair_text(text)
        self.assertEqual("`plan/main_plan.md` → `HANDOFF.md`\n", fixed)


class Convergence(unittest.TestCase):
    def test_a_second_pass_finds_nothing(self):
        text = "A â†’ B â€” C\n"
        once, first = fm.repair_text(text)
        twice, second = fm.repair_text(once)
        self.assertEqual(once, twice)
        self.assertGreater(sum(first.values()), 0)
        self.assertEqual(0, sum(second.values()))


class OnDisk(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)

    def test_dry_run_writes_nothing(self):
        p = self.root / "a.md"
        original = "X â†’ Y\n"
        p.write_text(original, encoding="utf-8")
        fm.main(["--root", str(self.root), "--dry-run"])
        self.assertEqual(original, p.read_text(encoding="utf-8"))

    def test_apply_repairs_the_file(self):
        p = self.root / "a.md"
        p.write_text("X â†’ Y\n", encoding="utf-8")
        fm.main(["--root", str(self.root), "--apply"])
        self.assertEqual("X → Y\n", p.read_text(encoding="utf-8"))

    def test_backup_keeps_the_original(self):
        p = self.root / "a.md"
        original = "X â†’ Y\n"
        p.write_text(original, encoding="utf-8")
        fm.main(["--root", str(self.root), "--apply", "--backup"])
        backups = list((self.root / ".loop" / "backups" / "mojibake").rglob("a.md"))
        self.assertEqual(1, len(backups))
        self.assertEqual(original, backups[0].read_text(encoding="utf-8"))

    def test_binary_and_unlisted_suffixes_are_skipped(self):
        p = self.root / "a.bin"
        p.write_bytes(b"\xe2\x80\x94\xff\xfe")
        fm.main(["--root", str(self.root), "--apply"])
        self.assertEqual(b"\xe2\x80\x94\xff\xfe", p.read_bytes())

    def test_the_fixer_never_sweeps_itself(self):
        """Its docstring quotes mojibake deliberately."""
        self.assertIn(Path(fm.__file__).name, fm.SELF)
        names = {p.name for p in fm.candidates(Path(fm.__file__).resolve().parents[1])}
        self.assertNotIn("fix_mojibake.py", names)
        self.assertNotIn("test_fix_mojibake.py", names)


if __name__ == "__main__":
    unittest.main()


class PartialRepairIsRejected(unittest.TestCase):
    """A run cut at the wrong boundary must not be half-decoded.

    `→` damaged twice is eight characters. An earlier bound of six matched only
    seven of them and "repaired" the prefix to `â†` - still mojibake, and now
    unrecoverable, because the tail that would have completed it stayed behind.
    """

    TWICE = "\u00c3\u00a2\u00e2\u20ac\u00a0\u00e2\u20ac\u2122"  # `→` through the cycle twice

    def test_the_full_two_pass_sequence_resolves(self):
        self.assertEqual("\u2192", fm.repair_run(self.TWICE))

    def test_a_truncated_two_pass_sequence_is_refused(self):
        self.assertIsNone(fm.repair_run(self.TWICE[:-1]))

    def test_no_output_of_a_repair_is_itself_mojibake(self):
        text = self.TWICE + " and " + self.TWICE[:-1]
        fixed, _ = fm.repair_text(text)
        for match in fm.RUN.finditer(fixed):
            self.assertIsNone(
                fm.repair_run(match.group(0)),
                f"repair left recoverable mojibake behind: {match.group(0)!r}",
            )


class SloppyCp1252(unittest.TestCase):
    """Damage that mixes cp1252-only characters with bytes cp1252 leaves undefined.

    cp1252 has holes at 0x81, 0x8D, 0x8F, 0x90 and 0x9D, and latin-1 has no `€` or
    `‚`. Real mojibake contains both, so encoding a run with either alone fails and
    the run looks unrepairable. 65 em dashes in the product workspace and every
    `⚠️` sat unfixed until the mapping went character by character.
    """

    def test_em_dash_through_three_passes(self):
        broken = "\u00c3\u00a2\u00e2\u201a\u00ac\u00e2\u20ac\u009d"
        self.assertEqual("\u2014", fm.repair_run(broken))

    def test_warning_sign_with_variation_selector(self):
        broken = "\u00e2\u0161\u00a0\u00ef\u00b8\u008f"
        self.assertEqual("\u26a0\ufe0f", fm.repair_run(broken))

    def test_a_cp1252_hole_alone_does_not_make_text_repairable(self):
        """The mapping is more permissive; the guards are not."""
        for good in ("\u2192", "\u2014", "caf\u00e9", "na\u00efve", "Montr\u00e9al", "\u00d7"):
            self.assertIsNone(fm.repair_run(good), f"would have changed {good!r}")
