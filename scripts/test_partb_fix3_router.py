"""Part B fix round 3, router (Y2): stop_at, recurrence over single work, change triggers, one ship note.

- stop_at: while unattended, a run meta's `run.stop_at` ends the chain there. Every stage
  after it is skipped ("stop_at <stage>: a person carries on from here"), verify_stage
  answers not-yet for it and parks nothing, and the manifest shows it. Attended sessions
  never read it.
- A recurrence phrase with a Loop object sets a job up (automation) over the single
  piece of work that scores higher, unless the request negates scheduling. The plan's
  next tasks are a Loop object.
- 'what else could break ...' is a question again (research); the phrasings that name a
  change review it, and blast-radius still loads in review on its signals.
- issue-triage's dropped ship words print once, on the manifest's Request line.

Synthetic data in temp folders only.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router as cr  # noqa: E402
import pending_writes as pw  # noqa: E402
from test_chain_router import (  # noqa: E402
    DEPLOYMENT_PLAN, RELEASABLE, _item, _ledger, _StateCase, _table_row, _write,
)

ROOT = Path(__file__).resolve().parents[1]
DATA = cr.load()
RUN_KEYS = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")
FIXTURES = ("empty", "src", "planned")
WS: dict[str, Path] = {}
_TMP: tempfile.TemporaryDirectory | None = None

FIX_BUG = ["diagnose", "test", "review", "security", "deploy-prep", "deploy"]
SHIP = {"ship_requested": True, "env_hint": "staging"}


def setUpModule() -> None:
    global _TMP
    _TMP = tempfile.TemporaryDirectory(prefix="partb-fix3-router-")
    base = Path(_TMP.name)
    WS["empty"] = base / "empty"
    WS["empty"].mkdir()
    for name in ("src", "planned"):
        WS[name] = base / name
        if name == "planned":
            shutil.copytree(ROOT / "templates" / "starter", WS[name])
            (WS[name] / "plan").mkdir(exist_ok=True)
            (WS[name] / "plan" / "main_plan.md").write_text(
                "# Main Plan\n\nStatus: **READY**\n\nA synthetic plan for routing tests.\n", encoding="utf-8")
        (WS[name] / "src").mkdir(parents=True, exist_ok=True)
        (WS[name] / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")


def tearDownModule() -> None:
    if _TMP is not None:
        _TMP.cleanup()


def _target(result: dict[str, Any]) -> str:
    if result["kind"] in ("direct", "named"):
        return str(result["label"])
    return "menu" if result["kind"] == "menu" else str(result["intent"])


def _stop(stage: str) -> str:
    return f"stop_at {stage}: a person carries on from here"


class _Attended(unittest.TestCase):
    def setUp(self) -> None:
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in RUN_KEYS:
            os.environ.pop(key, None)

    def assertRoutes(self, rows: list[tuple[str, str]], fixtures: tuple[str, ...] = FIXTURES) -> None:
        for text, expected in rows:
            for fixture in fixtures:
                with self.subTest(fixture=fixture, text=text):
                    self.assertEqual(_target(cr.route(text, WS[fixture])), expected)


class _Run(_StateCase):
    """A workspace that can ship to staging, and a run meta the runner would write."""

    def setUp(self) -> None:
        super().setUp()  # patches os.environ for the test
        for key in RUN_KEYS:
            os.environ.pop(key, None)

    def releasable(self) -> Path:
        return self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})

    def run_meta(self, ws: Path, *, mode: str = "unattended", **run: Any) -> None:
        meta: dict[str, Any] = {"run": {"id": "nightly-tests-20261211T0200Z", "job": "nightly-tests",
                                        "slot": "20261211T0200Z", **run}}
        if mode:
            meta["mode"] = mode
        _write(ws, ".loop/session.json", json.dumps(meta))

    def skipped(self, state: dict[str, Any]) -> dict[str, str]:
        return {item["stage"]: item["reason"] for item in state["stages"] if item["state"] == "skipped"}


class StopAt(_Run):
    def test_a_stage_after_stop_at_is_not_yet_and_nothing_is_parked(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, ["deploy-prep", "deploy"], text="ship it to staging", modifiers=SHIP)
        self.run_meta(ws, stop_at="deploy-prep")
        prep = cr.verify_stage(ws, "deploy-prep", chain=chain)
        self.assertTrue(prep["ok"], prep)
        result = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        self.assertNotYet(result, _stop("deploy-prep"))
        self.assertEqual(result["reason"], _stop("deploy-prep"))
        self.assertEqual(pw.list_actions(ws), [])  # parked for nobody: the job ends at deploy-prep
        self.assertEqual([row for row in _ledger(ws).values() if row.get("stage") == "deploy"], [])

    def test_every_stage_after_stop_at_is_skipped_with_the_reason(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, FIX_BUG, text="fix the login bug and ship it to staging", modifiers=SHIP)
        self.run_meta(ws, stop_at="review")
        state = cr.status(ws, chain)
        after = ("security", "deploy-prep", "deploy")
        self.assertEqual(self.skipped(state), {stage: _stop("review") for stage in after})
        self.assertEqual(state["current"], "diagnose")
        for stage, env in (("security", ""), ("deploy-prep", ""), ("deploy", "staging")):
            with self.subTest(stage=stage):
                self.assertNotYet(cr.verify_stage(ws, stage, env=env, chain=chain), _stop("review"))
        self.assertEqual(pw.list_actions(ws), [])
        self.assertEqual(_ledger(ws), {})

    def test_the_manifest_shows_the_stages_after_stop_at_and_no_deploy_target(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, FIX_BUG, text="fix the login bug and ship it to staging", modifiers=SHIP)
        self.run_meta(ws, stop_at="review")
        block = cr.manifest_block(ws, chain)
        for stage in ("security", "deploy-prep", "deploy"):
            with self.subTest(stage=stage):
                row = _table_row(block, stage)
                self.assertIn("skipped", row)
                self.assertIn(_stop("review"), row)
        self.assertNotIn(_stop("review"), _table_row(block, "review"))
        self.assertNotIn("- Deploy target:", "\n".join(block))

    def test_stop_at_ends_never_skip_stages_too(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, ["implement", "test", "review"])
        self.run_meta(ws, stop_at="implement")
        self.assertEqual(self.skipped(cr.status(ws, chain)), {"test": _stop("implement"), "review": _stop("implement")})
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), _stop("implement"))

    def test_the_environment_flag_with_the_meta_run_reads_stop_at(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, FIX_BUG, text="fix the login bug and ship it to staging", modifiers=SHIP)
        self.run_meta(ws, mode="", stop_at="security")
        os.environ["LOOP_UNATTENDED"] = "1"
        self.assertEqual(self.skipped(cr.status(ws, chain)),
                         {"deploy-prep": _stop("security"), "deploy": _stop("security")})

    def test_without_stop_at_a_run_parks_only_what_needs_a_person(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, FIX_BUG, text="fix the login bug and ship it to staging", modifiers=SHIP)
        self.run_meta(ws)
        self.assertEqual(self.skipped(cr.status(ws, chain)), {"deploy": cr.UNATTENDED_SKIP})

    def test_a_stop_at_that_is_not_a_stage_of_the_chain_ends_nothing(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, FIX_BUG, text="fix the login bug and ship it to staging", modifiers=SHIP)
        self.run_meta(ws, stop_at="automate")
        self.assertEqual(self.skipped(cr.status(ws, chain)), {"deploy": cr.UNATTENDED_SKIP})

    def test_an_attended_session_never_reads_stop_at(self) -> None:
        ws = self.releasable()
        chain = self.custom(ws, FIX_BUG, text="fix the login bug and ship it to staging", modifiers=SHIP)
        self.run_meta(ws, mode="", stop_at="review")
        with mock.patch.object(cr, "_stop_at", side_effect=AssertionError("stop_at read while attended")):
            state = cr.status(ws, chain)
            block = cr.manifest_block(ws, chain)
            result = cr.verify_stage(ws, "security", chain=chain)
        self.assertEqual(self.skipped(state), {})
        self.assertNotIn("stop_at", "\n".join(block))
        self.assertNotYet(result, "diagnose comes first")


class RecurrenceWins(_Attended):
    """A recurrence phrase with a Loop object sets a job up, unless scheduling is negated."""

    def test_a_recurring_loop_object_sets_a_job_up(self) -> None:
        self.assertRoutes([
            ("every night review the code", "automation"),
            ("every night run the tests", "automation"),
            ("every night fix ci", "automation"),
            ("while i sleep, review the code", "automation"),
            ("every morning review the code and fix what it finds", "automation"),
        ])

    def test_the_job_is_the_automate_stage_alone(self) -> None:
        for text in ("every night review the code", "every night fix ci"):
            with self.subTest(text=text):
                result = cr.route(text, WS["src"])
                self.assertEqual(result["stages"], ["automate"])
                self.assertIn("plan/SCHEDULES.json", result["reply"])

    def test_work_without_a_loop_object_runs_now(self) -> None:
        self.assertRoutes([
            ("add a feature that emails users every morning", "build-feature"),
            ("add a feature where managers review timesheets every monday", "build-feature"),
            ("while i sleep, refactor the parser", "refactor"),
            ("overnight, refactor the parser", "refactor"),
        ])

    def test_a_negated_schedule_runs_the_work_now(self) -> None:
        self.assertRoutes([
            ("don't schedule it, just review the code every night", "code-review"),
            ("don't schedule anything, review the code every night", "code-review"),
            ("do not schedule a run, fix ci every night", "fix-bug"),
            ("don't schedule anything, just fix the bug", "fix-bug"),
        ])

    def test_a_question_stays_a_question(self) -> None:
        self.assertRoutes([
            ("why does the build fail every night?", "research"),
            ("what runs every morning in this codebase?", "research"),
        ])

    def test_a_named_chain_keeps_the_recipe_as_also_matched(self) -> None:
        result = cr.route("every morning /blast-radius the main branch", WS["src"])
        self.assertEqual((result["kind"], result["label"]), ("named", "named: blast-radius"))
        self.assertEqual(result["ambiguous_with"], "automation")

    def test_an_unattended_run_does_the_work(self) -> None:
        os.environ["LOOP_UNATTENDED"] = "1"
        for text, intent in (("every night review the code", "code-review"), ("every night fix ci", "fix-bug")):
            with self.subTest(text=text):
                self.assertEqual(cr.route(text, WS["src"])["intent"], intent)

    def test_the_automation_recipe_declares_it(self) -> None:
        recipe = next(r for r in DATA["recipes"] if r["intent"] == "automation")
        self.assertIn("schedule", recipe["recurrence_wins"]["unless_negated"])
        self.assertEqual([r["intent"] for r in DATA["recipes"] if "recurrence_wins" in r], ["automation"])


class NextTasksAreLoopObjects(_Attended):
    def test_overnight_next_tasks_set_a_job_up(self) -> None:
        self.assertRoutes([
            ("overnight, build the next three tasks", "automation"),
            ("overnight, build the plan's next tasks", "automation"),
            ("every night build the next 3 tasks", "automation"),
            ("while i sleep, build the next three tasks", "automation"),
        ])

    def test_without_recurrence_they_are_built_now(self) -> None:
        self.assertRoutes([
            ("build the next three tasks", "build-feature"),
            ("build the plan's next tasks", "build-feature"),
        ])


class ChangeTriggers(_Attended):
    """'what else could break ...' is a question again; the phrasings that name a change review it."""

    def test_plain_questions_go_to_research(self) -> None:
        self.assertRoutes([
            ("what else could break in the billing page", "research"),
            ("what else could break if we merge this branch", "research"),
            ("what could this break", "research"),
            ("what is the downstream impact of the new cache", "research"),
            ("what is the impact of this change on latency?", "research"),
        ])

    def test_a_named_change_is_reviewed(self) -> None:
        self.assertRoutes([
            ("what could this change break", "code-review"),
            ("show the downstream impact of this change", "code-review"),
            ("what else breaks if we change the session store", "code-review"),
        ])

    def test_blast_radius_loads_in_review_on_its_signals(self) -> None:
        for text in ("review my changes, what else could break", "what else breaks if we change the session store"):
            with self.subTest(text=text):
                ws = WS["src"]
                state = cr.status(ws, cr.plan_chain(ws, cr.route(text, ws)))
                review = _item(state, "review")
                self.assertIn("blast-radius", [*review["skills"], *review.get("overflow", [])])

    def test_the_new_trigger_adds_no_router_word(self) -> None:
        self.assertNotIn("breaks", cr._vocabulary(DATA))


class ShipDropPrintedOnce(_Attended):
    TEXTS = ("triage and fix the open bugs, then ship it to prod",
             "triage these issues and fix the ones that reproduce, then deploy to staging")

    def test_the_note_stays_in_modifiers_ignored_only(self) -> None:
        for text in self.TEXTS:
            with self.subTest(text=text):
                result = cr.route(text, WS["src"])
                self.assertEqual(result["intent"], "issue-triage")
                self.assertTrue([note for note in result["modifiers"]["ignored"] if "run /deploy after" in note])
                self.assertFalse([note for note in result["ignored"] if "run /deploy after" in str(note)])

    def test_the_manifest_says_it_once_on_the_request_line(self) -> None:
        for text in self.TEXTS:
            with self.subTest(text=text):
                ws = WS["src"]
                block = cr.manifest_block(ws, cr.plan_chain(ws, cr.route(text, ws)))
                said = [line for line in block if "run /deploy after" in line]
                self.assertEqual(len(said), 1, block)
                self.assertTrue(said[0].startswith("- Request:"), said)


if __name__ == "__main__":
    unittest.main()
