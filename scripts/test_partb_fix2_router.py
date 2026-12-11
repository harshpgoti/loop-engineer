"""Part B fix round 2, section X2: the router's vocabulary, bare recurrence and the routing decisions.

Rows compare against what the router gave at HEAD (2261a14) unless a decision asks for a new
route. Synthetic workspaces in temp folders only; nothing is written to the real workspace.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router as cr  # noqa: E402
from skill_triggers import _words  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = cr.load()
WS: dict[str, Path] = {}
_TMP: tempfile.TemporaryDirectory | None = None
RUN_KEYS = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")
FIXTURES = ("empty", "src", "planned")

# Words Part B's new route phrases brought into the vocabulary. At HEAD none was a router word,
# so a request's content (and with it plan-mode task matching) kept them.
NOT_ROUTER_WORDS = {
    "arena", "asleep", "autopilot", "best", "best-of-n", "both", "break", "checking", "checks", "compare",
    "disable", "else", "fact-check", "fact-checking", "fixes", "fixing", "mask", "neighboring", "neighbouring",
    "ones", "ran", "reproduce", "reproduces", "runs", "sharpen", "stop", "throwaway", "triage", "turn",
    "unattended", "verify", "whatever", "while",
}


def setUpModule() -> None:
    global _TMP
    _TMP = tempfile.TemporaryDirectory(prefix="partb-fix2-router-")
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


class _Attended(unittest.TestCase):
    def setUp(self) -> None:
        saved = {key: os.environ.pop(key, None) for key in RUN_KEYS}

        def restore() -> None:
            for key, value in saved.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

        self.addCleanup(restore)

    def assertRoutes(self, rows: list[tuple[str, str, str]]) -> None:
        for fixture, text, expected in rows:
            with self.subTest(fixture=fixture, text=text):
                self.assertEqual(_target(cr.route(text, WS[fixture])), expected)

    def manifest(self, text: str, fixture: str = "src") -> tuple[dict[str, Any], list[str]]:
        chain = cr.plan_chain(WS[fixture], cr.route(text, WS[fixture]))
        return chain, cr.manifest_block(WS[fixture], chain)


class VocabularyMatchesHead(_Attended):
    """Item 1: the new route phrases add no router words; `off` (from 'hold off') is one again."""

    def test_new_route_phrase_words_stay_subject(self) -> None:
        vocabulary = cr._vocabulary(DATA)
        self.assertEqual(NOT_ROUTER_WORDS & vocabulary, set())
        self.assertIn("off", vocabulary)

    def test_mask_only_words_route_nothing(self) -> None:
        mask_only = DATA["modifiers"]["negation"].get("mask_only") or []
        self.assertTrue(mask_only)
        vocabulary = cr._vocabulary(DATA)
        self.assertNotIn("fixes", vocabulary)
        self.assertNotIn("mask", vocabulary)

    def test_corpus_217_keeps_its_content_and_focus(self) -> None:
        # At HEAD 'runs' was content, so no starter task covered the request: focus stays empty.
        text = "set up a ci pipeline that runs the tests on every pr"
        self.assertEqual(_words(text) - cr._vocabulary(DATA), {"runs"})
        chain = cr.plan_chain(WS["planned"], cr.route(text, WS["planned"]))
        self.assertEqual(chain.get("focus_tasks"), [])

    def test_the_compare_page_keeps_its_content_and_focus(self) -> None:
        text = "build the compare page"
        self.assertEqual(_words(text) - cr._vocabulary(DATA), {"compare"})
        chain = cr.plan_chain(WS["planned"], cr.route(text, WS["planned"]))
        self.assertEqual(chain.get("focus_tasks"), [])


class BareRecurrence(_Attended):
    """Item 2: a recurrence phrase with nothing else gets HEAD's route, not a feature build."""

    def test_bare_recurrence_goes_where_head_sent_it(self) -> None:
        rows = [(f, "every night", "menu") for f in FIXTURES]
        rows += [(f, "hi every morning", "menu") for f in FIXTURES]
        rows += [("empty", "every week", "plan-product"), ("src", "every week", "menu"),
                 ("planned", "every week", "menu")]
        self.assertRoutes(rows)

    def test_a_recurring_feature_is_still_a_feature(self) -> None:
        self.assertRoutes([(f, "send a digest email to users every week", "build-feature") for f in FIXTURES])

    def test_a_recurring_run_is_still_automation(self) -> None:
        self.assertRoutes([(f, "every night run the tests", "automation") for f in FIXTURES])


