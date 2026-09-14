"""Mid-build clarification (plan-check), mutation scores, and the learned-skill uplift gate."""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import mutation  # noqa: E402
import plan_check  # noqa: E402
import verification  # noqa: E402


class Workspace(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-w2-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "plan").mkdir()
        (self.ws / "src").mkdir()
        (self.ws / "src" / "claims.py").write_text("x = 1\n", encoding="utf-8")


class PlanCheck(Workspace):
    def setUp(self) -> None:
        super().setUp()
        (self.ws / "plan" / "BUILD_CONTEXT.md").write_text(
            "# Build Context\n\n## Active task: T-1\n\n- **Title:** Import one claim through GET /api/claims into src/claims.py\n",
            encoding="utf-8",
        )
        (self.ws / "CONTEXT.md").write_text("## Language\n\n**Claim** - a billed encounter.\n", encoding="utf-8")

    def test_unmentioned_file_endpoint_and_setting_are_reported(self) -> None:
        plan = (
            "Edit src/claims.py. Add src/payer_client.py calling /api/payers/eligibility. "
            "Read PAYER_API_BASE from the environment. Introduce `EligibilityCache`."
        )
        tokens = {f["token"]: f["kind"] for f in plan_check.check(self.ws, plan)}
        self.assertEqual("file", tokens.get("src/payer_client.py"))
        self.assertEqual("endpoint", tokens.get("/api/payers/eligibility"))
        self.assertEqual("setting", tokens.get("PAYER_API_BASE"))
        self.assertEqual("identifier", tokens.get("EligibilityCache"))
        self.assertNotIn("src/claims.py", tokens)
        self.assertNotIn("/api/claims", tokens)

    def test_a_plan_inside_the_spec_is_clean(self) -> None:
        self.assertEqual([], plan_check.check(self.ws, "Change src/claims.py to import one claim from /api/claims."))


class Mutation(Workspace):
    def config(self, command: str, **extra) -> None:
        (self.ws / ".loop").mkdir(exist_ok=True)
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps({"mutation": {"command": command, **extra}}), encoding="utf-8")

    def test_known_formats_parse(self) -> None:
        self.assertEqual(72.5, mutation.parse_score("All tests done. Mutation score: 72.50%"))
        self.assertEqual(64.0, mutation.parse_score(">> Generated 50 mutations Killed 32 (64%)"))
        self.assertIsNone(mutation.parse_score("nothing here"))

    def test_score_recorded_in_the_ledger(self) -> None:
        self.config(f'"{sys.executable}" -c "print(\'Mutation score: 81%\')"', min_score=50)
        entry = mutation.run(self.ws, task="T-1")
        self.assertEqual(81.0, entry["score"])
        self.assertEqual("", entry["finding"])
        self.assertEqual("mutation", verification.records(self.ws)[-1]["kind"])

    def test_a_suite_that_kills_nothing_is_a_finding(self) -> None:
        self.config(f'"{sys.executable}" -c "print(\'Mutation score: 0%\')"')
        entry = mutation.run(self.ws)
        self.assertIn("kills no mutants", entry["finding"])
        self.assertFalse(entry["passed"])

    def test_missing_config(self) -> None:
        with self.assertRaises(verification.VerificationError):
            mutation.run(self.ws)


class LearnedSkillGate(Workspace):
    def eligible(self) -> str:
        from learning_candidates import observe

        item = None
        for session in ("s1", "s2", "s3"):
            item = observe(self.ws, pattern="Validate schema before generating", evidence="caught drift",
                           session_id=session, confidence=0.9, source="review")
        return item["fingerprint"]

    def runs(self, *passes: bool) -> list[str]:
        import eval_suite

        (self.ws / "evals").mkdir(exist_ok=True)
        (self.ws / "evals" / "cases.json").write_text(json.dumps([{"id": "c1"}, {"id": "c2"}]), encoding="utf-8")
        for flags in passes:
            eval_suite.record_run(self.ws, {"c1": {"pass": flags[0]}, "c2": {"pass": flags[1]}})
        return [str(r["id"]) for r in eval_suite.runs(self.ws)]

    def test_memory_target_needs_only_approval(self) -> None:
        from learning_candidates import promote

        path = promote(self.ws, self.eligible(), approved_by="owner")
        self.assertEqual("memory", json.loads(path.read_text(encoding="utf-8"))["target"])

    def test_skill_target_without_runs_is_refused(self) -> None:
        from learning_candidates import promote

        with self.assertRaises(ValueError):
            promote(self.ws, self.eligible(), approved_by="owner", target="skill")

    def test_skill_target_without_uplift_is_refused(self) -> None:
        from learning_candidates import promote

        before, after = self.runs((True, False), (True, False))
        with self.assertRaises(ValueError):
            promote(self.ws, self.eligible(), approved_by="owner", target="skill", before_run=before, after_run=after)

    def test_skill_target_with_uplift_is_staged_with_evidence(self) -> None:
        from learning_candidates import promote

        before, after = self.runs((True, False), (True, True))
        path = promote(self.ws, self.eligible(), approved_by="owner", target="skill", before_run=before, after_run=after)
        record = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(0.5, record["eval_uplift"]["before_score"])
        self.assertEqual(1.0, record["eval_uplift"]["after_score"])


if __name__ == "__main__":
    unittest.main()
