"""Routing layer of the /loop-engine work chains: the golden table and the parsers behind it.

Every phrase routes against temporary workspaces - an empty folder, a folder with one
source file, and a starter workspace with an initialized plan plus a source file - so the
facts the rules read (plan initialized, TASKS.yml, source tree) are synthetic and the real
`.loop-engineer/` is never touched. Routing must stay pure, so the fixtures are also
checked byte for byte after every phrase has been routed.

The state layer follows the routing tables: the coverage check and its negatives, the
when-expressions, stage skills, derived status, verify_stage for each exit kind, the
session chain, the manifest block, determinism across hash seeds, and the CLI. Each of
those tests builds its own temporary workspace with synthetic ledger rows and files.
"""

from __future__ import annotations

import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router as cr  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = cr.load()
NAMES = frozenset(p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md"))

# The user's own words, typo included: the chain they asked for, deploy gated on a target.
USER_SENTENCE = "develop -> QE -> security -> deploy preparation -> if env avaialble then ask for deployment as well"
BUILD_CHAIN = ["implement", "test", "review", "security", "deploy-prep", "deploy"]
TIE_ORDER = [
    "security-review", "performance", "fix-bug", "refactor", "add-tests", "code-review", "docs", "frontend",
    "data-ml", "agent-product", "ops-reliability", "deploy", "release-prep", "build-feature", "automation",
    "issue-triage", "plan-product", "research", "onboarding", "loop-meta", "workspace-admin",
]
REQUIRED_KEYS = {
    "kind", "intent", "label", "matched", "stages", "mode", "modifiers", "ignored", "skipped", "forced", "menu",
    "bootstrap_plan", "question",
}
MOD_KEYS = {
    "ship": "ship_requested", "secure": "security_relevant", "env": "env_hint", "prelaunch": "prelaunch",
    "commit": "commit_requested", "no_tail": "no_tail", "conditional": "conditional_deploy", "planless": "planless",
}

# (fixture, text, expectations). Fixtures: empty, src (one source file), planned
# (starter copy, initialized plan, TASKS.yml, one source file). Expectation keys are
# route() keys, or the MOD_KEYS shorthands for modifiers; skipped and ignored list stages.
GOLDEN: list[tuple[str, str, dict[str, Any]]] = [
    # Spec golden routes, part 1.
    ("src", "build the login feature and ship it",
     {"intent": "build-feature", "stages": BUILD_CHAIN, "ship": True, "secure": True, "commit": True, "gates": {}}),
    ("src", "fix: checkout returns 500",
     {"intent": "fix-bug", "stages": ["diagnose", "test", "review", "security"], "ship": False}),
    ("src", "security review before launch",
     {"intent": "security-review", "stages": ["security", "deploy-prep"], "prelaunch": True, "ship": False}),
    ("src", USER_SENTENCE,
     {"kind": "pipeline", "intent": "build-feature", "stages": BUILD_CHAIN, "gates": {"deploy": "deploy-target"},
      "ship": False, "conditional": True}),
    ("src", "develop the payments feature", {"intent": "build-feature", "secure": True}),
    ("src", "add rate limiting to the api endpoint, but don't deploy",
     {"intent": "build-feature", "skipped": ["deploy"], "ship": False}),
    ("src", "redeploy staging", {"intent": "deploy", "env": "staging", "ship": True}),
    ("src", "deploy to staging", {"intent": "deploy", "env": "staging", "ship": True}),
    ("src", "the deployment plan needs updating",
     {"kind": "named", "named": ["deployment-plan"], "stages": ["named", "test", "review"]}),
    ("src", "write a deployment plan for aws", {"kind": "named", "named": ["deployment-plan"]}),
    ("src", "fix the release build", {"intent": "fix-bug"}),
    ("planned", "fix the plan", {"kind": "direct", "label": "revise", "stages": ["revise"]}),
    ("src", "fix a typo in the readme", {"intent": "docs"}),
    ("src", "add error handling to the payments API",
     {"intent": "build-feature", "forced_stages": {"error-handling": "implement"}}),
    ("src", "add a logout button", {"intent": "frontend", "secure": True}),
    ("src", "review my changes", {"intent": "code-review"}),
    ("src", "run the tests", {"kind": "direct", "label": "run-tests", "stages": ["test"]}),
    ("src", "where are we?", {"intent": "workspace-admin"}),
    ("src", "help me understand this codebase", {"intent": "onboarding"}),
    ("src", "which skill handles flaky hooks?", {"intent": "loop-meta"}),
    # Spec golden routes, part 2.
    ("empty", "a marketplace for local tutors with escrow payments",
     {"intent": "plan-product", "bootstrap_plan": True}),
    ("src", "add monitoring and an on-call runbook", {"intent": "ops-reliability"}),
    ("src", "update the README for the new API", {"intent": "docs"}),
    ("src", "add a migration for the orders table", {"intent": "data-ml"}),
    ("src", "build a support agent with tool calling", {"intent": "agent-product"}),
    ("src", "the dashboard is slow, speed it up", {"intent": "performance"}),
    ("src", "remove dead code in billing", {"intent": "refactor"}),
    ("src", "get it production ready", {"intent": "release-prep"}),
    ("src", "pre-launch checklist", {"intent": "release-prep", "prelaunch": True}),
    ("src", "why did we choose postgres?", {"intent": "research", "stages": ["answer"], "question": True}),
    ("src", "users can't log in after the last deploy", {"intent": "fix-bug", "ship": False, "secure": True}),
    ("src", "set up ci with github actions", {"intent": "ops-reliability"}),
    ("src", "council: postgres or dynamo?", {"intent": "plan-product", "stages": ["plan"], "decision_only": True}),
    ("src", "add a dark mode toggle to settings page", {"intent": "frontend"}),
    ("src", "skip security and deploy the hotfix to prod",
     {"intent": "deploy", "skipped": ["security"], "env": "prod", "ship": True}),
    ("src", "don't run tests, just ship", {"intent": "deploy", "ignored": ["test"], "skipped": []}),
    ("src", "add a ship date field to orders", {"intent": "build-feature", "ship": False}),
    ("src", "C:/Program Files/Git/diagnose-loop checkout 500", {"intent": "fix-bug"}),
    ("planned", "build it, no plan, a csv importer", {"intent": "build-feature", "mode": "plan-free", "planless": True}),
    ("src", "asdf qwerty", {"kind": "menu", "stages": [], "intent": None}),
    # The same words in other workspaces.
    ("empty", USER_SENTENCE,
     {"kind": "pipeline", "stages": ["plan", *BUILD_CHAIN], "bootstrap_plan": True, "gates": {"deploy": "deploy-target"}}),
    ("planned", USER_SENTENCE, {"kind": "pipeline", "stages": BUILD_CHAIN, "mode": "plan", "bootstrap_plan": False}),
    ("empty", "build the login feature and ship it",
     {"intent": "build-feature", "stages": ["plan", *BUILD_CHAIN], "bootstrap_plan": True}),
    ("planned", "build the login feature and ship it", {"intent": "build-feature", "mode": "plan", "stages": BUILD_CHAIN}),
    ("src", "fix the plan", {"kind": "menu"}),  # revise needs an initialized plan
    ("empty", "asdf qwerty", {"intent": "plan-product", "bootstrap_plan": True, "rule": 10}),
    ("planned", "asdf qwerty", {"kind": "menu", "recommended": "build-feature", "mode": "plan"}),
    ("src", "asdf qwerty please", {"kind": "menu", "recommended": "workspace-admin"}),
    ("empty", "fix: checkout returns 500", {"intent": "fix-bug", "bootstrap_plan": False}),
    # Ship verbs against ship nouns.
    ("src", "after the last deploy the dashboard is slow", {"intent": "performance", "ship": False}),
    ("src", "the shipping address form is broken", {"intent": "fix-bug", "ship": False}),
    ("src", "fix the relationship between orders and users", {"intent": "fix-bug", "ship": False}),
    ("src", "the go live date slipped, add a banner", {"intent": "build-feature", "ship": False}),
    ("src", "staging deploy logs show a 500", {"intent": "fix-bug", "ship": False}),
    ("src", "check the deployment status", {"intent": "ops-reliability", "ship": False}),
    ("src", "ship it", {"intent": "deploy", "ship": True, "commit": True}),
    ("src", "go live on friday", {"intent": "deploy", "ship": True}),
    ("src", "yes, ship it", {"intent": "deploy", "ship": True}),
    ("src", "ok go ahead and deploy to staging", {"intent": "deploy", "env": "staging"}),
    ("src", "deploy preparation for the release", {"intent": "release-prep", "ship": False}),
    ("src", "do a release check", {"intent": "release-prep", "named": ["release-check"]}),
    ("src", "skip the release check and deploy to prod", {"intent": "deploy", "skipped": ["deploy-prep"], "env": "prod"}),
    ("src", "deploy it if an environment is available",
     {"intent": "deploy", "ship": False, "conditional": True, "stages": ["test", "security", "deploy-prep", "deploy"]}),
    ("src", "build the login feature and deploy it if an environment is available",
     {"intent": "build-feature", "ship": False, "conditional": True, "stages": BUILD_CHAIN}),
    ("src", "fix the login bug and deploy it if an environment is available",
     {"intent": "fix-bug", "stages": ["diagnose", "test", "review", "security", "deploy-prep", "deploy"],
      "gates": {"deploy-prep": "deploy-target", "deploy": "deploy-target"}}),
    # Tails, commits and never-skip stages.
    ("src", "just build the csv export",
     {"intent": "build-feature", "stages": ["implement", "test", "review", "security"], "no_tail": True}),
    ("src", "build the importer but don't commit", {"intent": "build-feature", "commit": False}),
    ("src", "build the importer and commit it", {"intent": "build-feature", "commit": True}),
    ("src", "add a csv export, no need to review", {"intent": "build-feature", "ignored": ["review"]}),
    # Pipelines, direct targets and named skills.
    ("src", "build -> test -> deploy to staging",
     {"kind": "pipeline", "stages": ["implement", "test", "review", "deploy-prep", "deploy"], "env": "staging",
      "ship": True}),
    ("src", "review then security then deploy",
     {"kind": "pipeline", "label": "custom", "stages": ["review", "security", "deploy-prep", "deploy"]}),
    ("src", "implement the search api \u2192 test \u2192 review",
     {"kind": "pipeline", "label": "build-feature", "stages": ["implement", "test", "review"]}),
    ("src", "build it then test it", {"kind": "recipe", "intent": "build-feature"}),
    ("planned", "the plan is wrong, actually we should use postgres", {"kind": "direct", "label": "revise"}),
    ("planned", "actually the queue should be durable", {"kind": "direct", "label": "revise", "intent": "plan-product"}),
    ("src", "rerun the tests", {"kind": "direct", "label": "run-tests"}),
    ("src", "/adr for the queue choice", {"kind": "named", "named": ["architecture-decision-records"]}),
    ("src", "/loop-engine fix: checkout returns 500", {"intent": "fix-bug"}),
    ("src", "/all-in-one review my changes", {"intent": "code-review"}),
    ("src", "/deploy to staging", {"intent": "deploy", "env": "staging", "ship": True}),
    ("src", "/status", {"intent": "workspace-admin"}),
    # Questions.
    ("src", "explain the architecture", {"intent": "research", "stages": ["answer"]}),
    ("src", "what does the literature say about retrieval for legal search?",
     {"intent": "research", "stages": ["research"]}),
    ("src", "is it ready to ship?", {"intent": "release-prep", "ship": False}),
    ("src", "do we have tests for checkout?", {"intent": "research", "stages": ["answer"], "question": True}),
    ("src", "do the migration for the orders table", {"intent": "data-ml", "question": False}),
    ("src", "when ready, ship it", {"intent": "deploy", "ship": True, "question": False}),
    ("src", "/plan-loop council: postgres or dynamo?",
     {"intent": "plan-product", "stages": ["plan"], "decision_only": True, "matched": ["plan-loop"]}),
    # Nothing to route.
    ("src", "", {"kind": "empty", "stages": []}),
    ("src", "/loop-engine", {"kind": "empty", "stages": []}),
    ("src", "continue", {"kind": "continue", "stages": [], "intent": None}),
    # Review findings R1-R10, SAF-03, SAF-07, SAF-08: the high-severity patterns, and their counter-cases.
    ("src", "don't push to prod, just get the hotfix reviewed",
     {"kind": "menu", "ship": False, "commit": False, "env": "", "skipped": ["deploy"]}),
    ("src", "never deploy on fridays, but fix the cache bug today",
     {"intent": "fix-bug", "stages": ["diagnose", "test", "review", "security"], "ship": False, "skipped": ["deploy"]}),
    ("src", "deploy failed on staging last night", {"intent": "fix-bug", "ship": False, "env": ""}),
    ("src", "fix the bug in production: checkout returns 500", {"intent": "fix-bug", "ship": False, "env": ""}),
    ("src", "deploy the api to staging", {"intent": "deploy", "ship": True, "env": "staging"}),
    ("src", "deploy the fix for the login bug", {"intent": "fix-bug", "ship": True}),
    ("src", "how does the ci pipeline deploy to staging?", {"ship": False, "commit": False, "env": "", "question": True}),
    ("src", "add a search bar to the header and run the tests", {"intent": "build-feature"}),
    ("src", "run the tests and make a list of what fails", {"kind": "direct", "label": "run-tests"}),
    ("src", "implement oauth login with a security review", {"intent": "build-feature"}),
    ("src", "add unit tests for the new endpoint", {"intent": "add-tests"}),
    ("src", "review my changes and ship them", {"intent": "code-review", "ship": False, "commit": False}),
    ("src", "dev -> QE -> security -> deploy prep -> deploy", {"kind": "pipeline", "stages": BUILD_CHAIN}),
    ("src", "build -> QA -> sec review -> release prep -> deploy", {"kind": "pipeline", "stages": BUILD_CHAIN}),
    ("src", "implement -> deploy -> test",
     {"kind": "pipeline", "stages": ["implement", "test", "review", "deploy-prep", "deploy"]}),
    ("src", "implement -> test -> review -> no deploy",
     {"kind": "pipeline", "stages": ["implement", "test", "review"], "ship": False, "commit": False}),
    ("src", "fix the deployment plan", {"kind": "named", "named": ["deployment-plan"]}),
    ("src", "fix-bug", {"intent": "fix-bug", "rule": 7}),
    ("src", "/deploy prod", {"intent": "deploy", "env": "prod", "ship": True}),
    ("src", "why does checkout return a 500? fix it", {"intent": "fix-bug"}),
]


_TMP: tempfile.TemporaryDirectory | None = None
WS: dict[str, Path] = {}


def _source_file(workspace: Path) -> None:
    (workspace / "src").mkdir(parents=True)
    (workspace / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")


def _initialized_plan(workspace: Path) -> None:
    (workspace / "plan").mkdir(parents=True, exist_ok=True)
    (workspace / "plan" / "main_plan.md").write_text(
        "# Main Plan\n\nStatus: **READY**\n\nA synthetic plan for routing tests.\n", encoding="utf-8"
    )


def setUpModule() -> None:
    global _TMP
    _TMP = tempfile.TemporaryDirectory(prefix="chain-router-")
    base = Path(_TMP.name)
    WS["empty"] = base / "empty"
    WS["empty"].mkdir()
    WS["src"] = base / "src"
    _source_file(WS["src"])
    WS["planned"] = base / "planned"
    shutil.copytree(ROOT / "templates" / "starter", WS["planned"])
    _initialized_plan(WS["planned"])
    _source_file(WS["planned"])
    WS["plan-no-tasks"] = base / "plan-no-tasks"
    _initialized_plan(WS["plan-no-tasks"])
    _source_file(WS["plan-no-tasks"])
    WS["starter"] = base / "starter"
    shutil.copytree(ROOT / "templates" / "starter", WS["starter"])


def tearDownModule() -> None:
    if _TMP is not None:
        _TMP.cleanup()


def route(text: str, fixture: str = "src", **kwargs: Any) -> dict[str, Any]:
    return cr.route(text, WS[fixture], **kwargs)


def _stage_of(note: str) -> str:
    """'don't run tests: test always runs' -> 'test'."""
    return note.rsplit(": ", 1)[-1].split()[0]


def _listed_skills() -> set[str]:
    """Every skill a stage or recipe lists: primary, default, specialists and add entries."""
    listed = set(re.findall(r'"skill": "([^"]+)"', json.dumps(DATA)))
    for container in (*DATA["stages"].values(), *(e for r in DATA["recipes"] for e in r["stages"])):
        listed.update(container.get("primary", []))
        listed.update([container["default"]] if "default" in container else [])
    return listed


def _snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    return {p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(folder.rglob("*"))}


class RouteGoldenTable(unittest.TestCase):
    def check(self, fixture: str, text: str, expect: dict[str, Any]) -> None:
        result = route(text, fixture)
        mods = result["modifiers"]
        for key, want in expect.items():
            if key in MOD_KEYS:
                got = mods[MOD_KEYS[key]]
            elif key == "skipped":
                got = sorted(result["skipped"])
            elif key == "ignored":
                got = [_stage_of(note) for note in result["ignored"]]
            else:
                got = result[key]
            self.assertEqual(want, got, f"{key} for {text!r} in {fixture}: {json.dumps(result)[:600]}")
        if "kind" not in expect:
            self.assertEqual("recipe", result["kind"], text)

    def test_golden_phrases(self) -> None:
        self.assertGreaterEqual(len(GOLDEN), 50)
        for fixture, text, expect in GOLDEN:
            with self.subTest(fixture=fixture, text=text):
                self.check(fixture, text, expect)

    def test_every_route_has_the_contract_keys_and_serializes(self) -> None:
        for fixture, text, _ in GOLDEN:
            with self.subTest(fixture=fixture, text=text):
                result = route(text, fixture)
                self.assertLessEqual(REQUIRED_KEYS, set(result))
                self.assertIn(result["kind"], cr.KINDS)
                self.assertIn(result["mode"], ("plan", "plan-free"))
                json.dumps(result)
                for stage in result["stages"]:
                    self.assertTrue(stage == "named" or stage in DATA["stages"], stage)

    def test_the_users_sentence_gates_deploy_on_a_target_only(self) -> None:
        for fixture in ("empty", "src", "planned"):
            with self.subTest(fixture=fixture):
                result = route(USER_SENTENCE, fixture)
                self.assertEqual(BUILD_CHAIN, [s for s in result["stages"] if s != "plan"])
                deploy = next(d for d in result["stage_defs"] if d["stage"] == "deploy")
                self.assertEqual("deploy-target", deploy["when"])
                self.assertEqual({"deploy": "deploy-target"}, result["gates"])
                self.assertFalse(result["modifiers"]["ship_requested"])
                self.assertEqual(["develop", "qe", "security", "deploy preparation", "ask for deployment"],
                                 result["matched"])

    def test_skipped_and_ignored_keep_the_users_words(self) -> None:
        result = route("add rate limiting to the api endpoint, but don't deploy")
        self.assertEqual({"deploy": "user: don't deploy"}, result["skipped"])
        result = route("don't run tests, just ship")
        self.assertEqual(["don't run tests: test always runs"], result["ignored"])
        self.assertIn("test", result["stages"])

    def test_menu_offers_three_recipes_with_examples(self) -> None:
        result = route("asdf qwerty")
        self.assertEqual(3, len(result["menu"]))
        for option in result["menu"]:
            self.assertIn(option["intent"], TIE_ORDER)
            self.assertTrue(option["example"] and option["reply"])
        self.assertEqual("workspace-admin", result["recommended"])

    def test_set_up_ci_reaches_cicd_release(self) -> None:
        result = route("set up ci with github actions")
        ops = cr.resolve_stage(DATA, result["stage_defs"][0])
        self.assertEqual("ops", ops["stage"])
        self.assertIn("cicd-release", [s["skill"] for s in ops["specialists"]])

    def test_question_routes_record_why(self) -> None:
        self.assertEqual(9, route("why did we choose postgres?")["rule"])
        self.assertEqual(["why"], route("why did we choose postgres?")["matched"])
        self.assertTrue(route("why did we choose postgres?")["workspace_question"])
        self.assertFalse(route("what does the literature say about retrieval for legal search?")["workspace_question"])


class RouteRecipeExamples(unittest.TestCase):
    def test_every_example_routes_to_its_own_recipe(self) -> None:
        for recipe in DATA["recipes"]:
            for fixture in ("empty", "src", "planned"):
                with self.subTest(intent=recipe["intent"], fixture=fixture):
                    result = route(recipe["example"], fixture)
                    self.assertEqual("recipe", result["kind"])
                    self.assertEqual(recipe["intent"], result["intent"])

    def test_examples_route_without_a_workspace(self) -> None:
        for recipe in DATA["recipes"]:
            with self.subTest(intent=recipe["intent"]):
                self.assertEqual(recipe["intent"], cr.route(recipe["example"])["intent"])


class RouteWorkspaceFacts(unittest.TestCase):
    def test_plan_mode_needs_an_initialized_plan_and_tasks(self) -> None:
        self.assertEqual("plan", route("add a csv export", "planned")["mode"])
        self.assertEqual("plan-free", route("add a csv export", "plan-no-tasks")["mode"])
        self.assertEqual("plan-free", route("add a csv export", "starter")["mode"])
        self.assertEqual("plan-free", route("add a csv export", "src")["mode"])

    def test_planless_words_force_plan_free(self) -> None:
        self.assertEqual("plan-free", route("add a csv export without a plan", "planned")["mode"])

    def test_revise_needs_an_initialized_plan(self) -> None:
        self.assertEqual("revise", route("fix the plan", "plan-no-tasks")["label"])
        self.assertNotEqual("direct", route("fix the plan", "starter")["kind"])

    def test_no_workspace_is_an_empty_folder(self) -> None:
        result = cr.route("build a csv importer")
        self.assertEqual(["plan", "implement"], result["stages"][:2])
        self.assertTrue(result["bootstrap_plan"])
        self.assertEqual({"plan": "empty product"}, result["inserted"])
        self.assertEqual("plan-product", cr.route("asdf qwerty")["intent"])

    def test_an_empty_product_is_not_bootstrapped_for_planless_or_decision_only_work(self) -> None:
        self.assertFalse(route("build a csv importer, no plan", "empty")["bootstrap_plan"])
        self.assertEqual(["plan"], route("council: postgres or dynamo?", "empty")["stages"])
        self.assertFalse(route("council: postgres or dynamo?", "empty")["bootstrap_plan"])


class RouteContinuation(unittest.TestCase):
    PREVIOUS = {
        "intent": "build-feature", "label": "build-feature", "mode": "plan-free", "matched": ["build"],
        "stages": [{"stage": stage, "when": "always"} for stage in BUILD_CHAIN],
        "modifiers": {"ship_requested": False, "env_hint": ""}, "skipped": {"security": "user: skip security"},
    }

    def test_continuation_keeps_the_active_chain(self) -> None:
        for text in ("continue", "keep going", "ok", "go ahead please", "yes"):
            with self.subTest(text=text):
                result = route(text, previous=self.PREVIOUS)
                self.assertEqual("continue", result["kind"])
                self.assertTrue(result["resumed"])
                self.assertEqual("build-feature", result["intent"])
                self.assertEqual(BUILD_CHAIN, result["stages"])
                self.assertEqual({"security": "user: skip security"}, result["skipped"])
                self.assertFalse(result["modifiers"]["ship_requested"])

    def test_ship_words_ship_only_a_chain_that_can_deploy(self) -> None:
        result = route("yes, ship it to staging", previous=self.PREVIOUS)
        self.assertEqual("continue", result["kind"])
        self.assertTrue(result["modifiers"]["ship_requested"])
        self.assertEqual("staging", result["modifiers"]["env_hint"])
        # CR-03: a chain that changes code but has no deploy gains the deploy tail.
        fix = {"intent": "fix-bug", "stages": ["diagnose", "test", "review"], "modifiers": {}}
        result = route("ok, ship it", previous=fix)
        self.assertEqual("continue", result["kind"])
        self.assertTrue(result["modifiers"]["ship_requested"])
        self.assertEqual(result["stages"], ["diagnose", "test", "review", "deploy-prep", "deploy"])
        self.assertEqual(result["inserted"], {"deploy-prep": cr.SHIP_TAIL_ADDED, "deploy": cr.SHIP_TAIL_ADDED})
        review = {"intent": "code-review", "stages": ["review", "test"], "modifiers": {}}
        result = route("ok, ship it", previous=review)
        self.assertEqual(("continue", ["review", "test"]), (result["kind"], result["stages"]))
        self.assertFalse(result["modifiers"]["ship_requested"])

    def test_a_bare_ship_it_ships_the_active_chain(self) -> None:
        for text, env in (("ship it", ""), ("deploy it to staging", "staging"), ("ship it please", "")):
            with self.subTest(text=text):
                result = route(text, previous=self.PREVIOUS)
                self.assertEqual(("continue", "build-feature", True), (result["kind"], result["intent"], result["resumed"]))
                self.assertEqual(BUILD_CHAIN, result["stages"])
                self.assertEqual((True, env), (result["modifiers"]["ship_requested"], result["modifiers"]["env_hint"]))
        fix = {"intent": "fix-bug", "stages": ["diagnose", "test", "review"], "modifiers": {}}
        self.assertEqual(route("ship it", previous=fix)["stages"][-2:], ["deploy-prep", "deploy"])
        # A chain that cannot ship (review only, or its deploy declined) routes 'ship it' as before.
        review = {"intent": "code-review", "stages": ["review", "test"], "modifiers": {}}
        declined = {**self.PREVIOUS, "skipped": {"deploy": "user: don't deploy"}}
        for previous in (review, declined):
            with self.subTest(previous=previous["intent"], skipped=previous.get("skipped")):
                result = route("ship it", previous=previous)
                self.assertEqual(("recipe", "deploy", False), (result["kind"], result["intent"], result["resumed"]))
        # More than a ship request is a new request.
        self.assertEqual(route("fix the login bug and ship it", previous=self.PREVIOUS)["intent"], "fix-bug")

    def test_empty_text_resumes_or_falls_back_to_legacy(self) -> None:
        resumed = route("", previous=self.PREVIOUS)
        self.assertEqual(("empty", True, BUILD_CHAIN), (resumed["kind"], resumed["resumed"], resumed["stages"]))
        legacy = route("")
        self.assertEqual(("empty", False, []), (legacy["kind"], legacy["resumed"], legacy["stages"]))

    def test_a_new_request_is_not_a_continuation(self) -> None:
        result = route("fix: checkout returns 500", previous=self.PREVIOUS)
        self.assertEqual(("recipe", "fix-bug"), (result["kind"], result["intent"]))


class RoutePurity(unittest.TestCase):
    def test_routing_writes_nothing(self) -> None:
        before = {name: _snapshot(folder) for name, folder in WS.items()}
        for fixture, text, _ in GOLDEN:
            route(text, fixture)
        for name in WS:
            route("build the login feature and ship it", name, previous=RouteContinuation.PREVIOUS)
        after = {name: _snapshot(folder) for name, folder in WS.items()}
        self.assertEqual(before, after)
        for folder in WS.values():
            self.assertFalse((folder / ".loop").exists(), folder)
            self.assertFalse((folder / ".loop" / "session.json").exists(), folder)


class RouteManifest(unittest.TestCase):
    def test_stages_and_recipes(self) -> None:
        self.assertEqual(23, len(DATA["stages"]))
        self.assertEqual(TIE_ORDER, [r["intent"] for r in DATA["recipes"]])
        self.assertEqual(BUILD_CHAIN, [s["stage"] for s in cr._recipe_by_intent(DATA, "build-feature")["stages"]])
        self.assertTrue(cr.load(ROOT)["recipes"])

    def test_replies_are_short_and_the_given_ones_verbatim(self) -> None:
        replies = {r["intent"]: r["reply"] for r in DATA["recipes"]}
        for owner, reply in [*replies.items(), *((d["name"], d["reply"]) for d in DATA["direct"])]:
            with self.subTest(owner=owner):
                self.assertTrue(reply)
                self.assertLessEqual(len(reply.split()), 30)
        self.assertEqual("What was broken, the root cause, the fix, and the failing-then-passing test run ids.",
                         replies["fix-bug"])
        self.assertEqual("What was built, the decisions made and why, each stage's evidence id, and what remains open.",
                         replies["build-feature"])
        self.assertEqual("Environment, provider, resources created (from plan/CLOUD_INVENTORY.md), the approval given, "
                         "and how to roll back.", replies["deploy"])

    def test_tdd_follows_the_primary(self) -> None:
        listing = 0
        for name, stage in DATA["stages"].items():
            skills = [s["skill"] for s in stage.get("specialists", [])]
            if "tdd" in stage.get("primary", []):
                listing += 1
                self.assertEqual("tdd", stage["primary"][-1], name)
            elif "tdd" in skills:
                listing += 1
                self.assertEqual({"skill": "tdd", "when": "always"}, stage["specialists"][0], name)
        self.assertGreaterEqual(listing, 3)
        for recipe in DATA["recipes"]:
            for entry in recipe["stages"]:
                resolved = cr.resolve_stage(DATA, entry)
                if any(s["skill"] == "tdd" for s in resolved["specialists"]):
                    with self.subTest(recipe=recipe["intent"], stage=entry["stage"]):
                        self.assertEqual("tdd", resolved["specialists"][0]["skill"])

    def test_plan_mode_implement_picks(self) -> None:
        implement = cr.resolve_stage(DATA, {"stage": "implement"})
        holds = {"always", "plan-mode"}  # plan mode, focus covered, source tree present, no signals
        picks = implement["primary"] + [s["skill"] for s in implement["specialists"] if s["when"] in holds]
        self.assertEqual(["implementation-planner", "tdd", "feature-workflow"], picks[: DATA["max_stage_skills"]])

    def test_develop_product_is_listed_nowhere_and_exempt(self) -> None:
        self.assertIn("develop-product", DATA["reachability_exempt"])
        self.assertIn("loop-engine", DATA["reachability_exempt"])
        self.assertNotIn("develop-product", _listed_skills())
        self.assertNotIn("loop-engine", _listed_skills())

    def test_frontend_animation_is_conditional_and_never_primary(self) -> None:
        for name, stage in DATA["stages"].items():
            self.assertNotIn("frontend-animation", stage.get("primary", []), name)
        for recipe in DATA["recipes"]:
            for entry in recipe["stages"]:
                self.assertNotIn("frontend-animation", entry.get("primary", []), recipe["intent"])
        implement = cr._recipe_by_intent(DATA, "frontend")["stages"][0]
        self.assertIn({"skill": "frontend-animation", "when": "frontend-signals"}, implement["add"])

    def test_revise_pattern_is_a_word_boundary_regex(self) -> None:
        revise = next(d for d in DATA["direct"] if d["name"] == "revise")
        for pattern in revise["patterns"]:
            self.assertFalse(re.search(r"[\x00-\x1f]", pattern), repr(pattern))
            self.assertTrue(re.search(pattern, "actually the queue should be durable"))
            self.assertFalse(re.search(pattern, "factually it shouldn't matter"))

    def test_deploy_is_gated_and_always_asks(self) -> None:
        deploy = DATA["stages"]["deploy"]
        self.assertIs(True, deploy["approval"])
        self.assertEqual({"deploy-target", "ship-requested"}, set(deploy["when"].split("|")))
        for recipe in DATA["recipes"]:
            stages = [s["stage"] for s in recipe["stages"]]
            if "deploy" in stages:
                with self.subTest(recipe=recipe["intent"]):
                    self.assertLess(stages.index("deploy-prep"), stages.index("deploy"))
                    when = cr.stage_when(DATA, recipe["stages"][stages.index("deploy")])
                    self.assertTrue({"deploy-target", "ship-requested"} & set(re.split(r"[|+]", when)), when)

    def test_triggers_are_unique_and_lowercase(self) -> None:
        seen: dict[str, str] = {}
        for recipe in DATA["recipes"]:
            for trigger in recipe["triggers"]:
                self.assertEqual(trigger.lower(), trigger)
                self.assertNotIn(trigger, seen, f"{trigger} in {seen.get(trigger)} and {recipe['intent']}")
                seen[trigger] = recipe["intent"]
        for aliases in DATA["stage_aliases"].values():
            self.assertEqual([a.lower() for a in aliases], aliases)

    def test_listed_skills_and_anchors_exist(self) -> None:
        self.assertEqual(set(), _listed_skills() - NAMES)
        intents = set(TIE_ORDER)
        for skill, intent in DATA["anchors"].items():
            self.assertIn(skill, NAMES)
            self.assertIn(intent, intents)

    def test_vocabulary_lives_in_the_manifest(self) -> None:
        for key in ("negation", "ship", "deploy_prep", "prelaunch", "no_tail", "light", "planless", "commit", "env",
                    "conditional_deploy", "security_relevant", "question"):
            self.assertIn(key, DATA["modifiers"])


class ModifierNegation(unittest.TestCase):
    def mods(self, text: str) -> dict[str, Any]:
        return cr.modifiers(text, DATA)[0]

    def test_never_skip_stages_are_ignored(self) -> None:
        for text, stage in [("don't run tests", "test"), ("no need to review it", "review"),
                            ("skip testing", "test"), ("do not implement it yet", "implement")]:
            with self.subTest(text=text):
                mods = self.mods(text)
                self.assertEqual({}, mods["skipped"])
                self.assertEqual([stage], [_stage_of(note) for note in mods["ignored"]])

    def test_other_stages_are_skipped_with_the_users_words(self) -> None:
        for text, stage, said in [
            ("skip security", "security", "skip security"),
            ("don't deploy", "deploy", "don't deploy"),
            ("no need to ship it", "deploy", "no need to ship"),
            ("without the release check", "deploy-prep", "without the release check"),
            ("skip the deploy prep", "deploy-prep", "skip the deploy prep"),
        ]:
            with self.subTest(text=text):
                mods = self.mods(text)
                self.assertEqual({stage: f"user: {said}"}, mods["skipped"])
                self.assertFalse(mods["ship_requested"])

    def test_negated_words_are_masked_out_of_scoring(self) -> None:
        mods, masked = cr.modifiers("add a csv export but don't deploy", DATA)
        self.assertNotIn("deploy", masked)
        self.assertEqual(len("add a csv export but don't deploy"), len(masked))


class ModifierShip(unittest.TestCase):
    def mods(self, text: str) -> dict[str, Any]:
        return cr.modifiers(text, DATA)[0]

    def test_ship_verbs_request_a_ship(self) -> None:
        for text in ("ship it", "deploy to staging", "redeploy staging", "push to prod", "go live", "release it",
                     "roll it out", "please deploy the api"):
            with self.subTest(text=text):
                self.assertTrue(self.mods(text)["ship_requested"])

    def test_ship_nouns_do_not(self) -> None:
        for text in ("after the last deploy", "a ship date", "the shipping address", "relationship",
                     "add ship date to orders", "the go live date", "staging deploy logs"):
            with self.subTest(text=text):
                mods = self.mods(text)
                self.assertFalse(mods["ship_requested"])
                self.assertEqual([], mods["ship_words"])

    def test_deploy_prep_phrases_never_ship(self) -> None:
        for text in ("deploy preparation", "deployment preparation", "deploy prep", "release check",
                     "get it ready to deploy"):
            with self.subTest(text=text):
                self.assertEqual([], self.mods(text)["ship_words"])

    def test_a_typed_slash_deploy_is_left_to_named_skills(self) -> None:
        mods, masked = cr.modifiers("/deploy to staging", DATA)
        self.assertEqual([], mods["ship_words"])
        self.assertIn("/deploy", masked)
        self.assertEqual("staging", mods["env_hint"])

    def test_ship_words_are_masked_so_the_work_scores(self) -> None:
        mods, masked = cr.modifiers("build the login feature and ship it", DATA)
        self.assertEqual(["ship it"], mods["ship_words"])
        self.assertNotIn("ship", masked)
        self.assertEqual("build-feature", cr.score(masked, DATA)[0]["intent"])

    def test_env_hints(self) -> None:
        for text, env in [("redeploy staging", "staging"), ("deploy to development", "dev"),
                          ("ship it to production", "prod"), ("push to prod", "prod"), ("deploy on stage", "staging"),
                          ("ship it", "")]:
            with self.subTest(text=text):
                self.assertEqual(env, self.mods(text)["env_hint"])

    def test_conditional_deploy_waits_for_a_target(self) -> None:
        for text in ("deploy it if an environment is available", "if env avaialble then ask for deployment",
                     "once staging exists, deploy"):
            with self.subTest(text=text):
                mods = self.mods(text)
                self.assertTrue(mods["conditional_deploy"])
                self.assertFalse(mods["ship_requested"])
        self.assertFalse(self.mods("deploy it when the review passes")["conditional_deploy"])
        self.assertTrue(self.mods("deploy it when the review passes")["ship_requested"])
        self.assertFalse(self.mods("if the env is ready, add a banner")["conditional_deploy"])


class ModifierFlags(unittest.TestCase):
    def mods(self, text: str) -> dict[str, Any]:
        return cr.modifiers(text, DATA)[0]

    def assertFlag(self, key: str, yes: tuple[str, ...], no: tuple[str, ...]) -> None:
        for text in yes:
            with self.subTest(key=key, text=text):
                self.assertTrue(self.mods(text)[key])
        for text in no:
            with self.subTest(key=key, text=text):
                self.assertFalse(self.mods(text)[key])

    def test_prelaunch(self) -> None:
        self.assertFlag("prelaunch", ("security review before launch", "before the release", "pre-launch checklist"),
                        ("launch the importer", "release notes"))

    def test_no_tail(self) -> None:
        self.assertFlag("no_tail", ("just build it", "only the backend"), ("adjust the layout", "build it"))

    def test_light(self) -> None:
        self.assertFlag("light", ("quick fix for the footer", "a tiny change", "one-line fix", "trivial typo"),
                        ("fix the footer",))

    def test_planless(self) -> None:
        self.assertFlag("planless", ("no plan, just build", "without a plan", "skip planning", "plan-free build"),
                        ("plan the product",))
        self.assertNotIn("plan", cr.modifiers("build it without a plan", DATA)[1])

    def test_commit(self) -> None:
        self.assertFlag("commit_requested", ("commit it", "build it and commit", "ship it"),
                        ("build it", "ship it but don't commit", "don't commit"))
        self.assertEqual(["commit"], self.mods("don't commit")["vetoed"])

    def test_security_relevant(self) -> None:
        self.assertFlag("security_relevant",
                        ("fix the login redirect", "rotate the api token", "encrypt the backups", "slow sql query",
                         "add a logout button", "checkout returns 500"),
                        ("add a csv export", "rename the button"))


class PipelineParser(unittest.TestCase):
    def stages(self, text: str) -> list[str] | None:
        piped = cr.pipeline(text, DATA)
        return None if piped is None else piped["stages"]

    def test_arrows_need_two_segments_and_then_needs_three(self) -> None:
        self.assertEqual(["implement", "test", "review"], self.stages("build -> test"))
        self.assertIsNone(self.stages("build -> it"))
        self.assertIsNone(self.stages("build it then test it"))
        self.assertEqual(["implement", "test", "review"], self.stages("build then test then review"))

    def test_every_arrow_form_is_an_arrow(self) -> None:
        for text in ("build -> test", "build => test", "build \u2192 test", "build > test", "build --> test"):
            with self.subTest(text=text):
                self.assertEqual(["implement", "test", "review"], self.stages(text))
        self.assertEqual(("a then b then c then d then e", True), cr.normalize_text("a -> b => c \u2192 d > e"))
        self.assertEqual(("build it", False), cr.normalize_text("  build   it "))

    def test_unknown_segments_are_dropped_and_repeats_removed(self) -> None:
        piped = cr.pipeline("develop -> make coffee -> review", DATA)
        self.assertEqual(["implement", "test", "review"], piped["stages"])
        self.assertEqual(["develop", "review"], piped["matched"])
        self.assertEqual(["implement", "test", "review"], self.stages("build -> test -> build -> review"))

    def test_test_and_review_follow_code_and_deploy_prep_precedes_deploy(self) -> None:
        piped = cr.pipeline("code -> deploy", DATA)
        self.assertEqual(["implement", "test", "review", "deploy-prep", "deploy"], piped["stages"])
        self.assertEqual({"test", "review", "deploy-prep"}, set(piped["inserted"]))
        self.assertEqual(["review", "deploy-prep", "deploy"], self.stages("review -> deploy"))
        self.assertEqual(["deploy-prep", "deploy"], self.stages("deploy -> release check"))

    def test_labels(self) -> None:
        self.assertEqual("build-feature", cr.pipeline("build -> test", DATA)["label"])
        piped = cr.pipeline("test -> review", DATA)
        self.assertEqual(("custom", ["test", "review"], {}), (piped["label"], piped["stages"], piped["inserted"]))

    def test_the_users_sentence(self) -> None:
        piped = cr.pipeline(USER_SENTENCE, DATA)
        self.assertEqual(BUILD_CHAIN, piped["stages"])
        self.assertEqual({"review": "required after a code change"}, piped["inserted"])

    def test_a_typed_deploy_ships_unless_conditional(self) -> None:
        result = route("build -> test -> ship it")
        self.assertTrue(result["modifiers"]["ship_requested"])
        whens = {d["stage"]: d["when"] for d in result["stage_defs"]}
        self.assertEqual(("ship-requested", "ship-requested"), (whens["deploy-prep"], whens["deploy"]))
        self.assertEqual({}, result["gates"])


class NamedSkills(unittest.TestCase):
    def named(self, text: str) -> list[str]:
        return cr.named_skills(text, DATA, NAMES)[0]

    def test_slash_names_and_aliases(self) -> None:
        self.assertEqual(["architecture-decision-records"], self.named("/adr for the queue"))
        self.assertEqual(["diagnose-loop"], self.named("/loop-diagnose-loop checkout 500"))
        self.assertEqual(["plan-loop"], self.named("/startup-discovery-loop"))

    def test_the_orchestrator_is_ignored(self) -> None:
        self.assertEqual([], self.named("/loop-engine /all-in-one ship it"))

    def test_single_word_names_count_only_with_a_slash(self) -> None:
        self.assertEqual([], self.named("deploy the docs and test it"))
        self.assertEqual(["deploy", "docs", "test"], self.named("/deploy the /docs and /test it"))

    def test_multi_word_names_count_spaced_or_hyphenated(self) -> None:
        for text in ("write a deployment plan", "refresh deployment-plan"):
            with self.subTest(text=text):
                named, masked = cr.named_skills(text, DATA, NAMES)
                self.assertEqual(["deployment-plan"], named)
                self.assertNotIn("plan", masked)

    def test_an_anchor_picks_its_recipe(self) -> None:
        result = route("/diagnose-loop the importer hangs")
        self.assertEqual(("fix-bug", 7, ["diagnose-loop"]), (result["intent"], result["rule"], result["matched"]))

    def test_other_named_skills_are_forced_into_the_stage_that_lists_them(self) -> None:
        result = route("add error handling to the payments API")
        self.assertEqual(["error-handling"], result["forced"])
        implement = next(d for d in result["stage_defs"] if d["stage"] == "implement")
        self.assertEqual(["error-handling"], implement["forced"])

    def test_a_named_deploy_ships_and_its_stage_runs(self) -> None:
        result = route("/diagnose-loop the importer, then /deploy")
        self.assertEqual("fix-bug", result["intent"])
        self.assertEqual({"deploy": "deploy"}, result["forced_stages"])
        self.assertTrue(result["modifiers"]["ship_requested"])
        self.assertEqual(["deploy-prep", "deploy"], result["stages"][-2:])

    def test_without_a_recipe_the_named_skills_are_the_chain(self) -> None:
        result = route("/council /grill /scope /santa-method")
        self.assertEqual("named", result["kind"])
        self.assertEqual(["council", "grill", "scope"], result["stage_defs"][0]["skills"])
        self.assertEqual(["named", "test", "review"], result["stages"])
        self.assertEqual({"test": "code-changed", "review": "code-changed"}, result["gates"])

    def test_git_bash_mangled_commands_are_restored(self) -> None:
        self.assertEqual(("/diagnose-loop checkout 500", False),
                         cr.normalize_text("C:/Program Files/Git/diagnose-loop checkout 500"))
        self.assertEqual("/diagnose-loop the ci/cd job fails",
                         cr.normalize_text("C:/Program Files/Git/diagnose-loop the ci/cd job fails")[0])
        self.assertEqual("/diagnose-loop", cr.normalize_text("C:\\Program Files\\Git\\diagnose-loop")[0])


# ============================================================================ state layer
#
# Everything below runs on its own temporary workspace with synthetic ledger rows and
# files. Setup files are backdated two hours and every chain "started" an hour ago, so
# whether a piece of evidence came after the chain start is never a same-second race.

AGE = 7200
START_AGO = 3600
SMALL = "def main() -> None:\n    pass\n"
BIG = "".join(f"def step_{n}() -> int:\n    return {n}\n" for n in range(6))
SPEC = "# Chain spec\n\nExport the rows as CSV.\n\n## Acceptance\n\n- the export downloads a CSV file\n"
READY_PLAN = "# Main Plan\n\nStatus: **READY**\n\nA synthetic plan for state tests.\n"
UNINITIALIZED_PLAN = "# Main Plan\n\nStatus: **UNINITIALIZED**\n"
DEPLOYMENT_PLAN = (
    "# Deployment plan\n\n| Decision | Value | Source |\n|---|---|---|\n"
    "| Cloud provider | AWS | DECISIONS.md D-001 |\n\n## Environments\n\n"
    "- Development: dev\n- Staging: staging\n- Production: prod\n"
)
# A test folder under src/: release_check.assess has nothing to block on.
RELEASABLE = {"src/app.py": SMALL, "src/tests/test_app.py": "def test_main() -> None:\n    assert True\n"}
HIGH_FINDING = {"rule_id": "SEC-001", "severity": "high", "confidence": "high", "location": "src/app.py:1",
                "evidence": "a hard-coded credential", "remediation": "read it from the environment",
                "provenance": "scanner"}
OTHER_CHAIN = "C-20200101T000000-abcdef"


def _tasks_yml(status: str = "todo") -> str:
    return ("tasks:\n"
            f"  - id: T-001\n    title: Login with email and password\n    status: {status}\n"
            "  - id: T-002\n    title: Export invoices as CSV\n    status: todo\n")


def _iso(ago: float = 0.0) -> str:
    return datetime.fromtimestamp(time.time() - ago, timezone.utc).replace(microsecond=0).isoformat()


def _age(path: Path, ago: float) -> Path:
    stamp = time.time() - ago
    os.utime(path, (stamp, stamp))
    return path


def _write(ws: Path, rel: str, text: str) -> Path:
    path = ws / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _row(ws: Path, kind: str, *, fingerprint: str, passed: bool = True, ago: float = 0.0,
         **extra: Any) -> dict[str, Any]:
    """A synthetic ledger row in verification.record's shape, stamped `ago` seconds back."""
    path = ws / ".loop" / "verification.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    count = len(path.read_text(encoding="utf-8").splitlines()) if path.is_file() else 0
    row = {"id": f"V-{count + 1:04d}-synth", "recorded_at": _iso(ago), "kind": kind, "task": None,
           "command": f"synthetic {kind}", "exit_code": 0 if passed else 1, "passed": passed, "duration_s": 0.0,
           "fingerprint": fingerprint, "output_tail": ""}
    row.update(extra)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, sort_keys=True) + "\n")
    return row


