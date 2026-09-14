"""Council runs on a contested decision - a doubt with two or more options - not by default."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import doubts  # noqa: E402
import plan_phase  # noqa: E402

CONTESTED = """# Doubts

## DQ-010: Which datastore?
- **Status:** open
- **Blocking:** yes
- **Options:** Postgres | DynamoDB
- **Default if unavailable:** Postgres
"""


class CouncilRouting(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-council-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# Product\n\na real plan\n", encoding="utf-8")

    def phase(self) -> str:
        return plan_phase.compute_plan_phase(self.ws)["phase"]

    def test_no_contested_decision_skips_council(self) -> None:
        self.assertEqual("spec-clarify", self.phase())

    def test_contested_open_decision_routes_to_council(self) -> None:
        (self.ws / "DOUBTS.md").write_text(CONTESTED, encoding="utf-8")
        self.assertEqual("council", self.phase())

    def test_resolved_contested_decision_no_longer_routes(self) -> None:
        text = CONTESTED.replace("- **Status:** open", "- **Status:** resolved\n- **Answer:** Postgres")
        (self.ws / "DOUBTS.md").write_text(text, encoding="utf-8")
        self.assertNotEqual("council", self.phase())

    def test_a_single_option_is_not_contested(self) -> None:
        (self.ws / "DOUBTS.md").write_text(CONTESTED.replace("Postgres | DynamoDB", "Postgres"), encoding="utf-8")
        self.assertEqual("resolve-doubts", self.phase())

    def test_add_writes_options_and_parse_reads_them(self) -> None:
        new_id = doubts.add(self.ws, title="Queue?", question="Which queue?", options=["SQS", "Pub/Sub"])
        entry = next(d for d in doubts.parse(self.ws) if d.id == new_id)
        self.assertEqual(["SQS", "Pub/Sub"], entry.options)
        self.assertEqual("council", self.phase())


if __name__ == "__main__":
    unittest.main()
