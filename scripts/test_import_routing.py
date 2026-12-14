"""Routing of the imported skills: each is reachable, and none takes an existing route.

Covers the registration of issue-triage, blast-radius, fact-check and arena, the conditional
app-driver and reframe (kept: the routing set showed no theft), the continuous-agent-loop and
cicd-release signals, the merged-skill signals (revise-plan's
meeting notes, hookify-rules, competitive-platform-analysis), the IMPORT_PLAN 7.5 rows, the
D22 routing fixes, and 31 prompts reworded from the gbrain routing-eval fixtures (MIT, see
THIRD_PARTY_NOTICES.md). Every existing golden phrase of test_chain_router loads none of the
new skills. Temp folders only; nothing is written to the real workspace.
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
from agent_skill_router import CONSENT_REQUIRED  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = cr.load()
WS: dict[str, Path] = {}
_TMP: tempfile.TemporaryDirectory | None = None
NEW_SKILLS = ("issue-triage", "blast-radius", "fact-check", "arena", "app-driver", "reframe")
NEW_TARGETS = {"automation", "issue-triage", "triage", "fact-check", "automation-off"}

# skill -> (positives: (fixture, text, stage that loads it)), (negatives: (fixture, text))
REACH: dict[str, tuple[list[tuple[str, str, str]], list[tuple[str, str]]]] = {
    "issue-triage": (
        [("src", "triage this bug report from a user", "triage"),
         ("empty", "triage these support tickets", "triage"),
         ("planned", "triage the new bug reports and fix the ones that reproduce", "triage")],
        [("src", "triage these failing tests"), ("src", "fix the login bug")],
    ),
    "blast-radius": (
        [("src", "what could this change break", "review"),
         # FIX3 Y2: 'what else could break ...' is a question again (research); the change phrasing reviews.
         ("src", "what else breaks if we change the session store", "review"),
         ("planned", "show the downstream impact of this change", "review")],
        [("src", "review my pr"), ("src", "fix the login bug")],
    ),
    "fact-check": (
        [("src", "fact check our pitch deck before we send it", "fact-check"),
         ("empty", "please verify the facts in this essay", "fact-check"),
         ("src", "write the launch docs and check the facts", "docs-write")],
        [("src", "is this accurate?"), ("src", "check the tests")],
    ),
    "arena": (
        [("src", "throw it in the arena", "plan"),
         ("planned", "prototype both layouts and compare", "plan"),
         ("src", "run a best of n on the checkout flow", "plan")],
        [("src", "build a prototype of the booking app"), ("src", "there is a latency spike on checkout")],
    ),
    "continuous-agent-loop": (
        [("src", "schedule a nightly test run", "automate"),
         ("planned", "turn off all automation", "admin"),
         ("empty", "keep the agent loop going on autopilot", "automate")],
        [("src", "configure nightly backups for postgres"), ("src", "set up a cron job that backs up the database")],
    ),
    "hookify-rules": (
        [("src", "make this impossible in our skill harness: editing tests to pass", "meta"),
         ("src", "the agents keep doing it, so add hooks and skills that stop it", "meta")],
        [("src", "list the skills in the catalog"), ("src", "fix the login bug")],
    ),
    "competitive-platform-analysis": (
        [("src", "research our pricing through the lens of a budget buyer", "research"),
         ("src", "research the market through the lens of a new entrant", "research")],
        [("src", "research retrieval methods for legal search"), ("src", "fix the login bug")],
    ),
    "app-driver": (
        [("src", "build an e2e harness that drives the app", "cover"),
         ("planned", "add e2e tests for the checkout user journey", "cover"),
         ("src", "build the checkout page and drive the app to prove the user journey", "test")],
        [("src", "run the tests"), ("src", "write unit tests for the parser"), ("src", "build the dashboard page")],
    ),
    "reframe": (
        [("src", "teach me the expert terms for what I am building", "research"),
         ("src", "research neighbouring fields for our rate limiter", "research"),
         ("empty", "what is this called? I sync offline edits between phones", "answer")],
        [("src", "research retrieval methods for legal search"), ("src", "where is this called from?"),
         ("src", "council: should we use postgres or dynamo")],
    ),
}

# IMPORT_PLAN 7.5, the rows that are not automation (those are in test_unattended_routing).
# (fixture, text, targets it may give, targets it must not give, skill that must load, skill that must not)
PLAN_ROWS: list[tuple[str, str, set[str], set[str], str | None, str | None]] = [
    ("src", "triage this bug report from a user", {"triage"}, {"fix-bug", "deploy"}, "issue-triage", None),
    ("src", "triage these failing tests", {"fix-bug", "add-tests"}, {"triage"}, None, "issue-triage"),
    ("src", "what could this change break", {"code-review"}, {"research"}, "blast-radius", None),
    ("src", "review my pr", {"code-review"}, set(), "code-reviewer", "blast-radius"),
    ("src", "fact check our pitch deck before we send it", {"fact-check"}, {"plan-product"}, "fact-check", None),
    ("src", "is this accurate?", {"research"}, {"fact-check"}, "ask-loop", "fact-check"),
    ("src", "throw it in the arena", {"plan-product"}, set(), "arena", None),
    ("src", "prototype both layouts and compare", {"plan-product"}, set(), "arena", None),
    ("src", "build a prototype of the booking app", {"build-feature"}, set(), None, "arena"),
    ("src", "there is a latency spike on checkout", {"performance", "ops-reliability"}, set(), None, "arena"),
    ("src", "run the tests", {"run-tests"}, set(), None, "app-driver"),
    ("src", "teach me the expert terms for what I am building", {"research"}, {"plan-product"}, "reframe", None),
    ("src", "build an e2e harness that drives the app", {"add-tests"}, set(), "app-driver", None),
    ("src", "keep working autonomously", {"menu"}, {"agent-product"}, None, None),
    ("planned", "here are my meeting notes from the investor call", {"revise"}, {"plan-product"}, "revise-plan", None),
]

# D22: (fixture, text, targets it may give, targets it must not give)
D22_ROWS: list[tuple[str, str, set[str], set[str]]] = [
    ("src", "keep working autonomously", {"menu"}, {"agent-product"}),
    ("planned", "keep working autonomously on the open tasks", {"menu"}, {"agent-product"}),
    ("empty", "keep working autonomously", {"plan-product"}, {"agent-product"}),
    ("src", "build an autonomous agent that answers support tickets", {"agent-product"}, set()),
    ("src", "ship the new onboarding flow to staging", {"deploy"}, {"onboarding"}),
    ("src", "add a user onboarding screen to the app", {"frontend", "build-feature"}, {"onboarding"}),
    ("src", "design the onboarding flow for new users", {"menu"}, {"onboarding"}),
    ("src", "onboard me to this codebase", {"onboarding"}, set()),
    ("src", "fix ci on main", {"fix-bug"}, set()),
    ("src", "ci is red again", {"fix-bug"}, set()),
    ("src", "ci failing after the merge", {"fix-bug"}, set()),
    ("src", "checks failing on the release branch", {"fix-bug"}, set()),
    ("empty", "we keep fixing ci by hand", {"fix-bug"}, set()),
]

# Reworded from gbrain's routing-eval fixtures (source skill first). An empty 'may give' set means
# any target except the 'must not give' ones.
GBRAIN: list[tuple[str, str, str, set[str], set[str]]] = [
    ("fact-check", "src", "fact check my launch post before it goes out", {"fact-check"}, set()),
    ("fact-check", "src", "verify the claims in this essay against current sources", {"fact-check"}, set()),
    ("fact-check", "empty", "please verify the facts in this essay", {"fact-check"}, set()),
    ("fact-check", "src", "check the facts behind the numbers in this blog post", {"fact-check"}, set()),
    ("fact-check", "planned", "is this generated summary hallucinating? check the claims one by one", {"fact-check"},
     set()),
    ("academic-verify", "src", "check the facts: did the study our whitepaper cites ever replicate?", {"fact-check"},
     set()),
    ("fact-check", "src", "fix the broken citations on the pricing page", {"fix-bug", "docs"}, {"fact-check"}),
    ("minion-orchestrator", "src", "schedule a nightly run of the data sync at 2am", {"automation"}, set()),
    ("minion-orchestrator", "planned", "schedule the nightly sync job to run at 2am", {"automation"}, set()),
    ("meeting-ingestion", "src", "push tomorrow's standup back to the afternoon", set(), NEW_TARGETS),
    ("minion-orchestrator", "src", "kill that runaway process, it is hogging the cpu", set(), NEW_TARGETS),
    ("meeting-ingestion", "planned", "here are my meeting notes from the sync with the design team", {"revise"}, set()),
    ("meeting-ingestion", "planned", "here are the call notes from today's sync, fold them into the plan", {"revise"},
     set()),
    ("meeting-ingestion", "planned", "I have notes from our call with the customer, update the plan with them",
     {"revise"}, set()),
    ("correction-pipeline", "planned", "that's wrong, actually the plan should say postgres, not mysql", {"revise"},
     set()),
    ("correction-pipeline", "planned", "this unit test asserts the wrong value, fix the assertion", {"fix-bug"},
     {"revise"}),
    ("briefing", "src", "what ran overnight and what is waiting on me?", {"workspace-admin"}, set()),
    ("briefing", "src", "every weekday morning, summarise the overnight runs into STATUS.md", {"automation"}, set()),
    ("measure-before-you-fix", "src", "the sync is stuck again and the freshness alert fired, fix it", {"fix-bug"},
     set()),
    ("measure-before-you-fix", "src", "the cleanup step keeps timing out overnight, raise its timeout", set(),
     NEW_TARGETS),
    ("measure-before-you-fix", "src", "doctor flagged a freshness alert, triage the sync health before we change "
     "anything", {"workspace-admin"}, {"triage", "issue-triage"}),
    ("research-compendium", "src", "research solid-state batteries in depth and write up a guide", {"research"}, set()),
    ("perplexity-research", "src", "do a web research pass on our main competitor and focus on what is new",
     {"research"}, set()),
    ("perplexity-research", "src", "what is new about our main competitor since last month?", {"research"}, set()),
    ("strategic-reading", "src", "research our pricing through the lens of a budget buyer", {"research"}, set()),
    ("skill-optimizer", "src", "tune this skill against the benchmark I wrote", {"loop-meta"}, set()),
    ("skill-optimizer", "src", "tighten the instructions in this skill so it improves", {"loop-meta"}, set()),
    ("fact-check", "src", "what should I have for breakfast", set(), NEW_TARGETS),
    ("context-audit", "src", "estimate the token count of this prompt before I send it", set(), NEW_TARGETS),
    ("daily-task-manager", "src", "what did I finish last week?", set(), NEW_TARGETS),
    ("data-loss-gate", "src", "clean up the stale pages and orphaned files in the docs folder", set(), NEW_TARGETS),
]


def _source_file(ws: Path) -> None:
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")


def setUpModule() -> None:
    global _TMP
    _TMP = tempfile.TemporaryDirectory(prefix="import-routing-")
    base = Path(_TMP.name)
    WS["empty"] = base / "empty"
    WS["empty"].mkdir()
    WS["src"] = base / "src"
    _source_file(WS["src"])
    WS["planned"] = base / "planned"
    shutil.copytree(ROOT / "templates" / "starter", WS["planned"])
    (WS["planned"] / "plan").mkdir(exist_ok=True)
    (WS["planned"] / "plan" / "main_plan.md").write_text(
        "# Main Plan\n\nStatus: **READY**\n\nA synthetic plan for routing tests.\n", encoding="utf-8")
    _source_file(WS["planned"])


def tearDownModule() -> None:
    if _TMP is not None:
        _TMP.cleanup()


def _target(result: dict[str, Any]) -> str:
    """A direct route by its name, a menu as 'menu', anything else by its intent."""
    if result["kind"] == "direct":
        return str(result["label"])
    return "menu" if result["kind"] == "menu" else str(result["intent"])


def _loaded(fixture: str, text: str) -> dict[str, list[str]]:
    """Stage -> the skills it loads (and its overflow) for this request on this fixture."""
    ws = WS[fixture]
    state = cr.status(ws, cr.plan_chain(ws, cr.route(text, ws)))
    return {item["stage"]: [*item["skills"], *item.get("overflow", [])] for item in state["stages"]}


class _Attended(unittest.TestCase):
    def setUp(self) -> None:
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE"):
            os.environ.pop(key, None)

    def assertRoutes(self, fixture: str, text: str, may: set[str], must_not: set[str]) -> None:
        got = _target(cr.route(text, WS[fixture]))
        if may:
            self.assertIn(got, may, f"{text!r} on {fixture}")
        self.assertNotIn(got, must_not, f"{text!r} on {fixture}")


def _manifest(name: str) -> dict[str, Any]:
    return json.loads((ROOT / "manifests" / name).read_text(encoding="utf-8"))


def _owners(skill: str) -> list[str]:
    return [c["id"] for c in _manifest("capabilities.json")["capabilities"] if skill in c.get("skills", [])]


class Registration(unittest.TestCase):
    def test_policy_capability_and_tier(self) -> None:
        assignments = _manifest("skill_policy.json")["assignments"]
        triggers = _manifest("skill_triggers.json")
        library = triggers["library"]
        want = {"issue-triage": ("mutating", "quality"), "blast-radius": ("assurance", "quality"),
                "fact-check": ("assurance", "quality"), "arena": ("stateful", "agent-systems"),
                "app-driver": ("mutating", "quality"), "reframe": ("read-only", "planning")}
        for skill, (cls, capability) in want.items():
            with self.subTest(skill=skill):
                self.assertEqual(assignments.get(skill), cls)
                if skill == "app-driver":  # F2 made it core: review waits on its screenshots
                    self.assertIn(skill, triggers["core"])
                    self.assertNotIn(skill, library)
                else:
                    self.assertTrue(library[skill]["signals"])
                self.assertEqual(_owners(skill), [capability])

    def test_arena_asks_consent(self) -> None:
        self.assertIn("arena", CONSENT_REQUIRED)
        self.assertEqual(DATA["stages"]["plan"]["approval"], "consent")

    def test_continuous_agent_loop_moved_to_delivery(self) -> None:
        self.assertEqual(_owners("continuous-agent-loop"), ["delivery"])
        signals = _manifest("skill_triggers.json")["library"]["continuous-agent-loop"]["signals"]
        self.assertLessEqual({"schedule a run", "nightly run", "overnight run", "run unattended", "loop schedule",
                              "until it passes", "done predicate"}, set(signals))

    def test_reserved_phrases_stay_with_their_owners(self) -> None:
        # plan 7.4: these words belong to other skills.
        library = _manifest("skill_triggers.json")["library"]
        for skill in (*NEW_SKILLS, "continuous-agent-loop"):
            if skill == "app-driver":  # core since F2: it has no signals to hold a reserved phrase
                continue
            words = " | ".join(library[skill]["signals"])
            for reserved in ("adversarial review", "transcript", "is this accurate", "before we publish"):
                with self.subTest(skill=skill, reserved=reserved):
                    self.assertNotIn(reserved, words)
            self.assertNotIn("cron", library[skill]["signals"])

    def test_merged_skill_signals(self) -> None:
        library = _manifest("skill_triggers.json")["library"]
        self.assertLessEqual({"ci failing", "checks failing", "keep it green", "babysit"},
                             set(library["cicd-release"]["signals"]))
        self.assertLessEqual({"make this impossible", "agents keep doing"}, set(library["hookify-rules"]["signals"]))
        self.assertIn("through the lens of", library["competitive-platform-analysis"]["signals"])
        # revise-plan is a core skill (no signals): its new phrases are a direct route shown as revise
        # (its own name, revise-notes, keeps recipe_hash on the right target).
        revise = [t for t in DATA["direct"] if (t.get("label") or t["name"]) == "revise"]
        self.assertTrue(any({"meeting notes", "call notes", "from our call"} <= set(t["phrases"]) for t in revise))

    def test_issue_triage_recipe_has_no_deploy_entry(self) -> None:
        recipe = next(r for r in DATA["recipes"] if r["intent"] == "issue-triage")
        self.assertEqual([e["stage"] for e in recipe["stages"]], ["triage", "diagnose", "test", "review", "security"])
        self.assertEqual(DATA["stages"]["triage"]["exit"], "noted")
        result = cr.route("triage the new bug reports and fix the ones that reproduce, then ship it", WS["src"])
        self.assertEqual(result["intent"], "issue-triage")
        self.assertFalse({"deploy", "deploy-prep"} & set(result["stages"]))

    def test_cicd_release_is_the_first_diagnose_signal_specialist(self) -> None:
        signal = [s["skill"] for s in DATA["stages"]["diagnose"]["specialists"] if s["when"] == "signal"]
        self.assertEqual(signal[0], "cicd-release")


class Reachability(_Attended):
    def test_each_skill_loads_from_at_least_two_phrases(self) -> None:
        for skill, (positives, _) in REACH.items():
            self.assertGreaterEqual(len(positives), 2, skill)
            for fixture, text, stage in positives:
                with self.subTest(skill=skill, text=text, fixture=fixture):
                    loaded = _loaded(fixture, text)
                    self.assertIn(stage, loaded, loaded)
                    self.assertIn(skill, loaded[stage], loaded)

    def test_each_skill_stays_out_of_its_negatives(self) -> None:
        for skill, (_, negatives) in REACH.items():
            self.assertGreaterEqual(len(negatives), 2, skill)
            for fixture, text in negatives:
                with self.subTest(skill=skill, text=text, fixture=fixture):
                    loaded = _loaded(fixture, text)
                    self.assertFalse([stage for stage, skills in loaded.items() if skill in skills], loaded)

    def test_cicd_release_loads_in_diagnose_only_on_ci_words(self) -> None:
        for text in ("keep fixing CI until it's green", "the checks failing on main, fix them",
                     "ci is red, please babysit it"):
            with self.subTest(text=text):
                self.assertIn("cicd-release", _loaded("src", text)["diagnose"])
        self.assertNotIn("cicd-release", _loaded("src", "fix the login bug")["diagnose"])

    def test_meeting_notes_revise_only_a_plan(self) -> None:
        text = "here are my meeting notes from the investor call"
        self.assertEqual(_target(cr.route(text, WS["planned"])), "revise")
        self.assertNotEqual(_target(cr.route(text, WS["src"])), "revise")
        self.assertEqual(_target(cr.route("build the meeting notes feature", WS["planned"])), "build-feature")

    def test_named_arena_is_a_named_chain_that_asks(self) -> None:
        result = cr.route("/arena compare two checkout layouts", WS["src"])
        self.assertEqual((result["kind"], result["stages"][0]), ("named", "named"))
        state = cr.status(WS["src"], cr.plan_chain(WS["src"], result))
        named = next(i for i in state["stages"] if i["stage"] == "named")
        self.assertEqual((named["skills"], named["approval"]), (["arena"], True))

    def test_arena_trims_plan_product_to_plan(self) -> None:
        for text in ("throw it in the arena", "prototype both layouts and compare"):
            with self.subTest(text=text):
                self.assertEqual(cr.route(text, WS["src"])["stages"], ["plan"])

    def test_conditional_skills_are_listed_first_on_words(self) -> None:
        # plan 7.4: app-driver first in cover and a frontend test-stage add; reframe first in research and answer.
        for stage, skill in (("cover", "app-driver"), ("research", "reframe"), ("answer", "reframe")):
            with self.subTest(stage=stage):
                first = DATA["stages"][stage]["specialists"][0]
                self.assertEqual((first["skill"], first["when"]), (skill, "words"))
        frontend = next(r for r in DATA["recipes"] if r["intent"] == "frontend")
        test = next(e for e in frontend["stages"] if e["stage"] == "test")
        self.assertEqual([(a["skill"], a["when"]) for a in test["add"]], [("app-driver", "words")])

    def test_reframe_steals_nothing_from_council_grill_or_revise_plan(self) -> None:
        for fixture, text, owner in (
            ("src", "council: decide between postgres and dynamo, what are the expert terms", "council"),
            ("src", "plan the product and grill me on the expert terms we use", "grill"),
            ("src", "plan the product: run a planning interview on what this is called", "grill"),
            ("planned", "actually the auth should use magic links", "revise-plan"),
        ):
            with self.subTest(text=text):
                skills = {s for stage in _loaded(fixture, text).values() for s in stage}
                self.assertIn(owner, skills)
                self.assertNotIn("reframe", skills)

    def test_qa_validation_routes_e2e_proof_to_app_driver(self) -> None:
        body = (ROOT / "skills" / "qa-validation" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("skills/app-driver/SKILL.md", body)


class ExistingRoutesUntouched(_Attended):
    def test_no_existing_golden_phrase_loads_a_new_skill(self) -> None:
        from test_chain_router import GOLDEN

        self.assertGreaterEqual(len(GOLDEN), 100)
        for fixture, text, _ in GOLDEN:
            with self.subTest(fixture=fixture, text=text):
                result = cr.route(text, WS[fixture])
                self.assertNotIn(_target(result), NEW_TARGETS)
                loaded = {s for skills in _loaded(fixture, text).values() for s in skills}
                self.assertFalse(loaded & set(NEW_SKILLS), loaded)

    def test_every_recipe_example_still_routes_to_its_recipe(self) -> None:
        for recipe in DATA["recipes"]:
            with self.subTest(intent=recipe["intent"]):
                self.assertEqual(cr.route(recipe["example"], WS["src"])["intent"], recipe["intent"])


class PlanRows(_Attended):
    def test_import_plan_7_5(self) -> None:
        for fixture, text, may, must_not, loads, not_loads in PLAN_ROWS:
            with self.subTest(text=text, fixture=fixture):
                self.assertRoutes(fixture, text, may, must_not)
                skills = {s for stage in _loaded(fixture, text).values() for s in stage}
                if loads:
                    self.assertIn(loads, skills)
                if not_loads:
                    self.assertNotIn(not_loads, skills)


class D22(_Attended):
    def test_rows(self) -> None:
        for fixture, text, may, must_not in D22_ROWS:
            with self.subTest(text=text, fixture=fixture):
                self.assertRoutes(fixture, text, may, must_not)

    def test_the_except_phrases(self) -> None:
        recipes = {r["intent"]: r for r in DATA["recipes"]}
        self.assertIn("keep working autonomously", recipes["agent-product"]["except"])
        self.assertLessEqual({"onboarding flow", "user onboarding", "onboarding screen"},
                             set(recipes["onboarding"]["except"]))
        self.assertLessEqual({"fix ci", "ci is red", "ci failing", "checks failing"}, set(recipes["fix-bug"]["triggers"]))


class GbrainReworded(_Attended):
    def test_rows(self) -> None:
        self.assertGreaterEqual(len(GBRAIN), 30)
        for source, fixture, text, may, must_not in GBRAIN:
            with self.subTest(source=source, text=text, fixture=fixture):
                self.assertRoutes(fixture, text, may, must_not)


if __name__ == "__main__":
    unittest.main()