def _bundle(ws: Path, chain: dict[str, Any] | None, ago: float = 30.0) -> Path:
    """F2: the evidence bundle review reads first, written for the current source by `loop bundle write` and
    aged `ago` seconds back, so a verdict written after it is newer than it."""
    import bundle

    return _age(bundle.write(ws, chain=chain)["path"], ago)


def _ledger(ws: Path) -> dict[str, dict[str, Any]]:
    path = ws / ".loop" / "verification.jsonl"
    if not path.is_file():
        return {}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return {row["id"]: row for row in rows}


def _states(state: dict[str, Any]) -> dict[str, str]:
    return {item["stage"]: item["state"] for item in state["stages"]}


def _item(state: dict[str, Any], stage: str) -> dict[str, Any]:
    return next(item for item in state["stages"] if item["stage"] == stage)


def _table_row(block: list[str], stage: str) -> str:
    return next(line for line in block if re.match(rf"\| \d+ \| {re.escape(stage)} \|", line))


class _StateCase(unittest.TestCase):
    """A fresh temp folder per test, no review provider configured, degraded notes left as found."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="chain-state-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.count = 0
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in ("LOOP_REVIEW_PROVIDER", "LOOP_REVIEW_COMMAND", "LOOP_WORKSPACE"):
            os.environ.pop(key, None)
        # A developer's loop.local.yml at the repo root must not configure a reviewer here.
        config = mock.patch("providers.load", return_value=({}, ""))
        config.start()
        self.addCleanup(config.stop)
        import degraded

        saved = list(degraded._NOTES)

        def restore() -> None:
            degraded._NOTES[:] = saved

        self.addCleanup(restore)

    def workspace(self, files: dict[str, str] | None = None) -> Path:
        self.count += 1
        ws = self.base / f"ws{self.count}"
        ws.mkdir()
        for rel, text in (files or {}).items():
            _write(ws, rel, text)
        for path in ws.rglob("*"):
            if path.is_file():
                _age(path, AGE)
        return ws

    def chain(self, ws: Path, text: str, *, ago: float = START_AGO) -> dict[str, Any]:
        chain = cr.plan_chain(ws, cr.route(text, ws))
        chain["started_at"] = _iso(ago)
        return chain

    def custom(self, ws: Path, stages: list[str], *, text: str = "a custom chain", **routed: Any) -> dict[str, Any]:
        """A chain of library stages, each offered ('always'), as an explicit pipeline would freeze it."""
        spec: dict[str, Any] = {"kind": "pipeline", "intent": "custom", "label": "custom", "original": text,
                                "mode": "plan-free", "stage_defs": [{"stage": s, "when": "always"} for s in stages],
                                "reply": "What changed, with evidence ids."}
        spec.update(routed)
        chain = cr.plan_chain(ws, spec)
        chain["started_at"] = _iso(START_AGO)
        return chain

    def assertNotYet(self, result: dict[str, Any], needle: str) -> None:
        self.assertEqual((result["ok"], result["blocked"], result["evidence_id"]), (False, False, ""), result)
        self.assertIn(needle, result["reason"])

    def assertBlocked(self, result: dict[str, Any], needle: str) -> None:
        self.assertEqual((result["ok"], result["blocked"]), (False, True), result)
        self.assertIn(needle, result["reason"])

    def approve_deploy(self, ws: Path, chain: dict[str, Any], env: str = "staging") -> str:
        """SAF-06: the user's yes to the deploy ask, recorded the way the deploy skill records it."""
        import pending_writes

        result = cr.verify_stage(ws, "deploy", env=env, chain=chain)
        self.assertNotYet(result, "needs the user's approval")
        action_id = re.search(r"act-[0-9a-f]{12}", result["reason"]).group(0)
        pending_writes.approve_action(ws, action_id)
        return action_id

    def assertClosed(self, ws: Path, chain: dict[str, Any], stage: str, result: dict[str, Any]) -> dict[str, Any]:
        """ok, and a kind=stage row for this chain, stage and source carries the evidence id."""
        self.assertEqual((result["ok"], result["blocked"]), (True, False), result)
        row = _ledger(ws)[result["evidence_id"]]
        frozen = next(s for s in chain["stages"] if s["stage"] == stage)
        self.assertEqual((row["kind"], row["chain"], row["stage"], row["exit"], row["passed"]),
                         ("stage", chain["id"], stage, frozen["exit"], True))
        self.assertEqual(row["fingerprint"], cr._fingerprint(ws))
        return row