class NamedChainKeepsRecurrence(_Attended):
    """Decision (a): a named chain plus a recurrence phrase runs the named chain, automation shows as also matched."""

    def test_the_named_chain_runs_with_automation_also_matched(self) -> None:
        for text, label in (("every morning /blast-radius the main branch", "named: blast-radius"),
                            ("every monday /reframe the onboarding copy", "named: reframe")):
            for fixture in FIXTURES:
                with self.subTest(text=text, fixture=fixture):
                    result = cr.route(text, WS[fixture])
                    self.assertEqual((result["kind"], result["label"]), ("named", label))
                    self.assertEqual(result.get("ambiguous_with"), "automation")

    def test_the_request_line_shows_also_matched(self) -> None:
        _, block = self.manifest("every morning /blast-radius the main branch")
        request = next(line for line in block if line.startswith("- Request:"))
        self.assertIn("also matched: automation", request)

    def test_without_a_recurrence_phrase_nothing_else_matched(self) -> None:
        result = cr.route("/blast-radius the main branch", WS["src"])
        self.assertEqual(result["kind"], "named")
        self.assertFalse(result.get("ambiguous_with"))


class UntilPredicateAlone(_Attended):
    """Decision (b): a request that names only a done predicate works toward it in fix-bug."""

    def test_dont_stop_until_the_tests_pass(self) -> None:
        for fixture in FIXTURES:
            with self.subTest(fixture=fixture):
                result = cr.route("don't stop until the tests pass", WS[fixture])
                self.assertEqual((result["kind"], result["intent"]), ("recipe", "fix-bug"))
                self.assertEqual(result["modifiers"].get("until"), "the tests pass")

    def test_a_metric_predicate_names_no_recipe(self) -> None:
        result = cr.route("keep going until p95 < 200ms", WS["src"])
        self.assertEqual(_target(result), "menu")
        self.assertEqual(result["modifiers"].get("until"), "p95 < 200ms")


class SleepNeedsALoopObject(_Attended):
    """Decision (c): 'while i sleep' and 'overnight,' set up a job only when they name a Loop object."""

    def test_the_app_should_work_while_i_sleep(self) -> None:
        self.assertRoutes([("empty", "the app should work while i sleep", "plan-product"),
                           ("src", "the app should work while i sleep", "menu"),
                           ("planned", "the app should work while i sleep", "menu")])

    def test_with_a_loop_object_it_is_automation(self) -> None:
        self.assertRoutes([(f, "while i sleep, run the tests", "automation") for f in FIXTURES]
                          + [(f, "overnight, run the evals and report", "automation") for f in FIXTURES])

    def test_without_one_the_work_runs_now(self) -> None:
        self.assertRoutes([(f, "overnight, refactor the parser", "refactor") for f in FIXTURES]
                          + [(f, "while i sleep, refactor the parser", "refactor") for f in FIXTURES])


class ReviewIsALoopObject(_Attended):
    """Decision (d): PRs, pull requests and 'review <the code/branch/PRs>' are Loop objects."""

    def test_reviewing_prs_on_a_schedule_is_automation(self) -> None:
        self.assertRoutes([(f, "every monday review the open PRs", "automation") for f in FIXTURES]
                          + [(f, "every night review the open pull requests", "automation") for f in FIXTURES])

    def test_a_feature_about_reviews_stays_a_feature(self) -> None:
        self.assertRoutes([(f, "add a feature where managers review timesheets every monday", "build-feature")
                           for f in FIXTURES])


class TriageRecordsDroppedShipWords(_Attended):
    """F-J: issue-triage never deploys; the dropped ship words show in modifiers.ignored and, once, in the manifest."""

    TEXT = "triage and fix the open bugs, then ship it to prod"

    def test_the_route_records_the_drop(self) -> None:
        for fixture in FIXTURES:
            with self.subTest(fixture=fixture):
                result = cr.route(self.TEXT, WS[fixture])
                self.assertEqual(result["intent"], "issue-triage")
                self.assertFalse({"deploy", "deploy-prep"} & set(result["stages"]))
                self.assertTrue(any("ship it to prod" in note for note in result["modifiers"].get("ignored") or []),
                                result["modifiers"])

    def test_the_manifest_shows_the_drop_and_the_deploy_hint(self) -> None:
        # FIX3 Y2: the drop printed twice (Request and Ignored lines); the Request line keeps it, and the
        # note stays in modifiers.ignored only.
        chain, block = self.manifest(self.TEXT)
        self.assertTrue(any("ship it to prod" in note for note in chain["modifiers"].get("ignored") or []))
        self.assertFalse([line for line in block if line.startswith("- Ignored:") and "ship it to prod" in line])
        request = next(line for line in block if line.startswith("- Request:"))
        self.assertIn("run /deploy after", request)

    def test_a_shipping_recipe_records_nothing(self) -> None:
        result = cr.route("fix the login bug and ship it to prod", WS["src"])
        self.assertEqual(result["intent"], "fix-bug")
        self.assertEqual(result["modifiers"].get("ignored") or [], [])


if __name__ == "__main__":
    unittest.main()
