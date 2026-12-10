"""AGENTS.md #10 and the build docs agree: a test the request changes is updated, not asked about."""

from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DOCS = {  # each doc's own wording of "never edit a test to pass"
    "AGENTS.md": "to reach green",
    "docs/CONTINUATION.md": "to reach green",
    "skills/develop-product/SKILL.md": "to reach green",
    "skills/develop-product/phases/implement.md": "fix the code, never the existing test",
    "skills/develop-product/phases/test.md": "Never edit an existing test to turn it green",
}


def flat(rel: str) -> str:
    return " ".join((ROOT / rel).read_text(encoding="utf-8").split())


class ChangedBehaviourRule(unittest.TestCase):
    def test_agents_md_lets_a_requested_change_update_its_test(self) -> None:
        rule = next(line for line in (ROOT / "AGENTS.md").read_text(encoding="utf-8").splitlines()
                    if line.startswith("10. "))
        self.assertIn("never edit a test, special-case an input or suppress an error to reach green", rule)
        self.assertIn("A test whose behaviour the request changes is updated with it and reported, without asking.", rule)

    def test_every_build_doc_points_at_the_same_rule_and_asks_nobody(self) -> None:
        for rel, never in DOCS.items():
            with self.subTest(doc=rel):
                text = flat(rel)
                self.assertIn(never, text)
                if rel != "AGENTS.md":
                    self.assertIn("`AGENTS.md` #10", text)
                    self.assertRegex(text, r"(the request|the task) (itself )?changes")
                self.assertNotIn("needs the user's OK", text)
                self.assertNotIn("as its own reviewed step", text)


if __name__ == "__main__":
    unittest.main()