class RealChains(unittest.TestCase):
    def test_the_shipped_manifest_passes_every_coverage_rule(self) -> None:
        self.assertEqual(cr.check(ROOT), [])

    def test_the_vocabulary_is_closed(self) -> None:
        self.assertEqual(set(cr._PREDICATE_FUNCS) | {"signal", "words"}, set(cr.PREDICATES))
        self.assertEqual(set(cr._EXIT_FUNCS), set(cr.EXITS))
        self.assertEqual({stage["exit"] for stage in DATA["stages"].values()} - set(cr.EXITS), set())
        self.assertEqual(list(cr.INTENTS), TIE_ORDER)


class CheckNegatives(unittest.TestCase):
    """One mutation of a temp copy of manifests/ and skills/ each, and exactly one error for it."""

    root: Path
    pristine: str
    _tmp: tempfile.TemporaryDirectory

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="chain-check-")
        cls.root = Path(cls._tmp.name)
        shutil.copytree(ROOT / "manifests", cls.root / "manifests")
        for skill in sorted((ROOT / "skills").glob("*/SKILL.md")):
            target = cls.root / "skills" / skill.parent.name / "SKILL.md"
            target.parent.mkdir(parents=True)
            shutil.copyfile(skill, target)
        cls.pristine = (cls.root / cr.MANIFEST).read_text(encoding="utf-8")

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def setUp(self) -> None:
        self.data = json.loads(self.pristine)
        self.addCleanup((self.root / cr.MANIFEST).write_text, self.pristine, encoding="utf-8")

    def recipe(self, intent: str) -> dict[str, Any]:
        return next(r for r in self.data["recipes"] if r["intent"] == intent)

    def one_error(self, *needles: str) -> str:
        (self.root / cr.MANIFEST).write_text(json.dumps(self.data, indent=2), encoding="utf-8")
        errors = cr.check(self.root)
        self.assertEqual(len(errors), 1, errors)
        for needle in needles:
            self.assertIn(needle, errors[0])
        return errors[0]

    def test_the_copy_is_clean(self) -> None:
        self.assertEqual(cr.check(self.root), [])

    def test_a_skill_removed_from_every_list(self) -> None:
        from build_phase import PHASE_SKILLS
        from plan_phase import CONDITIONAL_SKILLS
        from plan_phase import PHASE_SKILLS as PLAN_SKILLS

        protected = {cr._skill_of(p) for paths in [*PHASE_SKILLS.values(), *PLAN_SKILLS.values()] for p in paths}
        protected |= {cr._skill_of(path) for _, path in CONDITIONAL_SKILLS} | set(self.data.get("anchors", {}))
        listed = [skill for stage in self.data["stages"].values() for skill in cr._listed(stage)]
        listed += [skill for recipe in self.data["recipes"] for entry in recipe["stages"]
                   for skill in [*entry.get("primary", []), *(a["skill"] for a in entry.get("add", []))]]
        owners = [(name, item["skill"]) for name, stage in sorted(self.data["stages"].items())
                  for item in stage.get("specialists", [])
                  if listed.count(item["skill"]) == 1 and item["skill"] not in protected]
        self.assertTrue(owners, "no specialist is listed exactly once")
        stage, skill = owners[0]
        specialists = self.data["stages"][stage]["specialists"]
        specialists[:] = [item for item in specialists if item["skill"] != skill]
        self.one_error("rule 1:", f"'{skill}' is not listed")

    def test_build_feature_reordered(self) -> None:
        entries = self.recipe("build-feature")["stages"]
        names = [entry["stage"] for entry in entries]
        test, review = names.index("test"), names.index("review")
        entries[test], entries[review] = entries[review], entries[test]
        self.one_error("rule 3:")

    def test_deploy_approval_false(self) -> None:
        self.data["stages"]["deploy"]["approval"] = False
        self.one_error("rule 4:", "approval true")

    def test_a_deploy_not_gated_by_a_target_or_a_ship_request(self) -> None:
        intent, entry = next((r["intent"], e) for r in self.data["recipes"] for e in r["stages"]
                             if e["stage"] == "deploy" and "when" in e and not e.get("tail"))
        entry["when"] = "always"
        self.one_error("rule 4:", f"recipe {intent} deploy", "not gated")

    def test_a_duplicate_trigger(self) -> None:
        examples = " ".join(str(r.get("example", "")).lower() for r in self.data["recipes"])
        first, second = self.data["recipes"][0], self.data["recipes"][1]
        trigger = next(t for t in first["triggers"] if t not in examples)
        second["triggers"].append(trigger)
        self.one_error("rule 8:", f"'{trigger}'", first["intent"], second["intent"])

    def test_an_unknown_predicate(self) -> None:
        self.data["stages"]["ops"]["specialists"][0]["when"] = "moon-phase"
        self.one_error("rule 7:", "moon-phase")

    def test_an_unknown_exit(self) -> None:
        self.data["stages"]["ops"]["exit"] = "vibes"
        self.one_error("rule 7:", "'vibes'")

    def test_signal_on_a_core_skill(self) -> None:
        tdd = next(item for item in self.data["stages"]["implement"]["specialists"] if item["skill"] == "tdd")
        tdd["when"] = "signal"
        self.one_error("rule 9:", "tdd")

    def test_a_phase_skill_missing_from_its_stage(self) -> None:
        from build_phase import PHASE_FILES, PHASE_SKILLS

        phases = {path: phase for phase, path in PHASE_FILES.items()}
        found = None
        for name, stage in sorted(self.data["stages"].items()):
            phase = phases.get(str(stage.get("plan_file") or ""))
            others = {skill for other, body in self.data["stages"].items() if other != name for skill in cr._listed(body)}
            for path in PHASE_SKILLS.get(phase, []) if phase else []:
                skill = cr._skill_of(path)
                if skill not in stage.get("primary", []) and skill in others and found is None:
                    found = (name, skill)
        self.assertIsNotNone(found)
        name, skill = found
        specialists = self.data["stages"][name]["specialists"]
        specialists[:] = [item for item in specialists if item["skill"] != skill]
        self.one_error("rule 11:", f"stage {name} does not list {skill}")

    def test_an_empty_reply(self) -> None:
        self.data["recipes"][0]["reply"] = " "
        self.one_error(f"recipe {self.data['recipes'][0]['intent']} has an empty reply")


