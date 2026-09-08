"""Tests for scripts/command_audit.py."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

import command_audit

REAL_ROOT = Path(__file__).resolve().parents[1]

GOOD = (
    "---\nname: {name}\n---\n\n# {name}\n\n"
    "Inherits `docs/SKILL_CONTRACT.md`.\n\n"
    "## Required Reads\n\n1. AGENTS.md\n\n"
    "## Loop\n\n1. Step one.\n\n"
    "## Output\n\n1. Done.\n\n"
)


def _run(root: Path) -> tuple[int, dict]:
    backup = sys.argv
    try:
        sys.argv = ["command_audit.py", "--root", str(root), "--json"]
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = command_audit.main()
        return rc, json.loads(buf.getvalue())
    finally:
        sys.argv = backup


def _write(root: Path, name: str, text: str) -> None:
    (root / "skills" / name).mkdir(parents=True, exist_ok=True)
    (root / "skills" / name / "SKILL.md").write_text(text, encoding="utf-8")


class CommandAuditTests(unittest.TestCase):
    def test_required_sections_and_clean_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "full", GOOD.format(name="full"))
            _write(root, "stub",
                   "---\nname: stub\n---\n\n# stub\n\n## Required Reads\n\n1. AGENTS.md\n\n")
            rc, data = _run(root)
        self.assertEqual(1, rc)
        by_cmd = {f["command"]: f for f in data["findings"]}
        self.assertNotIn("full", by_cmd)
        self.assertIn("stub", by_cmd)
        joined = "; ".join(by_cmd["stub"]["problems"])
        self.assertIn("## Loop", joined)
        self.assertIn("## Output", joined)

    def test_old_section_names_are_reported_with_their_replacement(self) -> None:
        """`## Process` and `## Read First` used to be accepted silently.

        That let a skill reintroduce a heading the standard lists under "Headings this
        replaces" and still pass. They are named, with the heading to move to, instead.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "legacy",
                   "---\nname: legacy\n---\n\n# legacy\n\n"
                   "## Read First\n\n1. AGENTS.md\n\n"
                   "## Process\n\nLegacy form.\n\n"
                   "## Output\n\nLegacy form.\n\n")
            rc, data = _run(root)
        self.assertEqual(1, rc)
        joined = "; ".join(data["findings"][0]["problems"])
        self.assertIn("`## Read First` is the old name for `## Required Reads`", joined)
        self.assertIn("`## Process` is the old name for `## Loop`", joined)
        # the old name still counts as present, so it is not also "missing"
        self.assertNotIn("missing `## Loop`", joined)
        self.assertNotIn("missing `## Required Reads`", joined)

    def test_every_renamed_section_maps_to_a_required_one(self) -> None:
        for old, new in command_audit.RENAMED_SECTIONS.items():
            with self.subTest(old=old):
                self.assertIn(new, command_audit.REQUIRED_SECTIONS)

    def test_banned_trigger_restating_sections_are_flagged(self) -> None:
        """`## How To Interpret` and friends restate the frontmatter description.

        The previous audit *required* `## How To Interpret`, which is how the corpus
        reached 222 trigger-restatement sections. Requiring it is what spread it, so
        the standard bans it and the audit enforces the ban.
        """
        for banned in ("How To Interpret", "Invocation", "Purpose", "When to Activate"):
            with self.subTest(banned=banned):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    _write(root, "bad",
                           GOOD.format(name="bad") + f"## {banned}\n\nIf the user says /bad.\n")
                    rc, data = _run(root)
                self.assertEqual(1, rc)
                self.assertIn(f"banned `## {banned}`",
                              "; ".join(data["findings"][0]["problems"]))

    def test_structure_rules(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "twoh1", GOOD.format(name="twoh1") + "# Second Title\n")
            _write(root, "deep", GOOD.format(name="deep") + "#### Too deep\n")
            _write(root, "wide", GOOD.format(name="wide")
                   + "".join(f"## Extra {i}\n\ntext\n\n" for i in range(9)))
            rc, data = _run(root)
        self.assertEqual(1, rc)
        by_cmd = {f["command"]: "; ".join(f["problems"]) for f in data["findings"]}
        self.assertIn("2 H1 headings", by_cmd["twoh1"])
        self.assertIn("H4 or deeper", by_cmd["deep"])
        self.assertIn("H2 sections", by_cmd["wide"])

    def test_headings_inside_code_fences_are_ignored(self) -> None:
        """Report templates legitimately contain `##` lines."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "fenced", GOOD.format(name="fenced")
                   + "```markdown\n# Report\n## A\n## B\n#### D\n```\n")
            rc, data = _run(root)
        self.assertEqual(0, rc)
        self.assertEqual([], data["findings"])

    def test_body_word_ceiling(self) -> None:
        over = command_audit.BODY_WORD_CEILING + 100
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "long", GOOD.format(name="long") + ("word " * over))
            rc, data = _run(root)
        self.assertEqual(1, rc)
        self.assertIn(f"ceiling {command_audit.BODY_WORD_CEILING:,}",
                      "; ".join(data["findings"][0]["problems"]))

    def test_always_on_layer_has_a_ceiling(self) -> None:
        """`AGENTS.md` and the adapters are checked, not just the skills.

        Nothing enforced these until now, and `AGENTS.md` drifted 9% over before a hand
        count caught it - in the one file whose every word is paid on every session.
        """
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "skills").mkdir()
            (root / "AGENTS.md").write_text("word " * 1200, encoding="utf-8")
            (root / "CLAUDE.md").write_text("word " * 50, encoding="utf-8")
            rc, data = _run(root)
        self.assertEqual(1, rc)
        by = {f["command"]: "; ".join(f["problems"]) for f in data["findings"]}
        self.assertIn("AGENTS.md", by)
        self.assertIn("ceiling 900", by["AGENTS.md"])
        self.assertNotIn("CLAUDE.md", by)

    def test_real_always_on_layer_is_within_budget(self) -> None:
        for rel, ceiling in command_audit.ALWAYS_ON_CEILINGS.items():
            path = REAL_ROOT / rel
            if not path.exists():
                continue
            with self.subTest(file=rel):
                words = len(path.read_text(encoding="utf-8").split())
                self.assertLessEqual(words, ceiling, f"{rel} is {words} words")

    def test_grandfathered_skills_are_still_oversized(self) -> None:
        """The waiver list may only shrink - an entry that now fits must be removed."""
        for name in command_audit.SIZE_GRANDFATHERED:
            path = REAL_ROOT / "skills" / name / "SKILL.md"
            if not path.exists():
                continue
            _, body = command_audit.split_front_matter(path.read_text(encoding="utf-8"))
            self.assertGreater(
                len(body.split()), command_audit.BODY_WORD_CEILING,
                f"{name} is now under the ceiling - drop it from SIZE_GRANDFATHERED",
            )

    def test_real_chain_reports_against_the_standard(self) -> None:
        """The real corpus is audited without crashing, and reports the standard it used."""
        rc, data = _run(REAL_ROOT)
        self.assertIn(rc, (0, 1))
        self.assertEqual("docs/CONTEXT_FILE_STANDARD.md", data["standard"])
        self.assertGreater(data["total_commands"], 0)
        for finding in data["findings"]:
            self.assertTrue(finding["problems"])
            # No finding may demand a section the standard bans.
            for banned in command_audit.BANNED_SECTIONS:
                self.assertNotIn(f"missing `## {banned}`", "; ".join(finding["problems"]))


if __name__ == "__main__":
    unittest.main()