class Predicates(_StateCase):
    def test_when_expressions(self) -> None:
        ctx = cr._Ctx(self.workspace({"src/app.py": SMALL}), {"modifiers": {"ship_requested": True}})
        cases = {"ship-requested": True, "!ship-requested": False, "prelaunch|ship-requested": True,
                 "prelaunch+ship-requested": False, "ship-requested+!prelaunch": True, "always": True, "": True,
                 "!always|prelaunch": False}
        for expr, expected in cases.items():
            with self.subTest(expr=expr):
                self.assertIs(cr.holds(expr, ctx), expected)
        self.assertTrue(cr.holds(None, ctx))

    def test_an_unknown_predicate_raises(self) -> None:
        ctx = cr._Ctx(self.workspace(), {})
        with self.assertRaises(ValueError):
            cr.predicate("moon-phase", ctx)
        with self.assertRaises(ValueError):
            cr.holds("moon-phase|always", ctx)

    def test_every_predicate_answers_on_a_bare_workspace(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        ctx = cr._Ctx(ws, self.chain(ws, "build the csv export feature"))
        entry = {"skill": "api-design", "words": ["csv"]}
        for name in sorted(cr.PREDICATES):
            with self.subTest(predicate=name):
                self.assertIsInstance(cr.predicate(name, ctx, entry), bool)
        self.assertTrue(cr.predicate("words", ctx, entry))
        self.assertTrue(cr.predicate("words:retry,export", ctx))
        self.assertFalse(cr.predicate("words:retry,backoff", ctx))
        signal = cr._signals(str(ROOT))["api-design"][0]
        self.assertTrue(cr.predicate("signal", cr._Ctx(ws, {"text": f"please {signal} now"}), entry))


class StageSkills(_StateCase):
    def ctx(self, chain: dict[str, Any] | None = None) -> cr._Ctx:
        return cr._Ctx(self.workspace({"src/app.py": SMALL}), chain or {})

    def test_the_cap_and_the_overflow(self) -> None:
        stage = {"stage": "x", "primary": ["a", "b"], "specialists": [
            {"skill": "c", "when": "always"}, {"skill": "d", "when": "always"}, {"skill": "e", "when": "plan-mode"}]}
        self.assertEqual(cr.stage_skills(stage, self.ctx()), (["a", "b", "c"], ["d"], False))
        self.assertEqual(DATA["max_stage_skills"], 3)

    def test_primary_then_forced_then_listed_order(self) -> None:
        specialists = [{"skill": "s2", "when": "always"}, {"skill": "s1", "when": "always"}]
        stage = {"stage": "x", "primary": ["p"], "forced": ["f"], "specialists": specialists}
        self.assertEqual(cr.stage_skills(stage, self.ctx()), (["p", "f", "s2"], ["s1"], False))
        stage = {"stage": "x", "primary": ["p"], "forced": ["p", "s1"], "specialists": specialists}
        self.assertEqual(cr.stage_skills(stage, self.ctx())[:2], (["p", "s1", "s2"], []))

    def test_a_specialist_loads_once_per_chain(self) -> None:
        ctx = self.ctx()
        ctx.used.add("s1")
        stage = {"stage": "x", "primary": ["p"], "specialists": [{"skill": "s1", "when": "always"},
                                                                 {"skill": "s2", "when": "always"}]}
        self.assertEqual(cr.stage_skills(stage, ctx)[0], ["p", "s2"])
        ws = self.workspace({"src/app.py": SMALL})
        state = cr.status(ws, self.chain(ws, "build the csv export feature and ship it"))
        self.assertIn("security-compliance", _item(state, "security")["skills"])
        self.assertNotIn("security-compliance", _item(state, "deploy-prep")["skills"] + _item(state, "deploy")["skills"])

    def test_a_consent_skill_sets_approval(self) -> None:
        from agent_skill_router import CONSENT_REQUIRED

        for skill in sorted(CONSENT_REQUIRED):
            stage = {"stage": "plan", "primary": ["plan-loop"], "approval": "consent",
                     "specialists": [{"skill": skill, "when": "always"}]}
            with self.subTest(skill=skill):
                self.assertEqual(cr.stage_skills(stage, self.ctx()), (["plan-loop", skill], [], True))
        quiet = {"stage": "plan", "primary": ["plan-loop"], "approval": "consent", "specialists": []}
        self.assertFalse(cr.stage_skills(quiet, self.ctx())[2])
        ws = self.workspace({"src/app.py": SMALL})
        state = cr.status(ws, self.chain(ws, "council: postgres or dynamo, with a second opinion from an external model"))
        plan = _item(state, "plan")
        self.assertEqual((plan["skills"], plan["approval"]), (["plan-loop", "council", "council-multi-model"], True))

    def test_the_default_loads_only_when_nothing_else_does(self) -> None:
        admin = cr._freeze(DATA, {"stage": "admin", "when": "always"})
        self.assertEqual(cr.stage_skills(admin, self.ctx({"text": "hello there"}))[0], ["status"])
        self.assertEqual(cr.stage_skills(admin, self.ctx({"text": "run a health check"}))[0], ["doctor"])
        meta = cr._freeze(DATA, {"stage": "meta", "when": "always"})
        self.assertEqual(cr.stage_skills(meta, self.ctx({"text": "hello there"}))[0], ["skill-list"])

    def test_implement_picks_per_mode(self) -> None:
        planned = self.workspace({"src/app.py": SMALL, "plan/main_plan.md": READY_PLAN, "TASKS.yml": _tasks_yml()})
        empty = self.workspace()
        cases = [
            (planned, "build the login feature", "plan", ["implementation-planner", "tdd", "feature-workflow"]),
            (planned, "build the payments reconciliation feature", "plan", ["implementation-planner", "tdd", "feature-new"]),
            (empty, "build a todo app", "plan-free", ["implementation-planner", "tdd", "tool-orchestrator"]),
        ]
        for ws, text, mode, picks in cases:
            with self.subTest(text=text):
                chain = self.chain(ws, text)
                implement = next(s for s in chain["stages"] if s["stage"] == "implement")
                self.assertEqual(chain["mode"], mode)
                self.assertEqual(cr.stage_skills(implement, cr._Ctx(ws, chain))[0], picks)
        uncovered = self.chain(planned, "build the payments reconciliation feature")
        self.assertEqual(uncovered["focus_tasks"], [])
        self.assertIn("Also available: feature-workflow (implement).", "\n".join(cr.manifest_block(planned, uncovered)))

    def test_every_listed_specialist_can_be_picked(self) -> None:
        """Rule 12 run for real: with only its own gate true, each specialist fits under the cap."""
        ctx = cr._Ctx(self.workspace(), {})
        for name in sorted(DATA["stages"]):
            stage = cr._freeze(DATA, {"stage": name, "when": "always"})
            for target in stage.get("specialists", []):
                def only(expr: Any, _ctx: Any, entry: Any = None, target: Any = target) -> bool:
                    return entry is target or str(expr or "always") == "always"

                with self.subTest(stage=name, skill=target["skill"]), mock.patch.object(cr, "holds", only):
                    self.assertIn(target["skill"], cr.stage_skills(stage, ctx)[0])


class DerivedStatus(_StateCase):
    """SPEC tests, 'Derived status': each state is derived from evidence now; nothing is stored."""

    def test_plan_free_implement_needs_the_change_and_the_spec(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature")
        self.assertEqual((chain["intent"], chain["mode"]), ("build-feature", "plan-free"))
        implement = _item(cr.status(ws, chain), "implement")
        self.assertEqual((implement["state"], implement["file"]), ("current", cr.CHAIN_SPEC))
        self.assertIn(cr.CHAIN_SPEC, implement["reason"])
        _write(ws, cr.CHAIN_SPEC, "# Chain spec\n\nNo list yet.\n")
        self.assertIn("acceptance list", _item(cr.status(ws, chain), "implement")["reason"])
        _write(ws, cr.CHAIN_SPEC, SPEC)
        self.assertIn("source has not changed", _item(cr.status(ws, chain), "implement")["reason"])
        _write(ws, "src/app.py", BIG)
        state = cr.status(ws, chain)
        self.assertEqual(_item(state, "implement")["evidence"], "source " + cr._fingerprint(ws)[:12])
        self.assertEqual((_item(state, "implement")["state"], state["current"]), ("done", "test"))

    def test_a_spec_older_than_the_chain_does_not_count(self) -> None:
        ws = self.workspace({"src/app.py": SMALL, cr.CHAIN_SPEC: SPEC})
        chain = self.chain(ws, "build the csv export feature")
        _write(ws, "src/app.py", BIG)
        self.assertEqual(cr.status(ws, chain)["current"], "implement")

    def test_plan_mode_implement_follows_the_focus_tasks(self) -> None:
        ws = self.workspace({"src/app.py": SMALL, "plan/main_plan.md": READY_PLAN, "TASKS.yml": _tasks_yml()})
        chain = self.chain(ws, "build the login feature")
        self.assertEqual((chain["mode"], chain["focus_tasks"]), ("plan", ["T-001"]))
        expected = {"todo": "current", "in_progress": "current", "review": "done", "verifying": "done", "done": "done"}
        for task_status, state in expected.items():
            with self.subTest(task_status=task_status):
                _write(ws, "TASKS.yml", _tasks_yml(task_status))
                current = cr.status(ws, chain)
                implement = _item(current, "implement")
                self.assertEqual((implement["state"], implement["file"]),
                                 (state, "skills/develop-product/phases/implement.md"))
                self.assertEqual(current["focus"][0]["id"], "T-001")
        # Rule 13: a task compiled after the chain started joins the focus.
        _write(ws, "TASKS.yml", _tasks_yml("done") + "  - id: T-003\n    title: Lock out after five tries\n    status: todo\n")
        current = cr.status(ws, chain)
        self.assertEqual([task["id"] for task in current["focus"]], ["T-001", "T-003"])
        self.assertEqual(_item(current, "implement")["state"], "current")
        self.assertIn("T-003", _item(current, "implement")["reason"])
        self.assertEqual(chain["start_tasks"], {"T-001": "todo", "T-002": "todo"})

    def test_test_closes_only_on_a_green_run_for_this_source(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test"])
        old = cr._fingerprint(ws)
        _write(ws, "src/app.py", BIG)
        new = cr._fingerprint(ws)
        self.assertNotEqual(old, new)
        self.assertIn("no test run recorded", _item(cr.status(ws, chain), "test")["reason"])
        _row(ws, "test", fingerprint=old, ago=60)
        self.assertIn("source changed", _item(cr.status(ws, chain), "test")["reason"])
        _row(ws, "test", fingerprint=new, passed=False)
        self.assertEqual(_item(cr.status(ws, chain), "test")["state"], "current")
        green = _row(ws, "test", fingerprint=new)
        test = _item(cr.status(ws, chain), "test")
        self.assertEqual((test["state"], test["evidence"]), ("done", green["id"]))

    def test_a_waiver_row_closes_test_for_this_chain_and_source_only(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test"])
        fingerprint = cr._fingerprint(ws)
        _row(ws, "waiver", fingerprint=fingerprint, chain=OTHER_CHAIN, stage="test")
        _row(ws, "waiver", fingerprint="0" * 20, chain=chain["id"], stage="test")
        self.assertEqual(_item(cr.status(ws, chain), "test")["state"], "current")
        waiver = _row(ws, "waiver", fingerprint=fingerprint, chain=chain["id"], stage="test")
        test = _item(cr.status(ws, chain), "test")
        self.assertEqual((test["state"], test["evidence"]), ("done", f"{waiver['id']} (waiver)"))

    def test_review_needs_a_verdict_newer_than_the_green_run(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _row(ws, "test", fingerprint=cr._fingerprint(ws), ago=600)
        _bundle(ws, chain)
        _age(_write(ws, cr.CODE_REVIEW, "# Review\n\nLooks right.\n\nApprove\n"), 1200)
        self.assertIn("newer than", _item(cr.status(ws, chain), "review")["reason"])
        for last, state in (("Approve", "done"), ("Warning", "done"), ("**Block**", "blocked")):
            with self.subTest(verdict=last):
                _write(ws, cr.CODE_REVIEW, f"# Review\n\nFindings.\n\n{last}\n")
                current = cr.status(ws, chain)
                self.assertEqual((_item(current, "review")["state"], current["blocked"]), (state, state == "blocked"))
        _write(ws, cr.CODE_REVIEW, "# Review\n\nVerdict: Block, said the last reviewer.\n\nStill reading.\n")
        self.assertEqual(_item(cr.status(ws, chain), "review")["state"], "current")

    def test_a_source_edit_reopens_test_review_security_and_deploy_prep(self) -> None:
        ws = self.workspace(RELEASABLE)
        chain = self.chain(ws, "build the csv export feature and ship it")
        _write(ws, cr.CHAIN_SPEC, SPEC)
        _write(ws, "src/app.py", BIG)
        first = cr._fingerprint(ws)
        _row(ws, "test", fingerprint=first, ago=1800)
        _bundle(ws, chain, ago=1300)
        _age(_write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n"), 1200)
        _age(_write(ws, cr.SECURITY_REVIEW, "# Security\n\nApprove\n"), 1100)
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.assertEqual(_states(cr.status(ws, chain)), {
            "implement": "done", "test": "done", "review": "done", "security": "done", "deploy-prep": "done",
            "deploy": "current"})
        _write(ws, "src/app.py", BIG + "\n\ndef extra() -> int:\n    return 99\n")
        second = cr._fingerprint(ws)
        self.assertNotEqual(first, second)
        state = cr.status(ws, chain)
        self.assertEqual(state["current"], "test")
        self.assertEqual([_item(state, s)["state"] for s in ("review", "security", "deploy-prep")], ["pending"] * 3)
        _row(ws, "test", fingerprint=second)
        self.assertEqual(cr.status(ws, chain)["current"], "review")
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        self.assertEqual(cr.status(ws, chain)["current"], "security")
        _write(ws, cr.SECURITY_REVIEW, "# Security\n\nApprove\n")
        state = cr.status(ws, chain)
        self.assertEqual(state["current"], "deploy-prep")
        self.assertIn("release-check passes", _item(state, "deploy-prep")["reason"])

    def test_a_third_reopen_stops_the_chain(self) -> None:
        # CR-06: the rounds counted are failed ones - a Block row per source.
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        block = {"passed": False, "exit_code": 2, "verdict": "Block", "stage": "review", "exit": "review-verdict"}
        for old in ("a" * 20, "b" * 20):
            _row(ws, "stage", fingerprint=old, chain=chain["id"], **block)
        _row(ws, "stage", fingerprint="c" * 20, chain=OTHER_CHAIN, **block)
        state = cr.status(ws, chain)
        self.assertEqual((_item(state, "review")["state"], state["blocked"]), ("current", False))
        _row(ws, "stage", fingerprint="d" * 20, chain=chain["id"], **block)
        state = cr.status(ws, chain)
        review = _item(state, "review")
        self.assertEqual((review["state"], state["blocked"]), ("blocked", True))
        self.assertTrue(review["reason"].startswith("Stop Condition 5: review failed on 3 sources"), review["reason"])
        self.assertBlocked(cr.verify_stage(ws, "review", chain=chain), "Stop Condition 5")

    def test_passing_rounds_never_stop_the_chain(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        for old in ("a" * 20, "b" * 20, "d" * 20, "e" * 20):
            _row(ws, "stage", fingerprint=old, chain=chain["id"], stage="review", exit="review-verdict", verdict="Approve")
        state = cr.status(ws, chain)
        self.assertEqual((_item(state, "review")["state"], state["blocked"]), ("current", False))

    def test_the_stop_names_the_stage_that_failed_and_holds(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test", "review"])
        for old in ("a" * 20, "b" * 20, "d" * 20):
            _row(ws, "stage", fingerprint=old, chain=chain["id"], stage="review", exit="review-verdict",
                 passed=False, exit_code=2, verdict="Block")
        state = cr.status(ws, chain)
        self.assertEqual(state["current"], "test")
        self.assertEqual(_item(state, "test")["state"], "blocked")
        self.assertIn("review failed on 3 sources", _item(state, "test")["reason"])
        # Green for this source: test closes, and the chain stays stopped at review.
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        state = cr.status(ws, chain)
        self.assertEqual((state["current"], _item(state, "review")["state"]), ("review", "blocked"))
        self.assertBlocked(cr.verify_stage(ws, "review", chain=chain), "Stop Condition 5")
        # A new chain does not inherit the stop.
        fresh = self.custom(ws, ["test", "review"])
        self.assertFalse(cr.status(ws, fresh)["blocked"])

    def test_red_runs_count_as_failed_test_rounds(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test"])
        for old in ("a" * 20, "b" * 20, "b" * 20):  # the same source twice is one round
            _row(ws, "test", fingerprint=old, passed=False)
        self.assertFalse(cr.status(ws, chain)["blocked"])
        _row(ws, "test", fingerprint="d" * 20, passed=False)
        state = cr.status(ws, chain)
        self.assertTrue(state["blocked"])
        self.assertIn("test failed on 3 sources", _item(state, "test")["reason"])

    def test_a_small_diff_drops_security_and_deploy_prep(self) -> None:
        retry = "def retry(call):\n    for _ in range(3):\n        return call()\n"
        ws = self.workspace({"src/retry.py": retry})
        chain = self.chain(ws, "add a comment explaining the retry logic")
        self.assertEqual(chain["intent"], "build-feature")
        _write(ws, cr.CHAIN_SPEC, SPEC)
        _write(ws, "src/retry.py", "# Three tries, then give up.\n" + retry)
        self.assertEqual(_states(cr.status(ws, chain)), {
            "implement": "done", "test": "current", "review": "pending", "security": "not-offered",
            "deploy-prep": "not-offered", "deploy": "not-offered"})
        _write(ws, "src/retry.py", retry + BIG)
        states = _states(cr.status(ws, chain))
        self.assertEqual((states["security"], states["deploy-prep"]), ("pending", "pending"))
        touchy = self.workspace({"src/session.py": "TTL = 30\n"})
        chain = self.chain(touchy, "add a comment explaining the retry logic")
        _write(touchy, cr.CHAIN_SPEC, SPEC)
        _write(touchy, "src/session.py", "# Seconds.\nTTL = 30\n")
        self.assertEqual(_states(cr.status(touchy, chain))["security"], "pending")

    def test_plan_mode_inserts_evaluate_when_evals_are_stale(self) -> None:
        reason = "golden cases changed since the last eval run"
        ws = self.workspace({"src/app.py": SMALL, "plan/main_plan.md": READY_PLAN, "TASKS.yml": _tasks_yml()})
        chain = self.chain(ws, "build the login feature")
        with mock.patch.object(cr, "_evals_needed", return_value=reason):
            state = cr.status(ws, chain)
        first = state["stages"][0]
        self.assertEqual((state["current"], first["stage"], first["state"], first["reason"]),
                         ("evaluate", "evaluate", "current", reason))
        self.assertEqual((first["inserted"], first["skills"][0]), (f"evals: {reason}", "eval-loop"))
        self.assertEqual(_item(state, "implement")["state"], "pending")
        with mock.patch.object(cr, "_evals_needed", return_value=reason), \
                mock.patch.object(cr, "_eval_cases", return_value=True):
            self.assertNotYet(cr.verify_stage(ws, "evaluate", chain=chain), reason)
            self.assertNotYet(cr.verify_stage(ws, "implement", chain=chain), "evaluate comes first")
        with mock.patch.object(cr, "_evals_needed", return_value=""):
            state = cr.status(ws, chain)
            with mock.patch.object(cr, "_eval_cases", return_value=True):
                ran = cr.verify_stage(ws, "evaluate", chain=chain)
        self.assertEqual((state["current"], state["stages"][0]["stage"]), ("implement", "implement"))
        self.assertEqual((ran["ok"], _ledger(ws)[ran["evidence_id"]]["stage"]), (True, "evaluate"))
        plain = self.workspace({"src/app.py": SMALL})
        plan_free = self.chain(plain, "build the csv export feature")
        with mock.patch.object(cr, "_evals_needed", return_value=reason):
            self.assertEqual(cr.status(plain, plan_free)["current"], "implement")
            self.assertBlocked(cr.verify_stage(plain, "evaluate", chain=plan_free), "not a stage of chain")

    def test_a_recipe_edit_is_noted_and_never_reroutes(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature")
        self.assertEqual(cr.status(ws, chain)["notes"], [])
        edited = copy.deepcopy(DATA)
        recipe = next(r for r in edited["recipes"] if r["intent"] == "build-feature")
        recipe["stages"] = [entry for entry in recipe["stages"] if entry["stage"] != "security"]
        state = cr.status(ws, chain, data=edited)
        self.assertEqual(state["notes"], ["chains.json changed since this chain started; the frozen stages still apply"])
        self.assertEqual([item["stage"] for item in state["stages"]], BUILD_CHAIN)
        self.assertIn("- " + cr.RECIPE_NOTE, cr.manifest_block(ws, chain, data=edited))
        self.assertNotIn("- " + cr.RECIPE_NOTE, cr.manifest_block(ws, chain))
        resumed = cr.session_chain(ws, text="", previous=chain, data=edited)["chain"]
        self.assertEqual(resumed, chain)

    def test_deploy_is_bound_to_the_source_it_asked_about(self) -> None:
        import cloud_inventory

        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.custom(ws, ["deploy-prep", "deploy"], modifiers={"ship_requested": True})
        first = cr._fingerprint(ws)
        self.assertIn(f"| pending - asks approval - source {first[:12]} |",
                      _table_row(cr.manifest_block(ws, chain), "deploy"))
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.approve_deploy(ws, chain)
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        self.assertTrue(cr.verify_stage(ws, "deploy", env="staging", chain=chain)["ok"])
        self.assertIn(f"| done - source {first[:12]} (", _table_row(cr.manifest_block(ws, chain), "deploy"))
        _write(ws, "src/app.py", BIG)
        second = cr._fingerprint(ws)
        self.assertNotEqual(_item(cr.status(ws, chain), "deploy")["state"], "done")
        deploy = next(s for s in chain["stages"] if s["stage"] == "deploy")
        asked = cr._exit(deploy, cr._Ctx(ws, chain))
        self.assertFalse(asked["done"])
        self.assertIn(f"asks approval for source {second[:12]}", asked["reason"])
        self.assertIn(f"asks approval - source {second[:12]}", _table_row(cr.manifest_block(ws, chain), "deploy"))

    def test_deploy_appears_once_a_target_exists(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature")
        self.assertEqual(_states(cr.status(ws, chain))["deploy"], "not-offered")
        _write(ws, "DEPLOYMENT_PLAN.md", DEPLOYMENT_PLAN)
        self.assertEqual(_states(cr.status(ws, chain))["deploy"], "pending")


class VerifyStage(_StateCase):
    """SPEC tests, 'verify_stage, per exit kind': evidence closes a stage, a claim never does."""

    def test_build_ready(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["plan"])
        self.assertNotYet(cr.verify_stage(ws, "plan", chain=chain), "not initialized")
        _write(ws, "plan/main_plan.md", READY_PLAN)
        self.assertNotYet(cr.verify_stage(ws, "plan", chain=chain), "TASKS.yml")
        _write(ws, "TASKS.yml", _tasks_yml())
        self.assertClosed(ws, chain, "plan", cr.verify_stage(ws, "plan", chain=chain))

    def test_decision_recorded(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["plan"], decision_only=True)
        self.assertNotYet(cr.verify_stage(ws, "plan", chain=chain), "DECISIONS.md")
        _write(ws, "DECISIONS.md", "# Decisions\n\n- D-001: Postgres.\n")
        result = cr.verify_stage(ws, "plan", chain=chain)
        self.assertClosed(ws, chain, "plan", result)
        self.assertEqual(result["reason"], "DECISIONS.md")

    def test_decision_recorded_where_the_workspace_keeps_one_record(self) -> None:
        """A decision is a line there, so the chain counts them: one made before it started does not close it."""
        import records
        import task_file

        today = datetime.now().date().isoformat()
        record = task_file.header().removesuffix("tasks:\n") + f"decisions:\n  - D-001 | {today} | active | Per seat\ntasks:\n"
        ws = self.workspace({"src/app.py": SMALL, "TASKS.yml": record})
        chain = self.custom(ws, ["plan"], decision_only=True)
        self.assertEqual(chain["start_decisions"], 1)
        self.assertNotYet(cr.verify_stage(ws, "plan", chain=chain), "loop record decision")
        records.add_decision(ws, decision_id="", title="Store", decision="Postgres holds the invoices.", task="-")
        result = cr.verify_stage(ws, "plan", chain=chain)
        self.assertClosed(ws, chain, "plan", result)
        self.assertEqual(result["reason"], "a decision recorded in TASKS.yml")

    def test_a_chain_from_before_the_count_is_not_closed_by_a_decision_that_may_be_older_than_it(self) -> None:
        """A chain whose workspace was converted under it has no count. A line says a day and no hour, so one dated
        on the chain's first day may have been there before the chain: only a later day closes the stage."""
        import task_file
        from datetime import date, timedelta

        head = task_file.header().removesuffix("tasks:\n")
        ws = self.workspace({"src/app.py": SMALL, "TASKS.yml": head + "decisions:\n  - D-001 | 2026-01-05 | active | Per seat\ntasks:\n"})
        chain = self.custom(ws, ["plan"], decision_only=True)
        del chain["start_decisions"]
        day = chain["started_at"][:10]
        self.assertNotYet(cr.verify_stage(ws, "plan", chain=chain), "loop record decision")
        same_day = head + f"decisions:\n  - D-001 | 2026-01-05 | active | Per seat\n  - D-002 | {day} | active | Postgres\n"
        _write(ws, "TASKS.yml", same_day + "tasks:\n")
        self.assertNotYet(cr.verify_stage(ws, "plan", chain=chain), "loop verify stage plan --evidence")
        later = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        _write(ws, "TASKS.yml", same_day + f"  - D-003 | {later} | active | One region\ntasks:\n")
        self.assertClosed(ws, chain, "plan", cr.verify_stage(ws, "plan", chain=chain))

    def test_reconciled(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["revise"])
        self.assertNotYet(cr.verify_stage(ws, "revise", chain=chain), cr.RECONCILE_REPORT)
        _write(ws, cr.RECONCILE_REPORT, "# Reconcile\n\nTwo files changed.\n")
        self.assertClosed(ws, chain, "revise", cr.verify_stage(ws, "revise", chain=chain))

    def test_red_then_changed(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["diagnose"])
        _row(ws, "test", fingerprint="0" * 20, passed=False, ago=AGE)
        self.assertNotYet(cr.verify_stage(ws, "diagnose", chain=chain), "reproduce it first")
        red = _row(ws, "test", fingerprint=cr._fingerprint(ws), passed=False)
        self.assertNotYet(cr.verify_stage(ws, "diagnose", chain=chain), "reproduce it first")
        _write(ws, "src/app.py", BIG)
        result = cr.verify_stage(ws, "diagnose", chain=chain)
        self.assertClosed(ws, chain, "diagnose", result)
        self.assertEqual(result["reason"], red["id"])

    def test_source_changed(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["simplify"])
        self.assertNotYet(cr.verify_stage(ws, "simplify", chain=chain), "source has not changed")
        _write(ws, "src/app.py", BIG)
        result = cr.verify_stage(ws, "simplify", chain=chain)
        self.assertClosed(ws, chain, "simplify", result)
        self.assertEqual(result["reason"], "source " + cr._fingerprint(ws)[:12])

    def test_tests_changed(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["cover"])
        _write(ws, "src/app.py", BIG)
        self.assertNotYet(cr.verify_stage(ws, "cover", chain=chain), "no test file changed")
        _write(ws, "tests/test_app.py", "def test_app() -> None:\n    assert True\n")
        result = cr.verify_stage(ws, "cover", chain=chain)
        self.assertClosed(ws, chain, "cover", result)
        self.assertEqual(result["reason"], "tests changed: tests/test_app.py")

    def test_evidence(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["measure"])
        self.assertNotYet(cr.verify_stage(ws, "measure", chain=chain), "--evidence")
        self.assertNotYet(cr.verify_stage(ws, "measure", evidence="plan/bench.txt", chain=chain), "not found")
        _age(_write(ws, "plan/bench.txt", "p95 410ms\n"), AGE)
        self.assertNotYet(cr.verify_stage(ws, "measure", evidence="plan/bench.txt", chain=chain), "older than the chain")
        _write(ws, "plan/bench.txt", "p95 120ms\n")
        result = cr.verify_stage(ws, "measure", evidence="plan/bench.txt", chain=chain)
        row = self.assertClosed(ws, chain, "measure", result)
        self.assertEqual(row["evidence"], "plan/bench.txt")
        self.assertEqual(_item(cr.status(ws, chain), "measure")["evidence"], result["evidence_id"])

    def test_evals_current(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["evaluate"])
        with mock.patch.object(cr, "_eval_cases", return_value=False):
            self.assertNotYet(cr.verify_stage(ws, "evaluate", chain=chain), "no eval cases")
        with mock.patch.object(cr, "_eval_cases", return_value=True):
            with mock.patch.object(cr, "_evals_needed", return_value="2 golden cases changed"):
                self.assertNotYet(cr.verify_stage(ws, "evaluate", chain=chain), "2 golden cases changed")
            with mock.patch.object(cr, "_evals_needed", return_value=""):
                self.assertClosed(ws, chain, "evaluate", cr.verify_stage(ws, "evaluate", chain=chain))

    def test_verified(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test"])
        self.assertNotYet(cr.verify_stage(ws, "test", chain=chain), "no test run recorded")
        green = _row(ws, "test", fingerprint=cr._fingerprint(ws))
        result = cr.verify_stage(ws, "test", chain=chain)
        self.assertClosed(ws, chain, "test", result)
        self.assertEqual(result["reason"], green["id"])
        self.assertEqual(cr.verify_stage(ws, "test", chain=chain)["evidence_id"], result["evidence_id"])

    def test_a_waiver_is_for_the_test_stage_only(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test", "review"])
        for stage in ("review", "implement", "deploy"):
            with self.subTest(stage=stage):
                self.assertBlocked(cr.verify_stage(ws, stage, waiver="no time", env="dev", chain=chain), "--waiver")
        result = cr.verify_stage(ws, "test", waiver="the device lab is offline", chain=chain)
        self.assertEqual((result["ok"], result["blocked"]), (True, False))
        row = _ledger(ws)[result["evidence_id"]]
        self.assertEqual((row["kind"], row["chain"], row["stage"], row["output_tail"]),
                         ("waiver", chain["id"], "test", "the device lab is offline"))
        self.assertEqual(_item(cr.status(ws, chain), "test")["evidence"], f"{result['evidence_id']} (waiver)")

    def test_a_waiver_over_a_red_run_needs_the_users_override(self) -> None:
        # CR-09: tests that ran and failed are not tests that could not run.
        ws = self.workspace({"src/app.py": SMALL, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.custom(ws, ["test", "deploy-prep", "deploy"])
        red = _row(ws, "test", fingerprint=cr._fingerprint(ws), passed=False)
        refused = cr.verify_stage(ws, "test", waiver="flaky in CI", chain=chain)
        self.assertBlocked(refused, red["id"])
        self.assertIn("--override-red", refused["reason"])
        self.assertBlocked(cr.verify_stage(ws, "test", override_red="the user accepts it", chain=chain),
                           "--override-red goes with --waiver")
        self.assertEqual(_item(cr.status(ws, chain), "test")["state"], "current")
        result = cr.verify_stage(ws, "test", waiver="flaky in CI", override_red="known flake, ticket 12",
                                 chain=chain)
        self.assertEqual((result["ok"], result["blocked"]), (True, False))
        row = _ledger(ws)[result["evidence_id"]]
        self.assertEqual((row["override_red"], row["red_run"]), ("known flake, ticket 12", red["id"]))
        self.assertEqual(_item(cr.status(ws, chain), "test")["evidence"],
                         f"{result['evidence_id']} (waiver over red run {red['id']})")
        block = cr.manifest_block(ws, chain)
        line = next(x for x in block if x.startswith("- Red run accepted"))
        self.assertIn('"known flake, ticket 12"', line)
        self.assertIn("the deploy ask quotes it", line)

    def test_a_red_run_after_a_plain_waiver_reopens_test(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test"])
        result = cr.verify_stage(ws, "test", waiver="the device lab is offline", chain=chain)
        self.assertTrue(result["ok"])
        _row(ws, "test", fingerprint=cr._fingerprint(ws), passed=False)
        self.assertEqual(_item(cr.status(ws, chain), "test")["state"], "current")
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        self.assertEqual(_item(cr.status(ws, chain), "test")["state"], "done")

    def test_review_verdict(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), cr.CODE_REVIEW)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nThe retry loop never ends.\n\nBlock\n")
        blocked = cr.verify_stage(ws, "review", chain=chain)
        self.assertBlocked(blocked, "Block")
        row = _ledger(ws)[blocked["evidence_id"]]
        self.assertEqual((row["kind"], row["exit_code"], row["verdict"], row["stage"]), ("stage", 2, "Block", "review"))
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nFixed.\n\nApprove\n")
        row = self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))
        self.assertEqual(row["verdict"], "Approve")

    def test_review_with_a_provider_ignores_code_review_md(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        for env in ({"LOOP_REVIEW_PROVIDER": "openai"}, {"LOOP_REVIEW_COMMAND": "codex exec --sandbox read-only"}):
            with self.subTest(env=sorted(env)), mock.patch.dict(os.environ, env):
                self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "loop review")
        with mock.patch.dict(os.environ, {"LOOP_REVIEW_PROVIDER": "openai"}):
            fingerprint = cr._fingerprint(ws)
            _row(ws, "review", fingerprint="0" * 20, role="review", provider="openai")
            _row(ws, "review", fingerprint=fingerprint, role="council", provider="openai")
            self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "loop review")
            _bundle(ws, chain)
            review = _row(ws, "review", fingerprint=fingerprint, role="review", provider="openai")
            _write(ws, cr.EXTERNAL_REVIEW, "# Review - openai (cross-provider)\n\nApprove\n")
            result = cr.verify_stage(ws, "review", chain=chain)
            self.assertClosed(ws, chain, "review", result)
            self.assertEqual(result["reason"], f"{review['id']} (Approve)")
            _write(ws, cr.EXTERNAL_REVIEW, "# Review - openai (cross-provider)\n\nBlock\n")
            self.assertBlocked(cr.verify_stage(ws, "review", chain=chain), cr.EXTERNAL_REVIEW)

    def test_security_takes_the_worst_verdict(self) -> None:
        medium = {**HIGH_FINDING, "rule_id": "SEC-002", "severity": "medium"}
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["security"])
        self.assertNotYet(cr.verify_stage(ws, "security", chain=chain), cr.SECURITY_REVIEW)
        _write(ws, cr.SECURITY_REVIEW, "# Security\n\nNothing found.\n\nApprove\n")
        with mock.patch("constraints.check", return_value=[{"severity": "high", "message": "a secret in source"}]):
            self.assertBlocked(cr.verify_stage(ws, "security", chain=chain), "loop check: 1 high finding(s)")
        _write(ws, cr.SECURITY_FINDINGS, json.dumps({"findings": [medium]}))
        result = cr.verify_stage(ws, "security", chain=chain)
        row = self.assertClosed(ws, chain, "security", result)
        self.assertTrue(result["reason"].startswith("Warning - "), result["reason"])
        self.assertEqual(row["verdict"], "Warning")
        _write(ws, cr.SECURITY_FINDINGS, json.dumps({"findings": [medium, HIGH_FINDING]}))
        self.assertBlocked(cr.verify_stage(ws, "security", chain=chain), f"{cr.SECURITY_FINDINGS}: fail")
        _write(ws, cr.SECURITY_FINDINGS, json.dumps({"findings": []}))
        _write(ws, cr.SECURITY_REVIEW, "# Security\n\nTenant ids leak.\n\nBlock\n")
        self.assertBlocked(cr.verify_stage(ws, "security", chain=chain), "Block")

    def test_release_ready_plan_free_drops_only_the_uninitialized_plan_blocker(self) -> None:
        ws = self.workspace({**RELEASABLE, "plan/main_plan.md": UNINITIALIZED_PLAN})
        plan_free = self.custom(ws, ["deploy-prep"])
        first = cr.verify_stage(ws, "deploy-prep", chain=plan_free)
        self.assertClosed(ws, plan_free, "deploy-prep", first)
        self.assertEqual(first["reason"], "release_check.assess: no blockers")
        plan_mode = self.custom(ws, ["deploy-prep"], mode="plan")
        self.assertNotYet(cr.verify_stage(ws, "deploy-prep", chain=plan_mode), cr.PLAN_FREE_BLOCKER)
        untested = self.workspace({"src/app.py": SMALL, "plan/main_plan.md": UNINITIALIZED_PLAN})
        chain = self.custom(untested, ["deploy-prep"])
        self.assertNotYet(cr.verify_stage(untested, "deploy-prep", chain=chain), "1 blocker(s)")
        _write(ws, "src/app.py", BIG)
        self.assertEqual(_item(cr.status(ws, plan_free), "deploy-prep")["state"], "current")
        again = cr.verify_stage(ws, "deploy-prep", chain=plan_free)
        self.assertClosed(ws, plan_free, "deploy-prep", again)
        self.assertNotEqual(again["evidence_id"], first["evidence_id"])

    def test_deploy_needs_an_env_and_new_inventory_rows(self) -> None:
        import cloud_inventory
        import event_store

        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.custom(ws, ["deploy-prep", "deploy"], text="ship the invoice exporter to staging",
                            modifiers={"ship_requested": True})
        self.assertIn("invoice", chain["text"])
        self.assertBlocked(cr.verify_stage(ws, "deploy", chain=chain), "--env")
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "deploy-prep comes first")
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        approved = self.approve_deploy(ws, chain)
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "no live plan/CLOUD_INVENTORY.md row")
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="old-api", purpose="api",
                            created="2020-01-01")
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "created since the chain started")
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        done = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        row = self.assertClosed(ws, chain, "deploy", done)
        self.assertEqual(row["env"], "staging")
        self.assertEqual(cr.verify_stage(ws, "deploy", env="staging", chain=chain)["evidence_id"], done["evidence_id"])
        import pending_writes

        used = next(a for a in pending_writes.list_actions(ws) if a["id"] == approved)
        self.assertEqual((used["status"], used["evidence"][-1]), ("done", done["evidence_id"]))
        events = event_store.read(ws, "deployment.completed")
        fingerprint = cr._fingerprint(ws)
        self.assertEqual([e["idempotency_key"] for e in events], [f"chain:{chain['id']}:staging:{fingerprint}"])
        self.assertEqual(events[0]["payload"], {"chain": chain["id"], "stage": "deploy", "env": "staging",
                                                "fingerprint": fingerprint, "evidence_id": done["evidence_id"]})
        written = "".join(p.read_text(encoding="utf-8") for p in sorted((ws / ".loop").glob("*.jsonl")))
        self.assertNotIn("invoice", written)

    def test_an_update_deploy_needs_evidence_newer_than_the_start(self) -> None:
        import cloud_inventory

        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        chain = self.custom(ws, ["deploy-prep", "deploy"], modifiers={"ship_requested": True})
        self.assertEqual(chain["start_envs"], ["staging"])
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.approve_deploy(ws, chain)
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "already live")
        _age(_write(ws, "plan/deploy-old.log", "rolled out\n"), AGE)
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", evidence="plan/deploy-old.log", chain=chain),
                          "older than the chain start")
        _write(ws, "plan/deploy.log", "rolled out v2\n")
        result = cr.verify_stage(ws, "deploy", env="staging", evidence="plan/deploy.log", chain=chain)
        self.assertClosed(ws, chain, "deploy", result)
        self.assertIn("update deploy to staging", result["reason"])

    def test_evidence_or_change(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["ops"])
        self.assertNotYet(cr.verify_stage(ws, "ops", chain=chain), "change the source")
        _write(ws, "plan/runbook.md", "# Runbook\n")
        result = cr.verify_stage(ws, "ops", evidence="plan/runbook.md", chain=chain)
        self.assertClosed(ws, chain, "ops", result)
        self.assertEqual(result["reason"], "evidence plan/runbook.md")
        changed = self.workspace({"src/app.py": SMALL})
        chain = self.custom(changed, ["docs-write"])
        _write(changed, "src/app.py", BIG)
        self.assertClosed(changed, chain, "docs-write", cr.verify_stage(changed, "docs-write", chain=chain))

    def test_noted(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["answer"])
        self.assertNotYet(cr.verify_stage(ws, "answer", evidence="plan/missing.md", chain=chain), "not found")
        result = cr.verify_stage(ws, "answer", chain=chain)
        self.assertClosed(ws, chain, "answer", result)
        self.assertEqual(result["reason"], "noted")

    def test_refusals(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        self.assertBlocked(cr.verify_stage(ws, "review"), "no active chain")
        chain = self.chain(ws, "build the csv export feature")
        self.assertBlocked(cr.verify_stage(ws, "measure", chain=chain), "not a stage of chain")
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "implement comes first")
        self.assertBlocked(cr.verify_stage(ws, "deploy", env="dev", chain=chain), "not offered")
        chain["skipped"] = {"security": "user: already audited"}
        self.assertBlocked(cr.verify_stage(ws, "security", chain=chain), "skipped by the user")


class SessionChain(_StateCase):
    def test_a_new_request_freezes_a_chain_and_writes_nothing(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        before = _snapshot(ws)
        secret = "AKIA" + "Q" * 16
        text = f"build the csv export feature with key {secret} " + "and more words " * 60
        result = cr.session_chain(ws, text=text, previous=None, command="/loop-engine")
        chain = result["chain"]
        self.assertRegex(chain["id"], r"^C-\d{8}T\d{6}-[0-9a-f]{6}$")
        self.assertEqual((chain["kind"], chain["intent"], chain["mode"]), ("recipe", "build-feature", "plan-free"))
        self.assertNotIn(secret, json.dumps(chain))
        self.assertIn("[redacted", chain["text"])
        self.assertLessEqual(len(chain["text"]), 500)
        self.assertEqual([stage["stage"] for stage in chain["stages"]], BUILD_CHAIN)
        self.assertTrue(all({"exit", "primary", "when"} <= set(stage) for stage in chain["stages"]))
        self.assertEqual(chain["start_fingerprint"], cr._fingerprint(ws))
        self.assertRegex(chain["recipe_hash"], r"^[0-9a-f]{12}$")
        self.assertEqual((chain["command"], chain["start_envs"], chain["focus_tasks"]), ("/loop-engine", [], []))
        self.assertTrue(chain["reply"])
        self.assertIsNotNone(datetime.fromisoformat(chain["started_at"]).tzinfo)
        self.assertIsNone(result["previous_chain"])
        self.assertEqual(_snapshot(ws), before)

    def test_empty_text_resumes_or_gives_no_chain(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        self.assertIsNone(cr.session_chain(ws, text="", previous=None)["chain"])
        first = cr.session_chain(ws, text="build the csv export feature")["chain"]
        self.assertEqual(cr.session_chain(ws, text="", previous=first)["chain"], first)

    def test_continuation_keeps_the_chain_and_ship_words_open_the_tail(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        first = cr.session_chain(ws, text="build the csv export feature")["chain"]
        kept = cr.session_chain(ws, text="continue", previous=first)
        self.assertEqual((kept["chain"]["id"], kept["chain"]["modifiers"]["ship_requested"]), (first["id"], False))
        shipped = cr.session_chain(ws, text="continue and ship it", previous=first)
        self.assertEqual((shipped["chain"]["id"], shipped["chain"]["modifiers"]["ship_requested"]), (first["id"], True))
        self.assertIsNone(shipped["previous_chain"])
        review = cr.session_chain(ws, text="review my changes")["chain"]
        stays = cr.session_chain(ws, text="continue and ship it", previous=review)["chain"]
        self.assertEqual((stays["id"], stays["modifiers"]["ship_requested"]), (review["id"], False))

    def test_ship_it_mid_chain_freezes_the_deploy_tail_into_the_same_chain(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        first = cr.session_chain(ws, text="add tests for the csv parser")["chain"]
        self.assertEqual([s["stage"] for s in first["stages"]], ["cover", "test", "review"])
        result = cr.session_chain(ws, text="ship it", previous=first)
        chain = result["chain"]
        self.assertEqual((result["kind"], chain["id"], result["previous_chain"]), ("continue", first["id"], None))
        self.assertEqual([s["stage"] for s in chain["stages"]], ["cover", "test", "review", "deploy-prep", "deploy"])
        self.assertTrue(all("exit" in s for s in chain["stages"]))
        self.assertEqual(chain["inserted"], {"deploy-prep": cr.SHIP_TAIL_ADDED, "deploy": cr.SHIP_TAIL_ADDED})
        self.assertTrue(chain["modifiers"]["ship_requested"])
        self.assertEqual(chain["recipe_hash"], cr.recipe_hash(chain, cr.load()))
        state = cr.status(ws, chain)
        self.assertEqual([i["stage"] for i in state["stages"]], ["cover", "test", "review", "deploy-prep", "deploy"])
        self.assertNotIn(cr.RECIPE_NOTE, state["notes"])
        again = cr.session_chain(ws, text="ship it", previous=chain)["chain"]
        self.assertEqual(again["stages"], chain["stages"])

    def test_a_new_intent_replaces_the_chain(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        first = cr.session_chain(ws, text="build the csv export feature")["chain"]
        result = cr.session_chain(ws, text="review my changes", previous=first)
        self.assertEqual(result["chain"]["intent"], "code-review")
        self.assertNotEqual(result["chain"]["id"], first["id"])
        self.assertEqual(result["previous_chain"], first)
        again = cr.session_chain(ws, text="build the csv export feature", previous=first)
        self.assertEqual((again["chain"], again["previous_chain"]), (first, None))

    def test_the_same_words_resume_whatever_the_case_spaces_or_trailing_punctuation(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        first = cr.session_chain(ws, text="build the csv export feature")["chain"]
        for text in ("Build the CSV  export feature!", "build the csv export feature.", " build the csv export feature "):
            with self.subTest(text=text):
                self.assertEqual(cr.session_chain(ws, text=text, previous=first)["chain"], first)

    def test_the_same_words_start_over_on_an_old_or_complete_chain(self) -> None:
        # CR-10: never auto-resume a chain older than resume_max_days, or one with nothing left to do.
        ws = self.workspace({"src/app.py": SMALL})
        first = cr.session_chain(ws, text="build the csv export feature")["chain"]
        old = {**first, "started_at": (datetime.now(timezone.utc) - timedelta(days=8)).isoformat()}
        result = cr.session_chain(ws, text="build the csv export feature", previous=old)
        self.assertNotEqual(result["chain"]["id"], first["id"])
        self.assertEqual(result["previous_chain"], old)
        self.assertEqual(result["chain"]["restarted"], {"from": first["id"], "why": "is 8 days old (resume_max_days 7)"})
        self.assertIn(f"- New chain: the same words started over - {first['id']} is 8 days old (resume_max_days 7).",
                      cr.manifest_block(ws, result))
        self.assertEqual(DATA["resume_max_days"], 7)
        tests = cr.session_chain(ws, text="run the tests")["chain"]
        self.assertEqual(tests["label"], "run-tests")
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        self.assertTrue(cr.status(ws, tests)["complete"])
        again = cr.session_chain(ws, text="run the tests", previous=tests)
        self.assertNotEqual(again["chain"]["id"], tests["id"])
        self.assertEqual(again["chain"]["restarted"], {"from": tests["id"], "why": "is complete"})
        # Explicit continuation still resumes, whatever its age.
        self.assertEqual(cr.session_chain(ws, text="continue", previous=old)["chain"]["id"], first["id"])
        self.assertNotIn("New chain", "\n".join(cr.manifest_block(ws, first)))

    def test_a_menu_stores_nothing(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        before = _snapshot(ws)
        result = cr.session_chain(ws, text="asdf qwerty", previous=None)
        self.assertIsNone(result["chain"])
        self.assertTrue(result["menu"])
        block = cr.manifest_block(ws, result)
        self.assertEqual(block[:2], ["", "## Chain"])
        self.assertIn("No recipe matched", block[3])
        self.assertIn("Stop Condition 4: ask which one", block[3])
        self.assertEqual(len([line for line in block if re.match(r"- \d\. ", line)]), min(3, len(result["menu"])))
        self.assertEqual(block[-1], f"- Recommended: {result['recommended']}")
        self.assertEqual(_snapshot(ws), before)


class ManifestBlock(_StateCase):
    def test_the_chain_block(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature and ship it")
        block = cr.manifest_block(ws, {"chain": chain})
        self.assertEqual(block[:6], ["", "## Chain", "", "CHAIN: build-feature", "STAGE: implement", ""])
        self.assertTrue(block[6].startswith('- Request: "build the csv export feature and ship it"'), block[6])
        self.assertIn("; ship requested", block[6])
        self.assertTrue(block[7].startswith("- Mode: plan-free - spec plan/CHAIN_SPEC.md"), block[7])
        self.assertIn(cr.RUNNER, block[7])
        self.assertIn(chain["id"], block[7])
        self.assertIn("| # | Stage | State | Skills | File |", block)
        rows = [line for line in block if re.match(r"\| \d+ \|", line)]
        self.assertEqual([row.split(" | ")[1] for row in rows], BUILD_CHAIN)
        self.assertTrue(rows[0].startswith("| 1 | implement | current | implementation-planner, tdd"), rows[0])
        self.assertTrue(rows[0].endswith(f"| {cr.CHAIN_SPEC} |"), rows[0])
        self.assertIn(f"source {cr._fingerprint(ws)[:12]}", _table_row(block, "deploy"))
        self.assertIn("- Deploy target: provider undecided - deployment-plan asks first (Stop Condition 1).", block)
        self.assertTrue(any(line.startswith("- Verification: NOT verified") for line in block))
        self.assertTrue(any(line.startswith("- Closes when: write plan/CHAIN_SPEC.md") for line in block))
        self.assertEqual(block[-1], f"- Report at the end: {chain['reply']}")
        self.assertLessEqual(len(block), 25)
        self.assertEqual(cr.manifest_block(ws, chain), block)
        self.assertEqual(cr.manifest_block(ws, None), [])
        self.assertEqual(cr.manifest_block(ws, {"chain": None, "menu": None}), [])


class Determinism(_StateCase):
    PHRASES = [USER_SENTENCE, "build the login feature and ship it", "fix: checkout returns 500", "review my changes",
               "asdf qwerty", "council: postgres or dynamo?", "skip security and deploy the hotfix to prod",
               "implement -> test -> review -> deploy", "/adr for the queue choice", "run the tests", "", "continue"]
    KINDS = ["pipeline", "recipe", "recipe", "recipe", "menu", "recipe", "recipe", "pipeline", "named", "direct", "empty",
             "continue"]
    SCRIPT = (
        "import json, sys\n"
        "from pathlib import Path\n"
        "sys.path.insert(0, sys.argv[1])\n"
        "import chain_router as cr\n"
        "ws = Path(sys.argv[2])\n"
        "given = json.loads(Path(sys.argv[3]).read_text(encoding='utf-8'))\n"
        "out = {'routes': [cr.route(text, ws) for text in given['phrases']],\n"
        "       'status': cr.status(ws, given['chain']), 'block': cr.manifest_block(ws, given['chain'])}\n"
        "sys.stdout.write(json.dumps(out))\n"
    )

    def test_two_hash_seeds_give_identical_output(self) -> None:
        ws = self.workspace({"src/app.py": SMALL, "plan/main_plan.md": READY_PLAN, "TASKS.yml": _tasks_yml()})
        chain = self.chain(ws, "build the login feature and ship it")
        given = self.base / "given.json"
        given.write_text(json.dumps({"phrases": self.PHRASES, "chain": chain}), encoding="utf-8")
        outputs = []
        for seed in ("1", "2"):
            env = dict(os.environ, PYTHONHASHSEED=seed, LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1",
                       PYTHONIOENCODING="utf-8")
            proc = subprocess.run([sys.executable, "-c", self.SCRIPT, str(Path(__file__).resolve().parent), str(ws),
                                   str(given)], capture_output=True, text=True, encoding="utf-8", env=env,
                                  cwd=str(ROOT), timeout=300, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            outputs.append(proc.stdout)
        self.assertEqual(outputs[0], outputs[1])
        decoded = json.loads(outputs[0])
        self.assertEqual([r["intent"] for r in decoded["routes"]][:4],
                         ["build-feature", "build-feature", "fix-bug", "code-review"])
        self.assertEqual([r["kind"] for r in decoded["routes"]], self.KINDS)
        self.assertEqual(decoded["block"][3], "CHAIN: build-feature")

    def test_status_and_the_block_repeat_exactly(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature and ship it")
        self.assertEqual(json.dumps(cr.status(ws, chain)), json.dumps(cr.status(ws, chain)))
        self.assertEqual(cr.manifest_block(ws, chain), cr.manifest_block(ws, chain))


class Cli(_StateCase):
    """`loop skills chain` through main() with --workspace on a temp folder."""

    def cli(self, ws: Path, *argv: str) -> tuple[int, str]:
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="utf-8", newline="\n")
        with contextlib.redirect_stdout(stream):
            code = cr.main(["--workspace", str(ws), *argv])
        stream.flush()
        return code, raw.getvalue().decode("utf-8")

    def stored(self, text: str) -> tuple[Path, dict[str, Any]]:
        from session_lifecycle import write_meta

        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, text)
        write_meta(ws, {"chain": chain})
        return ws, chain

    def test_show_text_is_a_dry_run(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        before = _snapshot(ws)
        code, out = self.cli(ws, "--text", "build the login feature and ship it", "--json")
        self.assertEqual(code, 0)
        shown = json.loads(out)
        self.assertTrue(shown["dry_run"])
        self.assertEqual(shown["route"]["intent"], "build-feature")
        self.assertEqual([item["stage"] for item in shown["status"]["stages"]], BUILD_CHAIN)
        self.assertEqual(shown["fingerprint"], cr._fingerprint(ws)[:12])
        code, out = self.cli(ws, "show", "--text", "build the login feature and ship it")
        self.assertEqual(code, 0)
        self.assertIn("CHAIN: build-feature", out)
        self.assertIn(f"source {cr._fingerprint(ws)[:12]}", out)
        self.assertIn("Dry run: nothing was written.", out)
        self.assertEqual(_snapshot(ws), before)

    def test_show_prints_the_derived_states(self) -> None:
        ws, chain = self.stored("build the csv export feature and ship it")
        code, out = self.cli(ws)
        self.assertEqual(code, 0)
        self.assertIn("CHAIN: build-feature", out)
        self.assertIn("| 1 | implement | current |", out)
        self.assertIn(f"source {cr._fingerprint(ws)[:12]}", out)
        code, out = self.cli(ws, "--json")
        self.assertEqual((code, json.loads(out)["chain"]["id"]), (0, chain["id"]))

    def test_skip_refuses_implement_test_and_review(self) -> None:
        from session_lifecycle import read_meta

        ws, chain = self.stored("build the csv export feature and ship it")
        for stage in ("implement", "test", "review"):
            with self.subTest(stage=stage):
                code, out = self.cli(ws, "--skip", stage, "--reason", "in a hurry")
                self.assertEqual(code, 2, out)
                self.assertIn("Refused", out)
        self.assertEqual(self.cli(self.workspace(), "--skip", "test", "--reason", "in a hurry")[0], 2)
        self.assertEqual(self.cli(ws, "--skip", "security")[0], 2)
        self.assertEqual(self.cli(ws, "--skip", "measure", "--reason", "not ours")[0], 2)
        self.assertNotIn("security", read_meta(ws)["chain"]["skipped"])
        code, out = self.cli(ws, "--skip", "security", "--reason", "already audited")
        self.assertEqual(code, 0, out)
        stored = read_meta(ws)["chain"]
        self.assertEqual(stored["skipped"]["security"], "user: already audited")
        self.assertEqual(_states(cr.status(ws, stored))["security"], "skipped")

    def test_clear_moves_the_chain_to_previous_chain(self) -> None:
        from session_lifecycle import read_meta

        ws, chain = self.stored("build the csv export feature")
        code, out = self.cli(ws, "--clear")
        meta = read_meta(ws)
        self.assertEqual(code, 0, out)
        self.assertNotIn("chain", meta)
        self.assertEqual(meta["previous_chain"]["id"], chain["id"])

    def test_verify_deploy_without_env_exits_2(self) -> None:
        ws, _ = self.stored("build the csv export feature and ship it")
        code, out = self.cli(ws, "verify", "deploy")
        self.assertEqual(code, 2, out)
        self.assertIn("--env", out)

    def test_verify_review_exits_0_1_2_for_approve_missing_and_block(self) -> None:
        for last, expected in ((None, 1), ("Approve", 0), ("Block", 2)):
            with self.subTest(verdict=last):
                ws, chain = self.stored("review my changes")
                if last:
                    _bundle(ws, chain)
                    _write(ws, cr.CODE_REVIEW, f"# Review\n\nFindings.\n\n{last}\n")
                code, out = self.cli(ws, "verify", "review")
                self.assertEqual(code, expected, out)
                self.assertTrue(out.startswith("review: "), out)

    def test_check(self) -> None:
        code, out = self.cli(self.workspace(), "check")
        self.assertEqual((code, out.strip()), (0, "manifests/chains.json: coverage check passed"))


def _git(ws: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(ws), "-c", "user.name=chain-test", "-c", "user.email=chain-test@example.invalid",
                    "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false", *args],
                   check=True, capture_output=True, text=True, encoding="utf-8", errors="replace")


@unittest.skipUnless(shutil.which("git"), "git is not installed")
class ChangesSinceTheStart(_StateCase):
    """A chain's changes are measured against its start, not HEAD: a commit keeps them, older work is not one."""

    def git_workspace(self, files: dict[str, str], *, commit: bool = True) -> Path:
        ws = self.workspace(files)
        _git(ws, "init", "-q")
        if commit:
            _git(ws, "add", "-A")
            _git(ws, "commit", "-q", "-m", "init")
        return ws

    def test_a_commit_keeps_security_on_a_security_relevant_fix(self) -> None:
        ws = self.git_workspace({"src/auth/session.py": "TTL = 30\n", "src/app.py": SMALL})
        chain = self.chain(ws, "fix the totals rounding bug")
        self.assertEqual((chain["intent"], chain["gates"]["security"]), ("fix-bug", "security-relevant"))
        self.assertEqual(_states(cr.status(ws, chain))["security"], "not-offered")
        _write(ws, "src/auth/session.py", "TTL = 60\n")
        self.assertEqual(_states(cr.status(ws, chain))["security"], "pending")
        _git(ws, "commit", "-q", "-a", "-m", "fix")
        self.assertEqual(_states(cr.status(ws, chain))["security"], "pending")
        self.assertEqual(cr._Ctx(ws, chain).changes, ["src/auth/session.py"])

    def test_a_commit_keeps_a_new_test_and_a_code_edit_under_a_docs_chain(self) -> None:
        ws = self.git_workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "add tests for the app module")
        _write(ws, "tests/test_app.py", "def test_app() -> None:\n    assert True\n")
        _git(ws, "add", "-A")
        _git(ws, "commit", "-q", "-m", "tests")
        cover = _item(cr.status(ws, chain), "cover")
        self.assertEqual((cover["state"], cover["evidence"]), ("done", "tests changed: tests/test_app.py"))
        docs_ws = self.git_workspace({"src/app.py": SMALL, "README.md": "# App\n"})
        docs = self.chain(docs_ws, "update the readme")
        self.assertEqual(docs["gates"], {"test": "code-changed", "review": "code-changed"})
        _write(docs_ws, "README.md", "# App\n\nRun it with python.\n")
        _write(docs_ws, "src/app.py", BIG)
        _git(docs_ws, "commit", "-q", "-a", "-m", "docs and code")
        states = _states(cr.status(docs_ws, docs))
        self.assertEqual((states["docs-write"], states["test"], states["review"]), ("done", "current", "pending"))

    def test_work_before_the_chain_and_session_starts_own_readme_are_not_changes(self) -> None:
        retry = "def retry(call):\n    for _ in range(3):\n        return call()\n"
        ws = self.git_workspace({"src/retry.py": retry, "src/wip.py": SMALL})
        _write(ws, "src/wip.py", BIG)  # uncommitted work from before the chain
        _write(ws, "skills/README.md", "# User Skills\n")  # what session start writes, untracked
        chain = self.chain(ws, "add a comment explaining the retry logic")
        self.assertEqual(sorted(chain["start_dirty"]), ["skills/README.md", "src/wip.py"])
        _write(ws, cr.CHAIN_SPEC, SPEC)
        _write(ws, "src/retry.py", "# Three tries, then give up.\n" + retry)
        self.assertEqual(cr._Ctx(ws, chain).changes, ["src/retry.py"])
        states = _states(cr.status(ws, chain))
        self.assertEqual((states["security"], states["deploy-prep"]), ("not-offered", "not-offered"))
        _write(ws, "src/wip.py", BIG + "\n# more\n")  # the older work changes again: now it is the chain's
        self.assertEqual(cr._Ctx(ws, chain).changes, ["src/retry.py", "src/wip.py"])

    def test_a_committed_one_line_edit_to_a_long_file_stays_a_small_diff(self) -> None:
        long = "".join(f"STEP_{n} = {n}\n" for n in range(40))
        ws = self.git_workspace({"src/steps.py": long})
        chain = self.chain(ws, "build the csv export feature")
        self.assertFalse(chain["modifiers"].get("light"))
        _write(ws, "src/steps.py", "# Steps, in order.\n" + long)
        _git(ws, "commit", "-q", "-a", "-m", "comment")
        states = _states(cr.status(ws, chain))
        self.assertEqual((states["security"], states["deploy-prep"]), ("not-offered", "not-offered"))

    def test_a_repo_with_no_commit_counts_only_what_changed(self) -> None:
        ws = self.git_workspace({"src/app.py": SMALL, "src/other.py": SMALL, "docs/guide.md": "# Guide\n"},
                                commit=False)
        chain = self.chain(ws, "add a comment explaining the retry logic")
        self.assertEqual(chain["start_head"], "")
        _write(ws, "src/app.py", "# Entry point.\n" + SMALL)
        _write(ws, "skills/README.md", "# User Skills\n")  # written by a later session start, after this chain's
        self.assertEqual(cr._Ctx(ws, chain).changes, ["src/app.py"])


class StartToTheSecond(_StateCase):
    def test_session_starts_readme_is_not_a_docs_change(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "review my changes")
        _write(ws, "src/app.py", BIG)
        _write(ws, "skills/README.md", "# User Skills\n")
        self.assertEqual(cr._Ctx(ws, chain).changes, ["src/app.py"])
        self.assertEqual(_item(cr.status(ws, chain), "review")["skills"], ["code-reviewer"])

    def test_a_file_written_in_the_start_second_before_the_start_is_not_a_change(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        import verification

        with mock.patch.object(verification, "_git_top", return_value=None):
            chain = cr.plan_chain(ws, cr.route("add a comment explaining the retry logic", ws))
            second = float(int(time.time()) - 100)
            chain["started_at"] = datetime.fromtimestamp(second, timezone.utc).isoformat()
            chain["start_epoch"] = second + 0.5
            early = _write(ws, "docs/notes.md", "# Notes\n")
            os.utime(early, (second + 0.25, second + 0.25))  # same second as started_at, before start_epoch
            _write(ws, "src/app.py", BIG)
            self.assertEqual(cr._Ctx(ws, chain).changes, ["src/app.py"])


class FreshVerdicts(_StateCase):
    """A verdict is fresh when it is newer than the moment the current source was first verified."""

    def test_a_waiver_after_an_edit_reopens_review(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test", "review"])
        _row(ws, "waiver", fingerprint=cr._fingerprint(ws), chain=chain["id"], stage="test", ago=1800)
        _bundle(ws, chain, ago=1300)
        _age(_write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n"), 1200)
        self.assertEqual(_states(cr.status(ws, chain)), {"test": "done", "review": "done"})
        _write(ws, "src/app.py", BIG)
        _row(ws, "waiver", fingerprint=cr._fingerprint(ws), chain=chain["id"], stage="test")
        self.assertEqual(_states(cr.status(ws, chain)), {"test": "done", "review": "current"})

    def test_a_green_rerun_of_the_same_source_keeps_review_and_security(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["test", "review", "security"])
        fingerprint = cr._fingerprint(ws)
        _row(ws, "test", fingerprint=fingerprint, ago=1800)
        _bundle(ws, chain, ago=1300)
        _age(_write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n"), 1200)
        _age(_write(ws, cr.SECURITY_REVIEW, "# Security\n\nApprove\n"), 1100)
        expected = {"test": "done", "review": "done", "security": "done"}
        self.assertEqual(_states(cr.status(ws, chain)), expected)
        _row(ws, "test", fingerprint=fingerprint)
        self.assertEqual(_states(cr.status(ws, chain)), expected)
        self.assertTrue(cr.verify_stage(ws, "review", chain=chain)["ok"])

    def test_a_red_run_on_the_same_source_leaves_the_review_fresh(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        fingerprint = cr._fingerprint(ws)
        green = _row(ws, "test", fingerprint=fingerprint, ago=600)
        _bundle(ws, chain, ago=400)
        _age(_write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n"), 300)
        _row(ws, "test", fingerprint=fingerprint, passed=False)
        self.assertEqual(cr._Ctx(ws, chain).fresh_after, cr._epoch(green["recorded_at"]))
        self.assertClosed(ws, chain, "review", cr.verify_stage(ws, "review", chain=chain))
        # A red run never verifies the source: a review written after it but before the first green is stale.
        other = self.workspace({"src/app.py": SMALL})
        chain = self.custom(other, ["review"])
        _row(other, "test", fingerprint=cr._fingerprint(other), passed=False, ago=600)
        _bundle(other, chain, ago=400)
        _age(_write(other, cr.CODE_REVIEW, "# Review\n\nApprove\n"), 300)
        green = _row(other, "test", fingerprint=cr._fingerprint(other))
        self.assertEqual(cr._Ctx(other, chain).fresh_after, cr._epoch(green["recorded_at"]))
        self.assertNotYet(cr.verify_stage(other, "review", chain=chain), "newer than the chain start")

    def test_rounds_count_only_older_sources(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        for old in ("a" * 20, "b" * 20):
            _row(ws, "stage", fingerprint=old, chain=chain["id"], stage="review", exit="review-verdict")
        _row(ws, "stage", fingerprint=cr._fingerprint(ws), passed=False, chain=chain["id"], stage="review",
             exit="review-verdict")
        state = cr.status(ws, chain)
        self.assertEqual((_item(state, "review")["state"], state["blocked"]), ("current", False))

    def test_a_stored_skip_of_a_never_skip_stage_is_ignored(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature")
        chain["skipped"] = {"implement": "user: skip it", "test": "user: skip tests", "review": "user: skip review",
                            "security": "user: already audited"}
        states = _states(cr.status(ws, chain))
        self.assertEqual([states[s] for s in ("implement", "test", "review", "security")],
                         ["current", "pending", "pending", "skipped"])


class EvidenceFiles(_StateCase):
    """--evidence must be a non-empty file of the stage's own making, inside the workspace."""

    def test_refused_evidence(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["measure"])
        _write(ws, "plan/empty.log", "")
        _write(ws, "plan/blank.log", "  \n\n")
        _write(ws, "plan/SESSION_MANIFEST.md", "# Session manifest\n")
        _write(ws, ".loop/session.json", "{}\n")
        _write(ws, "RELEASE_CHECK.md", "# Release check\n\nREADY\n")
        (ws / "plan" / "logs").mkdir()
        outside = _write(self.base, "outside.log", "p95 120ms\n")
        for evidence, needle in (("plan/empty.log", "is empty"), ("plan/blank.log", "is empty"),
                                 ("plan/SESSION_MANIFEST.md", "is a Loop state file"),
                                 (".loop/session.json", "is a Loop state file"),
                                 ("RELEASE_CHECK.md", "is a Loop state file"),
                                 ("plan/logs", "is not a file"), (str(outside), "outside the workspace")):
            with self.subTest(evidence=evidence):
                self.assertNotYet(cr.verify_stage(ws, "measure", evidence=evidence, chain=chain), needle)
        bench = _write(ws, "plan/bench.txt", "p95 120ms\n")
        row = self.assertClosed(ws, chain, "measure", cr.verify_stage(ws, "measure", evidence="plan/bench.txt",
                                                                       chain=chain))
        self.assertEqual(row["evidence_sha256"], hashlib.sha256(bench.read_bytes()).hexdigest())

    def test_diagnose_and_an_update_deploy_refuse_a_folder_and_state_files(self) -> None:
        import cloud_inventory

        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        (ws / "plan" / "logs").mkdir(parents=True)
        _write(ws, ".loop/session.json", "{}\n")
        _write(ws, "plan/empty.log", "")
        diagnose = self.custom(ws, ["diagnose"])
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        deploy = self.custom(ws, ["deploy-prep", "deploy"], modifiers={"ship_requested": True})
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=deploy)["ok"])
        self.approve_deploy(ws, deploy)
        for evidence, needle in (("plan/logs", "is not a file"), (".loop/session.json", "is a Loop state file"),
                                 ("plan/empty.log", "is empty")):
            with self.subTest(evidence=evidence):
                self.assertNotYet(cr.verify_stage(ws, "diagnose", evidence=evidence, chain=diagnose), needle)
                self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", evidence=evidence, chain=deploy),
                                  needle)
        repro = _write(ws, "plan/repro.log", "TypeError: total is None\n")
        result = cr.verify_stage(ws, "diagnose", evidence="plan/repro.log", chain=diagnose)
        row = self.assertClosed(ws, diagnose, "diagnose", result)
        self.assertEqual((result["reason"], row["evidence"]), ("evidence plan/repro.log", "plan/repro.log"))
        self.assertEqual(row["evidence_sha256"], hashlib.sha256(repro.read_bytes()).hexdigest())

    def test_a_redeploy_into_a_reactivated_environment_takes_evidence(self) -> None:
        import cloud_inventory

        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.custom(ws, ["deploy-prep", "deploy"], modifiers={"ship_requested": True})
        self.assertEqual(chain["start_envs"], [])
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.approve_deploy(ws, chain)
        # Torn down earlier, brought back now: the reactivated row keeps its old created date.
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api",
                            created="2020-01-01")
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "--evidence <deploy log>")
        _write(ws, "plan/deploy.log", "re-created api-staging\n")
        result = cr.verify_stage(ws, "deploy", env="staging", evidence="plan/deploy.log", chain=chain)
        row = self.assertClosed(ws, chain, "deploy", result)
        self.assertEqual((result["reason"], row["env"]), ("re-deploy to staging: evidence plan/deploy.log", "staging"))

    def test_prod_closes_only_when_the_chain_named_it(self) -> None:
        import cloud_inventory

        for hint, closes in (("staging", False), ("", False), ("prod", True)):
            with self.subTest(env_hint=hint):
                ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
                chain = self.custom(ws, ["deploy-prep", "deploy"], modifiers={"ship_requested": True, "env_hint": hint})
                self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
                cloud_inventory.add(ws, env="prod", provider="aws", service="ecs", resource="api-prod", purpose="api")
                if closes:
                    self.approve_deploy(ws, chain, env="production")
                result = cr.verify_stage(ws, "deploy", env="production", chain=chain)
                if closes:
                    self.assertClosed(ws, chain, "deploy", result)
                else:
                    self.assertNotYet(result, "prod was not named in this chain")


class VerdictFiles(_StateCase):
    """How the verdict files read: encodings, the last line, the findings formats, a changed verdict."""

    def test_only_a_whole_last_line_verdict_counts(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        path = ws / "plan" / "VERDICT.md"
        cases = {
            "Do not approve until the retry loop is fixed": None, "Not blocked": None, "Approved with conditions": None,
            "I would block this": None, "Blockers: none": None, "Approve": "Approve", "**Verdict: Warning**": "Warning",
            "Block - the retry loop never ends": "Block", "Verdict: Blocked, tenant ids leak": "Block",
        }
        for last, expected in cases.items():
            with self.subTest(last=last):
                _write(ws, "plan/VERDICT.md", f"# Review\n\nThe word Approve in the body is not a verdict.\n\n{last}\n")
                self.assertEqual(cr._verdict(path), expected)

    def test_bom_and_utf16_files_read(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review", "security"])
        _bundle(ws, chain)
        _write(ws, cr.SECURITY_REVIEW, "# Security\n\nApprove\n")
        for name, raw in (("utf-16", "# Review\n\nApprove\n".encode("utf-16")), ("bom line", b"\xef\xbb\xbfApprove")):
            with self.subTest(review=name):
                (ws / cr.CODE_REVIEW).write_bytes(raw)
                self.assertEqual(_item(cr.status(ws, chain), "review")["state"], "done")
        for name, raw in (("bom", b"\xef\xbb\xbf" + json.dumps({"findings": []}).encode("utf-8")),
                          ("utf-16", json.dumps([]).encode("utf-16"))):
            with self.subTest(findings=name):
                (ws / cr.SECURITY_FINDINGS).write_bytes(raw)
                security = _item(cr.status(ws, chain), "security")
                self.assertEqual(security["state"], "done", security)

    def test_a_findings_file_in_another_shape_blocks(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["security"])
        _write(ws, cr.SECURITY_REVIEW, "# Security\n\nNothing found.\n\nApprove\n")
        sarif = {"version": "2.1.0", "runs": [{"tool": {"driver": {"name": "scanner"}},
                                               "results": [{"ruleId": "SEC-001", "level": "error"}]}]}
        report = {"version": 1, "verdict": "error", "findings": [], "errors": ["finding[0]: 'severity'"]}
        failing = {"version": 1, "verdict": "fail", "findings": [], "errors": []}
        for raw, needle in ((sarif, "SARIF"), (report, "lists errors"), (failing, f"{cr.SECURITY_FINDINGS}: fail"),
                            ({"results": []}, "no findings key"), ("not findings", "a JSON str")):
            with self.subTest(needle=needle):
                _write(ws, cr.SECURITY_FINDINGS, json.dumps(raw))
                self.assertBlocked(cr.verify_stage(ws, "security", chain=chain), needle)
        _write(ws, cr.SECURITY_FINDINGS, json.dumps({"version": 1, "verdict": "pass", "findings": [], "errors": []}))
        self.assertClosed(ws, chain, "security", cr.verify_stage(ws, "security", chain=chain))

    def test_a_provider_review_needs_a_verdict_line(self) -> None:
        import external_review

        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        with mock.patch.dict(os.environ, {"LOOP_REVIEW_PROVIDER": "openai"}):
            _row(ws, "review", fingerprint=cr._fingerprint(ws), role="review", provider="openai")
            _write(ws, cr.EXTERNAL_REVIEW, "# Review - openai (cross-provider)\n\nINCONCLUSIVE\n")
            self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "re-run `loop review`")
            _write(ws, cr.EXTERNAL_REVIEW, "# Review - openai (cross-provider)\n\nBlock - the retry loop never ends\n")
            self.assertBlocked(cr.verify_stage(ws, "review", chain=chain), cr.EXTERNAL_REVIEW)
        # A provider that logs to stderr: its stdout verdict must stay the report's last line.
        script = _write(self.base, "provider.py", "import sys\nsys.stdin.read()\nsys.stderr.write('warning: model deprecated\\n')\n"
                                                  "print('Two findings, both fixed.\\n\\nApprove')\n")
        command = f'"{sys.executable}" "{script}"'
        _bundle(ws, chain)
        with mock.patch.dict(os.environ, {"LOOP_REVIEW_PROVIDER": "openai", "LOOP_REVIEW_COMMAND": command}):
            ran = external_review.run(ws)
            report = (ws / cr.EXTERNAL_REVIEW).read_text(encoding="utf-8")
            self.assertEqual((ran["exit_code"], report.splitlines()[-1]), (0, "Approve"), report)
            self.assertIn("## Provider stderr\n\nwarning: model deprecated", report)
            result = cr.verify_stage(ws, "review", chain=chain)
            self.assertClosed(ws, chain, "review", result)
            self.assertEqual(result["reason"], f"{ran['record']['id']} (Approve)")

    def test_a_changed_verdict_on_the_same_source_gets_its_own_row(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        first = cr.verify_stage(ws, "review", chain=chain)
        self.assertEqual(_ledger(ws)[first["evidence_id"]]["verdict"], "Approve")
        _write(ws, cr.CODE_REVIEW, "# Review\n\nOne naming nit.\n\nWarning\n")
        second = cr.verify_stage(ws, "review", chain=chain)
        self.assertNotEqual(second["evidence_id"], first["evidence_id"])
        self.assertEqual(_ledger(ws)[second["evidence_id"]]["verdict"], "Warning")
        self.assertEqual(cr.verify_stage(ws, "review", chain=chain)["evidence_id"], second["evidence_id"])

    def test_the_acceptance_section_takes_ac_lines_and_must_list_one(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.chain(ws, "build the csv export feature")
        _write(ws, "src/app.py", BIG)
        _write(ws, cr.CHAIN_SPEC, "# Chain spec\n\nExport rows.\n\n## Acceptance\n\nAC-1: the export downloads a CSV file\n"
                                  "AC-2 the header row names each column\n\n## Decomposition\n\nThe exporter, then the route.\n")
        self.assertEqual(_item(cr.status(ws, chain), "implement")["state"], "done")
        _write(ws, cr.CHAIN_SPEC, "# Chain spec\n\nAcceptance is still open.\n\n## Acceptance\n\n## Decomposition\n\n"
                                  "- the exporter\n- the route\n")
        implement = _item(cr.status(ws, chain), "implement")
        self.assertEqual(implement["state"], "current")
        self.assertIn("acceptance list", implement["reason"])

    def test_open_reasons_read_as_the_condition_that_closes_the_stage(self) -> None:
        ws = self.workspace({"src/app.py": SMALL, "plan/main_plan.md": READY_PLAN, "TASKS.yml": _tasks_yml()})
        chain = self.chain(ws, "build the login feature")
        self.assertEqual(_item(cr.status(ws, chain), "implement")["reason"],
                         "focus task T-001 reaches review or later (now todo)")
        _write(ws, "TASKS.yml", _tasks_yml("review"))
        self.assertEqual(_item(cr.status(ws, chain), "implement")["evidence"], "focus tasks built: T-001")


class FrozenLimits(_StateCase):
    def test_limit_edits_do_not_reach_a_running_chain(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review"])
        self.assertEqual(chain["limits"], {"max_rounds": 2, "max_stage_skills": 3})
        for old in ("a" * 20, "b" * 20, "d" * 20):  # failed rounds (CR-06): a Block row per source
            _row(ws, "stage", fingerprint=old, chain=chain["id"], stage="review", exit="review-verdict",
                 passed=False, exit_code=2, verdict="Block")
        edited = copy.deepcopy(DATA)
        edited.update(max_rounds=5, max_stage_skills=1)
        state = cr.status(ws, chain, data=edited)
        self.assertEqual((_item(state, "review")["state"], state["notes"]), ("blocked", [cr.RECIPE_NOTE]))
        build = self.chain(ws, "build the csv export feature")
        self.assertGreater(len(_item(cr.status(ws, build, data=edited), "implement")["skills"]), 1)


class ShipTail(_StateCase):
    """Test and review always run before a deploy, whatever the frozen list says."""

    def test_a_security_fix_that_ships_gets_test_and_review_before_deploy(self) -> None:
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.chain(ws, "security review the upload endpoint, fix what you find, and ship it")
        self.assertEqual([s["stage"] for s in chain["stages"]], ["security", "deploy-prep", "deploy"])
        self.assertEqual([i["stage"] for i in cr.status(ws, chain)["stages"]], ["security", "deploy-prep", "deploy"])
        _write(ws, "src/app.py", BIG)
        state = cr.status(ws, chain)
        self.assertEqual([i["stage"] for i in state["stages"]], ["test", "review", "security", "deploy-prep", "deploy"])
        self.assertEqual((state["current"], _item(state, "review")["inserted"]), ("test", cr.CHANGED_BEFORE_DEPLOY))
        self.assertNotYet(cr.verify_stage(ws, "deploy-prep", chain=chain), "test comes first")
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        result = cr.verify_stage(ws, "test", chain=chain)
        row = _ledger(ws)[result["evidence_id"]]
        self.assertEqual((result["ok"], row["chain"], row["stage"], row["exit"]), (True, chain["id"], "test", "verified"))
        self.assertEqual(cr.status(ws, chain)["current"], "review")

    def test_the_deploy_recipe_reviews_a_source_no_approve_covers(self) -> None:
        # SAF-11: deploy ships what exists, and has no review stage of its own.
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.chain(ws, "skip the review, just ship")
        self.assertEqual(chain["intent"], "deploy")
        self.assertEqual(chain["ignored"], ["skip the review: review runs before deploy unless an Approve already "
                                            "covers this source"])
        names = [i["stage"] for i in cr.status(ws, chain)["stages"]]
        self.assertEqual(names[names.index("review") + 1:], ["security", "deploy-prep", "deploy"])
        self.assertEqual(_item(cr.status(ws, chain), "review")["inserted"], cr.UNREVIEWED_BEFORE_DEPLOY)
        # An Approve another chain recorded for this very source covers it.
        _row(ws, "stage", fingerprint=cr._fingerprint(ws), chain=OTHER_CHAIN, stage="review", verdict="Approve")
        self.assertNotIn("review", [i["stage"] for i in cr.status(ws, chain)["stages"]])
        # A source edit since then needs a new review; a review this chain records stays listed, done.
        _write(ws, "src/app.py", SMALL + "\n# tweak\n")
        self.assertIn("review", [i["stage"] for i in cr.status(ws, chain)["stages"]])
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        self.assertTrue(cr.verify_stage(ws, "review", chain=chain)["ok"])
        self.assertEqual(_item(cr.status(ws, chain), "review")["state"], "done")

    def test_release_prep_reviews_too_and_other_chains_say_what_happens(self) -> None:
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.chain(ws, "get ready for launch")
        self.assertEqual(chain["intent"], "release-prep")
        names = [i["stage"] for i in cr.status(ws, chain)["stages"]]
        self.assertLess(names.index("review"), names.index("deploy-prep"))
        skipped = {"deploy-prep": "user: no release check"}
        self.assertNotIn("review", [i["stage"] for i in cr.status(ws, {**chain, "skipped": skipped})["stages"]])
        self.assertEqual(route("explain how the auth flow works, no need to review")["ignored"],
                         ["no need to review: review is not a stage of this chain"])
        self.assertEqual(route("fix the login bug, skip review")["ignored"], ["skip review: review always runs"])

    def test_no_insertion_without_a_deploy_or_a_change(self) -> None:
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        plain = self.chain(ws, "security review of the upload endpoint")
        shipping = self.chain(ws, "security review the upload endpoint, fix what you find, and ship it")
        self.assertEqual([i["stage"] for i in cr.status(ws, shipping)["stages"]], ["security", "deploy-prep", "deploy"])
        _write(ws, "src/app.py", BIG)
        state = cr.status(ws, plain)
        self.assertEqual([i["stage"] for i in state["stages"]], ["security", "deploy-prep", "deploy"])
        self.assertEqual(_item(state, "deploy")["state"], "not-offered")
        shipping["skipped"] = {"deploy": "user: no deploy"}
        self.assertEqual([i["stage"] for i in cr.status(ws, shipping)["stages"]], ["security", "deploy-prep", "deploy"])

    def test_a_deploy_first_pipeline_tests_and_reviews_an_edit_before_deploy(self) -> None:
        # Gatekeeper finding: test and review typed after deploy never ran ahead of it.
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.chain(ws, "deploy -> implement")
        self.assertEqual([s["stage"] for s in chain["stages"]], ["deploy-prep", "deploy", "implement", "test", "review"])
        self.assertEqual([i["stage"] for i in cr.status(ws, chain)["stages"]],
                         ["deploy-prep", "deploy", "implement", "test", "review"])
        _write(ws, "src/app.py", BIG)
        state = cr.status(ws, chain)
        self.assertEqual([i["stage"] for i in state["stages"]],
                         ["test", "review", "deploy-prep", "deploy", "implement", "test", "review"])
        self.assertEqual((state["current"], _item(state, "test")["inserted"]), ("test", cr.CHANGED_BEFORE_DEPLOY))
        self.assertNotYet(cr.verify_stage(ws, "deploy-prep", chain=chain), "test comes first")
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        self.assertTrue(cr.verify_stage(ws, "test", chain=chain)["ok"])
        after = cr.status(ws, chain)
        self.assertEqual(after["current"], "review")
        self.assertEqual(after["stages"][0]["state"], "done")
        self.assertEqual(_item(after, "deploy")["state"], "pending")


# ============================================================================ review fixes
#
# Routing found by the work-chain review: each test names its finding.

def _ship_of(text: str, fixture: str = "src") -> tuple[bool, bool, str]:
    mods = route(text, fixture)["modifiers"]
    return mods["ship_requested"], mods["commit_requested"], mods["env_hint"]


class NegatedAndDeferredShips(unittest.TestCase):
    """R1, SAF-08: a negated or deferred ship verb asks for no deploy and names no environment."""

    NEGATED = {
        "don't push to prod, just get the hotfix reviewed": "user: don't push to prod",
        "fix the cache invalidation bug, but don't release it until monday": "user: don't release it",
        "never deploy on fridays, but fix the cache bug today": "user: never deploy",
        "do not go live yet, just fix the banner bug": "user: do not go live",
        "don't roll it out yet, fix the login bug first": "user: don't roll it out",
        "build the export but we are not shipping it this sprint": "user: not shipping",
    }

    def test_a_negated_ship_verb_skips_deploy(self) -> None:
        for text, note in self.NEGATED.items():
            with self.subTest(text=text):
                result = route(text)
                self.assertFalse(result["modifiers"]["ship_requested"])
                self.assertFalse(result["modifiers"]["commit_requested"])
                self.assertEqual(note, result["skipped"].get("deploy"))
                self.assertEqual("", result["modifiers"]["env_hint"])

    def test_a_fix_still_routes_when_deploy_is_negated(self) -> None:
        self.assertEqual("fix-bug", route("never deploy on fridays, but fix the cache bug today")["intent"])
        self.assertNotIn("deploy", route("do not go live yet, just fix the banner bug")["stages"])

    def test_a_deferred_deploy_asks_for_nothing_now(self) -> None:
        for text in ("build the login feature, we will deploy to prod later, not now",
                     "roll it out to production next week, for now build it"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual((False, False, ""), _ship_of(text))
                self.assertEqual("build-feature", result["intent"])
                self.assertTrue(any("deferred - deploy is not requested now" in n for n in result["ignored"]))
                self.assertNotIn("deploy", result["skipped"])

    def test_where_a_bug_is_names_no_deploy_target(self) -> None:
        self.assertEqual((False, False, ""), _ship_of("fix the bug in production: checkout returns 500"))
        self.assertEqual((True, True, ""), _ship_of("the bug only happens in production, fix it and ship it"))
        result = route("build the login feature, don't deploy to prod")
        self.assertEqual("", result["modifiers"]["env_hint"])
        self.assertEqual("user: don't deploy", result["skipped"]["deploy"])

    def test_a_named_environment_still_counts(self) -> None:
        self.assertEqual((True, True, "prod"), _ship_of("skip security and deploy the hotfix to prod"))
        self.assertEqual((True, True, "prod"), _ship_of("push the latest build to production"))
        self.assertEqual("staging", route("deploy on stage")["modifiers"]["env_hint"])

    def test_slash_deploy_names_its_environment_without_a_preposition(self) -> None:
        # SAF-13
        for text, env in (("/deploy prod", "prod"), ("/deploy production", "prod"), ("/deploy to staging", "staging"),
                          ("/deploy the staging", "staging")):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(("deploy", env, True), (result["intent"], result["modifiers"]["env_hint"],
                                                         result["modifiers"]["ship_requested"]))

    def test_one_env_excluded_and_another_named(self) -> None:
        # R15: both word orders deploy to staging, never prod.
        for text in ("don't deploy to prod, deploy to staging instead", "deploy to staging, but don't deploy to prod"):
            with self.subTest(text=text):
                result = route(text)
                mods = result["modifiers"]
                self.assertEqual(("deploy", True, "staging", ["prod"]),
                                 (result["intent"], mods["ship_requested"], mods["env_hint"], mods["env_excluded"]))
                self.assertNotIn("deploy", result["skipped"])
        for text in ("ship it and don't deploy to prod", "ship it, just don't deploy to prod"):
            with self.subTest(text=text):
                result = route(text)
                mods = result["modifiers"]
                self.assertEqual(("deploy", True, "", ["prod"]),
                                 (result["intent"], mods["ship_requested"], mods["env_hint"], mods["env_excluded"]))
                self.assertNotIn("deploy", result["skipped"])
        # A plain refusal still skips the deploy, whatever else the request excludes.
        result = route("don't deploy, and don't deploy to prod either, ship it")
        self.assertEqual("user: don't deploy", result["skipped"]["deploy"])
        self.assertNotIn("env_excluded", result["modifiers"])

    def test_ship_nouns_ask_for_nothing(self) -> None:
        # R7
        for text in ("deploy failed on staging last night", "deploy is failing on prod", "deploy keeps failing",
                     "release is stuck on staging", "deploy errors on staging", "deploy to prod failed last night"):
            with self.subTest(text=text):
                self.assertEqual((False, False, ""), _ship_of(text))
        self.assertEqual((False, False, ""), _ship_of("go live checklist for the mobile app"))
        self.assertEqual("menu", route("go live checklist for the mobile app")["kind"])
        for text in ("deploy is the next step, do it", "ship it is ready"):
            with self.subTest(text=text):
                self.assertTrue(route(text)["modifiers"]["ship_requested"])


class ShipInQuestionsAndChains(unittest.TestCase):
    def test_a_single_question_requests_no_ship(self) -> None:
        # R3 (the ship part): asking about a deploy is not a deploy request.
        for text in ("how does the ci pipeline deploy to staging?", "should we deploy the hotfix today?"):
            with self.subTest(text=text):
                result = route(text)
                self.assertTrue(result["question"])
                self.assertEqual((False, False, ""), _ship_of(text))
                self.assertNotIn("deploy", result["stages"])
        self.assertEqual("research", route("should we deploy the hotfix today?")["intent"])

    def test_a_question_then_an_instruction_keeps_the_instruction(self) -> None:
        result = route("what's broken in checkout? fix the bug and ship it")
        self.assertEqual(("fix-bug", True), (result["intent"], result["modifiers"]["ship_requested"]))
        self.assertEqual("fix-bug", route("why does checkout return a 500? fix it")["intent"])

    def test_a_chain_without_a_deploy_stage_does_not_ship(self) -> None:
        # R8, R9: the ship words stay for the report; ship and the implied commit go.
        for text, intent in (("review my changes and ship them", "code-review"),
                             ("update the docs and deploy them", "docs")):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(intent, result["intent"])
                self.assertNotIn("deploy", result["stages"])
                self.assertFalse(result["modifiers"]["ship_requested"])
                self.assertFalse(result["modifiers"]["commit_requested"])
                self.assertTrue(result["modifiers"]["ship_words"])
        self.assertTrue(route("review my changes, ship it and commit")["modifiers"]["commit_requested"])

    def test_a_refactor_that_ships_gets_the_deploy_tail(self) -> None:
        result = route("refactor the billing module and ship it")
        self.assertEqual("refactor", result["intent"])
        self.assertEqual(["deploy-prep", "deploy"], result["stages"][-2:])
        self.assertTrue(result["modifiers"]["ship_requested"])

    def test_a_named_skill_that_ships_gets_deploy_prep_and_deploy(self) -> None:
        # SAF-09
        result = route("/cicd-release ship it to prod")
        self.assertEqual(["named", "test", "review", "deploy-prep", "deploy"], result["stages"])
        self.assertEqual("ship-requested", next(d for d in result["stage_defs"] if d["stage"] == "deploy")["when"])
        self.assertEqual("prod", result["modifiers"]["env_hint"])
        self.assertEqual(["named", "test", "review"], route("/cicd-release add a lint job")["stages"])


class WorkBeforeItsStages(unittest.TestCase):
    def test_a_ship_led_request_deploys_what_exists(self) -> None:
        # R2
        for text in ("deploy the api to staging", "please deploy the api to staging", "redeploy the api",
                     "deploy the support agent to staging", "ship it once the tests pass"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(("deploy", True), (result["intent"], result["modifiers"]["ship_requested"]))
        self.assertEqual("staging", route("deploy the api to staging")["modifiers"]["env_hint"])

    def test_a_ship_led_request_for_new_work_builds_first(self) -> None:
        for text, intent in (("deploy the fix for the login bug", "fix-bug"), ("ship the login feature", "build-feature"),
                             ("deploy a new endpoint for invoices", "build-feature"),
                             ("deploy the login feature to staging", "build-feature")):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(intent, result["intent"])
                self.assertEqual("deploy", result["stages"][-1])

    def test_run_the_tests_after_work_is_a_stage_of_that_work(self) -> None:
        # R4
        for text, intent in (("add a search bar to the header and run the tests", "build-feature"),
                             ("implement the csv export and run the tests", "build-feature")):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(("recipe", intent), (result["kind"], result["intent"]))
                self.assertEqual("implement", result["stages"][0])
        for text in ("run the tests and make a list of what fails", "rerun the tests", "run the tests"):
            with self.subTest(text=text):
                self.assertEqual(("direct", "run-tests"), (route(text)["kind"], route(text)["label"]))

    def test_the_work_wins_over_its_own_stage_words(self) -> None:
        # R5
        for text in ("implement sso login and get a security review before merging",
                     "implement oauth login with a security review", "add the invoice endpoint, then a security check",
                     "implement the export and review it", "build the settings page and add unit tests"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual("build-feature", result["intent"])
                self.assertEqual("implement", result["stages"][0])

    def test_a_stage_recipe_keeps_its_own_requests(self) -> None:
        for text, intent in (("add unit tests for the new endpoint", "add-tests"),
                             ("add a security review of the upload endpoint", "security-review"),
                             ("write tests for the parser and fix any bugs you find", "add-tests"),
                             ("review my changes and make the requested fixes", "code-review"),
                             ("create integration tests for the payments service", "add-tests")):
            with self.subTest(text=text):
                self.assertEqual(intent, route(text)["intent"])

    def test_one_generic_word_does_not_pull_a_named_skill_into_a_recipe(self) -> None:
        # R10
        for text in ("fix the deployment plan", "review the deployment plan", "add gcp to the deployment plan",
                     "the deployment plan needs updating"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(("named", ["deployment-plan"]), (result["kind"], result["named"]))
                self.assertNotIn("deploy", result["stages"])
        result = route("add error handling to the payments API")
        self.assertEqual(("build-feature", ["error-handling"]), (result["intent"], result["forced"]))

    def test_specialist_vocabulary(self) -> None:
        # R11 (dev-sourced vocabulary)
        for text, intent in (("add a column to the users table", "data-ml"),
                             ("roll back the last release", "ops-reliability"),
                             ("the error rate spiked after the release", "ops-reliability")):
            with self.subTest(text=text):
                self.assertEqual(intent, route(text)["intent"])


class ReviewDecisionRoutes(unittest.TestCase):
    def test_a_tie_between_two_specialist_recipes_is_shown(self) -> None:
        # R12: the tie order still decides; the runner-up is named on the Request line.
        result = route("fix the n+1 queries on the orders list")
        self.assertEqual((result["intent"], result["ambiguous_with"]), ("performance", "fix-bug"))
        chain = cr.plan_chain(WS["src"], result)
        self.assertEqual(chain["ambiguous_with"], "fix-bug")
        self.assertTrue(cr._request_line(chain).endswith("; also matched: fix-bug"), cr._request_line(chain))
        for text in ("fix: checkout returns 500", "build the csv export feature"):
            with self.subTest(text=text):
                self.assertEqual(route(text)["ambiguous_with"], "")
                self.assertNotIn("also matched", cr._request_line(cr.plan_chain(WS["src"], route(text))))

    def test_a_greeting_in_an_empty_folder_gets_the_menu(self) -> None:
        # R17: an empty folder plans a product only from an idea of two words or more.
        for text in ("hi", "hello there", "thanks!", "hey, good morning", "yo", "chatbot", "deploy mat karo"):
            with self.subTest(text=text):
                self.assertEqual(route(text, "empty")["kind"], "menu")
        for text in ("a todo app", "habit tracker for nurses", "hi, a habit tracker for nurses"):
            with self.subTest(text=text):
                self.assertEqual(route(text, "empty")["intent"], "plan-product")

    def test_hindi_negations_next_to_a_ship_verb_skip_deploy(self) -> None:
        # R20: adjacent only - 'kar do na' asks for the deploy, 'na ho to' is a condition.
        for text in ("deploy mat karo", "mat deploy karo", "ship nahi karna", "deploy nahin", "deploy na karo",
                     "add a search bar and deploy mat karna"):
            with self.subTest(text=text):
                result = route(text)
                self.assertFalse(result["modifiers"]["ship_requested"])
                self.assertTrue(result["skipped"]["deploy"].startswith("user: "), result["skipped"])
                self.assertNotEqual(result["intent"], "deploy")
        for text in ("deploy kar do na", "test pass na ho to deploy karo"):
            with self.subTest(text=text):
                self.assertTrue(route(text)["modifiers"]["ship_requested"])


class ReviewDecisionState(_StateCase):
    def test_a_complete_chain_proposes_no_next_environment(self) -> None:
        # DOC-23
        ws = self.workspace({"src/app.py": SMALL, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.custom(ws, ["test", "deploy"], modifiers={"ship_requested": True})
        self.assertTrue(any(line.startswith("- Deploy target:") for line in cr.manifest_block(ws, chain)))
        chain["skipped"] = {"deploy": "user: not today"}
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        self.assertTrue(cr.status(ws, chain)["complete"])
        self.assertFalse(any(line.startswith("- Deploy target:") for line in cr.manifest_block(ws, chain)))

    def test_an_open_review_says_what_closes_it(self) -> None:
        # DOC-11 / DOC-17: the reason names the closing condition, and which last lines count.
        ws = self.workspace({"src/app.py": SMALL})
        chain = self.custom(ws, ["review", "security"])
        self.assertIn("a fresh-context review writes", _item(cr.status(ws, chain), "review")["reason"])
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove with comments\n")
        reason = _item(cr.status(ws, chain), "review")["reason"]
        self.assertTrue(reason.startswith(f"{cr.CODE_REVIEW} ends in a last line that is Approve, Warning or Block"), reason)
        self.assertIn("'Approve with comments' or 'LGTM' is not a verdict", reason)
        self.assertNotYet(cr.verify_stage(ws, "review", chain=chain), "outside any code fence")
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nVerdict: Approve\n")
        self.assertTrue(cr.verify_stage(ws, "review", chain=chain)["ok"])
        self.assertIn("a security review writes", _item(cr.status(ws, chain), "security")["reason"])
        _write(ws, cr.SECURITY_REVIEW, "# Security\n\nLGTM\n")
        self.assertIn("ends in a last line that is Approve", _item(cr.status(ws, chain), "security")["reason"])


class PipelineOrderAndNames(unittest.TestCase):
    def test_checks_typed_after_deploy_run_before_it(self) -> None:
        # SAF-03
        for text in ("implement -> deploy -> test", "build -> ship -> review", "develop -> deploy -> QE"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(["implement", "test", "review", "deploy-prep", "deploy"], result["stages"])
                self.assertTrue(any("run before deploy" in note for note in result["ignored"]), result["ignored"])
        self.assertEqual(["deploy-prep", "deploy", "implement", "test", "review"], route("deploy -> implement")["stages"])

    def test_no_deploy_at_the_end_of_a_pipeline(self) -> None:
        # SAF-07
        ws = WS["src"]
        for text in ("implement -> test -> review -> no deploy", "implement -> test -> review -> don't deploy"):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(["implement", "test", "review"], result["stages"])
                self.assertEqual((False, False), (result["modifiers"]["ship_requested"],
                                                  result["modifiers"]["commit_requested"]))
                self.assertIn("deploy", result["skipped"])
                chain = cr.plan_chain(ws, result)
                self.assertNotIn("commit", [s for stage in chain["stages"] for s in stage.get("skills", [])])

    def test_the_users_stage_words(self) -> None:
        # R6
        self.assertEqual(BUILD_CHAIN, route("dev -> QE -> security -> deploy prep -> deploy")["stages"])
        self.assertIn("security", route("build -> QA -> sec review -> release prep -> deploy")["stages"])
        result = route("build -> QA -> frobnicate -> deploy")
        self.assertEqual(["'frobnicate': not a stage"], result["ignored"])
        self.assertEqual([], route(USER_SENTENCE)["ignored"])

    def test_a_recipe_name_typed_as_shown_in_the_menu(self) -> None:
        # R14
        for text, intent in (("fix-bug", "fix-bug"), ("code-review", "code-review"), ("fix bug", "fix-bug"),
                             ("data-ml", "data-ml"), ("refactor", "refactor")):
            with self.subTest(text=text):
                result = route(text)
                self.assertEqual(("recipe", intent, 7), (result["kind"], result["intent"], result["rule"]))

    def test_a_mangled_path_with_no_command_stays_as_typed(self) -> None:
        # R13
        typed = "C:/Users/me/app.py breaks the ci/cd pipeline, fix it"
        self.assertEqual(typed, cr.normalize_text(typed)[0])
        result = route("C:/Program Files/Git/loop-engine fix the login redirect loop", "planned")
        self.assertEqual("/loop-engine fix the login redirect loop", result["original"])
        self.assertEqual("fix-bug", result["intent"])


class ReviewFixBlocks(_StateCase):
    def test_a_ship_word_without_a_deploy_stage_says_so(self) -> None:
        # R9
        ws = self.workspace({"src/app.py": SMALL})
        block = cr.manifest_block(ws, {"chain": self.chain(ws, "review my changes and ship them")})
        line = next(line for line in block if line.startswith("- Request:"))
        self.assertNotIn("ship requested", line)
        self.assertIn("; ship asked - code-review has no deploy stage, run /deploy after", line)

    def test_an_excluded_environment_is_shown_and_never_proposed(self) -> None:
        # R15
        ws = self.workspace({"src/app.py": SMALL, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        for text in ("don't deploy to prod, deploy to staging instead", "deploy to staging, but don't deploy to prod"):
            with self.subTest(text=text):
                block = cr.manifest_block(ws, {"chain": self.chain(ws, text)})
                self.assertIn("- Deploy target: AWS; proposed env: staging; never prod (the request excluded it). "
                              "Prod only when you name it.", block)

    def test_the_menu_says_how_to_answer(self) -> None:
        # R14
        ws = self.workspace({"src/app.py": SMALL})
        block = cr.manifest_block(ws, cr.session_chain(ws, text="asdf qwerty", previous=None))
        self.assertIn("- Reply with a recipe name as shown (e.g. fix-bug), or describe the work in other words.", block)


if __name__ == "__main__":
    unittest.main()
