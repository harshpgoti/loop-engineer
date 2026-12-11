"""Part B review fixes in the router: route words, unattended deploys, job recipes and the mode line.

Each class names the review item it pins. Routing rows compare against what the router gave
before Part B added the trigger (HEAD), unless the item asks for a new route. Synthetic
workspaces in temp folders only; nothing is written to the real workspace.
"""
from __future__ import annotations

import copy
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router as cr  # noqa: E402
import pending_writes as pw  # noqa: E402
from test_chain_router import RELEASABLE, SMALL, _item, _write  # noqa: E402
from test_unattended_safety import ACT_ID, RUN, _Case, _deploy_rows  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DATA = cr.load()
WS: dict[str, Path] = {}
_TMP: tempfile.TemporaryDirectory | None = None
RUN_KEYS = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")


def setUpModule() -> None:
    global _TMP
    _TMP = tempfile.TemporaryDirectory(prefix="partb-router-")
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
        (WS[name] / "src" / "app.py").write_text(SMALL, encoding="utf-8")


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

    def loaded(self, fixture: str, text: str) -> dict[str, list[str]]:
        ws = WS[fixture]
        state = cr.status(ws, cr.plan_chain(ws, cr.route(text, ws)))
        return {item["stage"]: [*item["skills"], *item.get("overflow", [])] for item in state["stages"]}


class SubjectWords(_Attended):
    """K2: nouns carried by route phrases stay subject words, so plan mode finds no task for them."""

    TEXT = "build the reports page, test it, review it, then deploy to staging"

    def test_route_phrase_nouns_are_not_router_words(self) -> None:
        vocabulary = cr._vocabulary(DATA)
        for word in ("report", "reports", "issue", "issues", "ticket", "meeting", "design", "daily", "weekly",
                     "morning", "claims", "facts", "prompt", "automation"):
            with self.subTest(word=word):
                self.assertNotIn(word, vocabulary)
        # 'triage' and 'verify' came in with new route phrases; like at HEAD they stay subject words (fix round 2).
        self.assertLessEqual({"review", "deploy", "build", "fix", "test"}, vocabulary)

    def test_corpus_134_is_uncovered_and_loads_feature_new(self) -> None:
        ws = WS["planned"]
        chain = cr.plan_chain(ws, cr.route(self.TEXT, ws))
        self.assertEqual((chain["mode"], chain["focus_tasks"]), ("plan", []))
        implement = _item(cr.status(ws, chain), "implement")["skills"]
        self.assertIn("feature-new", implement)
        self.assertNotIn("feature-workflow", implement)


class ReframeWords(_Attended):
    """K3: 'what is this called' asks for a name only as its own question."""

    def test_where_it_is_called_from_loads_no_reframe(self) -> None:
        for text in ("what is this called from in the router?", "what is this called in our codebase?"):
            with self.subTest(text=text):
                self.assertNotIn("reframe", [s for skills in self.loaded("src", text).values() for s in skills])

    def test_naming_question_still_loads_reframe(self) -> None:
        self.assertIn("reframe", self.loaded("empty", "what is this called? I sync offline edits between phones")["answer"])

    def test_library_signals_agree(self) -> None:
        from skill_triggers import hits, load

        signals = load(ROOT)["library"]["reframe"]["signals"]
        self.assertEqual(hits(signals, "what is this called from in the router?"), [])
        self.assertTrue(hits(signals, "what is this called? i sync offline edits"))


class Recurrence(_Attended):
    """K4 and F-A: a recurrence phrase schedules a run only with something a run does, outside a
    question and a bug report; a product request with one is product work."""

    def test_product_requests_with_a_recurrence_phrase_build_a_feature(self) -> None:
        self.assertRoutes([
            ("src", "send a digest email to users every week", "build-feature"),
            ("planned", "send a digest email to users every week", "build-feature"),
            ("src", "add a reminder that texts patients every morning", "build-feature"),
            ("src", "build a weekly report page that admins see every week", "frontend"),
            ("src", "build a scheduler that lets users schedule a run of their reports", "build-feature"),
            ("src", "run unattended installs of the agent on customer machines", "agent-product"),
            ("src", "add an on autopilot toggle for the thermostat", "frontend"),
            ("src", "add a 'schedule a nightly' option to the export dialog", "build-feature"),
        ])

    def test_bug_reports_and_questions_keep_their_routes(self) -> None:
        self.assertRoutes([
            ("src", "the tests fail every night, fix them", "fix-bug"),
            ("src", "users get logged out every morning, fix it", "fix-bug"),
            ("src", "every monday the invoice export is wrong, fix it", "fix-bug"),
            ("src", "make the nightly etl job faster, it runs every night", "performance"),
            ("src", "our signups drop every monday, research why", "research"),
            ("src", "why does the build fail every night?", "research"),
            ("src", "why does the cache clear every monday?", "research"),
            ("src", "what runs every morning in this codebase?", "research"),
            ("src", "the app slows down every night around 2am", "menu"),
        ])

    def test_a_run_s_object_still_schedules(self) -> None:
        self.assertRoutes([
            ("src", "run the tests every night", "automation"),
            ("src", "every night, triage new bugs", "automation"),
            ("src", "every weekday morning, summarise the overnight runs into STATUS.md", "automation"),
            ("src", "every morning fact check the blog drafts", "automation"),
            ("src", "create a nightly run of the evals", "automation"),
            ("src", "schedule a nightly test run", "automation"),
            # A setup phrase with no work verb before it holds alone.
            ("src", "schedule a weekly sync at 2am", "automation"),
            ("src", "schedule a nightly at 2am", "automation"),
        ])


class KillSwitch(_Attended):
    """F-C and F-D: the kill switch is Loop's own automation, asked for, not asked about."""

    def test_questions_negations_and_product_switches_are_not_the_kill_switch(self) -> None:
        for text in ("how do i turn off all automation?", "is the automation kill switch on?",
                     "can you explain the automation kill switch?", "should we turn off automation before the release?",
                     "what happens if i flip the kill switch?", "don't turn off all automation",
                     "never turn off automation", "flip the kill switch on the new checkout feature flag",
                     "turn on the kill switch for the recommendations model", "stop all automation emails to churned users",
                     "turn off automation for the marketing campaign", "disable all automation rules in the crm sync feature"):
            with self.subTest(text=text):
                self.assertNotEqual(_target(cr.route(text, WS["src"])), "automation-off")

    def test_every_wording_of_off_reaches_the_kill_switch(self) -> None:
        for text in ("loop schedule off", "run loop schedule off", "turn automation off", "disable automation",
                     "pause all scheduled runs", "stop the nightly runs", "cancel all scheduled jobs"):
            with self.subTest(text=text):
                self.assertEqual(_target(cr.route(text, WS["src"])), "automation-off")


class DirectRoutes(_Attended):
    """F-F, F-G, F-B and F-H: direct phrases give way to work, bug reports and questions."""

    def test_triage(self) -> None:
        self.assertRoutes([
            ("src", "build a page where support agents triage incoming tickets", "frontend"),
            ("src", "build a screen where nurses triage incoming patient reports", "frontend"),
            ("src", "the triage screen crashes when nurses triage new reports", "fix-bug"),
            ("src", "how should we triage new bugs?", "research"),
            ("src", "can you triage these issues for me?", "triage"),
            ("src", "triage this bug report: the app crashes on login", "triage"),
        ])

    def test_fact_check(self) -> None:
        self.assertRoutes([
            ("src", "check the claims endpoint, it returns 500", "fix-bug"),
            ("src", "verify the claims export after the migration", "data-ml"),
            ("src", "the fact check button crashes on save", "fix-bug"),
            ("src", "check the facts table schema before the migration", "data-ml"),
            ("src", "verify the facts api handles pagination", "build-feature"),
            ("src", "review my pr and check the claims in the changelog", "code-review"),
            ("src", "how do we fact check claims in the editor feature?", "research"),
            ("planned", "is this generated summary hallucinating? check the claims one by one", "fact-check"),
        ])

    def test_overnight(self) -> None:
        self.assertRoutes([
            ("src", "Overnight: CI went red on main, please fix it", "fix-bug"),
            ("src", "overnight, the importer crashed with a 500 - debug it", "fix-bug"),
            ("src", "Overnight, users reported the login page is broken", "fix-bug"),
            ("src", "the export ran overnight and corrupted the data, fix it", "fix-bug"),
            ("src", "the importer ran overnight and timed out, debug it", "fix-bug"),
            ("src", "build an overnight report for finance", "build-feature"),
            ("src", "what ran overnight?", "workspace-admin"),
            # Decision (c): 'overnight,' sets up a job only with a Loop object (a run, the tests, the evals,
            # and since FIX3 Y2 the plan's next tasks).
            ("src", "overnight, build the next three tasks and ship it", "automation"),
        ])

    def test_meeting_notes(self) -> None:
        self.assertRoutes([
            ("planned", "the meeting notes export is broken", "fix-bug"),
            ("planned", "the call notes page crashes when it loads", "fix-bug"),
            ("planned", "the meeting notes page throws a 500, fix it", "fix-bug"),
            ("planned", "from our call, the login bug is back, fix it", "fix-bug"),
            ("planned", "summarize the meeting notes for the team", "menu"),
            ("planned", "here are my meeting notes from the investor call", "revise"),
        ])


class Negation(_Attended):
    """F-E: a negated fix, recurrence, autopilot or fact-check word is read by nothing."""

    def test_negated_words_route_nowhere(self) -> None:
        self.assertRoutes([
            ("src", "triage these issues but don't fix anything", "triage"),
            ("src", "triage the new issues, no fixes yet", "triage"),
            ("src", "triage incoming tickets without fixing anything", "triage"),
            ("src", "no need to run it every night, just run the tests once", "run-tests"),
            ("src", "don't put it on autopilot, triage these issues", "triage"),
            ("src", "don't fact check this, just write the launch docs", "docs"),
        ])

    def test_a_masked_word_records_no_skip(self) -> None:
        routed = cr.route("triage these issues but don't fix anything", WS["src"])
        self.assertEqual((routed["skipped"], routed["ignored"]), ({}, []))


class ImportedTriggers(_Attended):
    """F-I: the imported impact, prompt and arena triggers give way to domain words."""

    def test_domain_words_keep_their_routes(self) -> None:
        self.assertRoutes([
            ("src", "what is the impact of this change on latency?", "research"),
            ("src", "what could this break in production if we raise the timeout", "research"),
            ("src", "analyze the downstream impact of the pricing change on revenue", "menu"),
            ("src", "sharpen this prompt for the support agent", "agent-product"),
            ("src", "sharpen this prompt in the onboarding email generator", "onboarding"),
            ("src", "we need a design spike for the search page", "frontend"),
            ("src", "prototype both the ios and android onboarding", "onboarding"),
            ("src", "best of n sampling for the llm judge", "menu"),
        ])

    def test_the_imported_routes_still_hold(self) -> None:
        self.assertRoutes([
            ("src", "what could this change break", "code-review"),
            ("src", "throw it in the arena", "plan-product"),
            ("src", "prototype both layouts and compare", "plan-product"),
        ])


class UntilScoresNothing(_Attended):
    """F-N: the done predicate, and an 'and no errors' joined to it, scores nothing."""

    def test_the_route_is_the_one_without_the_predicate(self) -> None:
        for text, until in (("simplify the billing module until there are zero warnings and no errors",
                             "there are zero warnings and no errors"),
                            ("update the docs until there are no broken links errors", "there are no broken links errors"),
                            ("refactor the parser until there are zero errors", "there are zero errors")):
            with self.subTest(text=text):
                bare = text.split(" until ", 1)[0]
                routed = cr.route(text, WS["src"])
                self.assertEqual(_target(routed), _target(cr.route(bare, WS["src"])))
                self.assertEqual(routed["modifiers"]["until"], until)


class DirectNames(_Attended):
    """F-Q: a chain from the meeting-notes route hashes that target, not the first one shown as revise."""

    def test_recipe_hash_follows_the_target_the_chain_came_from(self) -> None:
        ws = WS["planned"]
        routed = cr.route("here are my meeting notes from the investor call", ws)
        self.assertEqual((routed["label"], routed["direct"]), ("revise", "revise-notes"))
        chain = cr.plan_chain(ws, routed)
        self.assertEqual(chain["direct"], "revise-notes")
        before = cr.recipe_hash(chain, DATA)
        first = copy.deepcopy(DATA)
        next(t for t in first["direct"] if t["name"] == "revise")["reply"] = "changed"
        self.assertEqual(cr.recipe_hash(chain, first), before)
        notes = copy.deepcopy(DATA)
        next(t for t in notes["direct"] if t["name"] == "revise-notes")["reply"] = "changed"
        self.assertNotEqual(cr.recipe_hash(chain, notes), before)

    def test_direct_names_are_unique(self) -> None:
        names = [t["name"] for t in DATA["direct"]]
        self.assertEqual(len(names), len(set(names)))


class ForcedDeployUnattended(_Case):
    """F-O: a never_skip review with a forced /deploy still runs unattended, without the deploy skill."""

    TEXT = "/code-reviewer /deploy review my changes"

    def test_routed_unattended(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        self.unattended()
        chain = cr.plan_chain(ws, cr.route(self.TEXT, ws))
        review = _item(cr.status(ws, chain), "review")
        self.assertNotEqual(review["state"], "skipped")
        self.assertIn("code-reviewer", review["skills"])
        self.assertNotIn("deploy", review["skills"] + review["overflow"])

    def test_frozen_attended_then_run_unattended(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        chain = cr.plan_chain(ws, cr.route(self.TEXT, ws))
        self.assertIn("deploy", next(s for s in chain["stages"] if s["stage"] == "review").get("forced", []))
        self.unattended()
        review = _item(cr.status(ws, chain), "review")
        self.assertNotEqual((review["state"], review["reason"]), ("skipped", cr.UNATTENDED_SKIP))
        self.assertNotIn("deploy", review["skills"] + review["overflow"])


class UnattendedDeployPark(_Case):
    """F9, F-L, PB-PEND-2: a run never rejects a person's deploy proposal. PB-PEND-1, F-M: what a run
    leaves is a note, never an unusable deploy approval. PB-PEND-3: nothing is left before the earlier
    stages close or without a deploy target."""

    def ready(self) -> tuple[Path, dict[str, Any]]:
        import cloud_inventory

        ws, chain = self.shipping()
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        return ws, chain

    def test_a_person_s_proposal_survives_a_run_s_deploy(self) -> None:
        ws, chain = self.ready()
        asked = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        self.assertNotYet(asked, "needs the user's approval")
        person = ACT_ID.findall(asked["reason"])[0]
        # The run works its own chain (in a worktree its source differs too): another binding.
        run = self.custom(ws, ["deploy-prep", "deploy"], text="ship it to staging",
                          modifiers={"ship_requested": True, "env_hint": "staging"})
        self.unattended()
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=run)["ok"])
        refused = cr.verify_stage(ws, "deploy", env="staging", chain=run)
        self.assertRefused(refused, "refused in an unattended run")
        status = {record["id"]: record["status"] for record in pw.list_actions(ws)}
        self.assertEqual(status[person], "proposed")
        self.assertEqual([r["id"] for r in pw.list_actions(ws) if r["action"] == "deploy"], [person])
        self.attended()
        pw.approve_action(ws, person)
        self.assertClosed(ws, chain, "deploy", cr.verify_stage(ws, "deploy", env="staging", chain=chain))

    def test_a_run_leaves_a_note_that_approves_nothing(self) -> None:
        ws, chain = self.ready()
        self.unattended()
        refused = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        note = pw.list_actions(ws)[0]
        self.assertIn(note["id"], refused["reason"])
        self.assertEqual((note["action"], note["subject"]), ("other", "deploy staging"))
        self.assertIn(f"loop/auto/{RUN['LOOP_RUN_JOB']}/{RUN['LOOP_RUN_SLOT']}", note["reason"])
        self.attended()
        pw.approve_action(ws, note["id"])
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "needs the user's approval")
        self.assertEqual(_deploy_rows(ws), [])

    def test_nothing_is_left_while_an_earlier_stage_is_open(self) -> None:
        ws, chain = self.shipping()
        self.unattended()
        refused = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        self.assertRefused(refused, "nothing was parked: deploy-prep comes first")
        self.assertEqual(pw.list_actions(ws), [])

    def test_nothing_is_left_without_a_deploy_target(self) -> None:
        ws = self.workspace(dict(RELEASABLE))
        chain = self.custom(ws, ["deploy"], text="ship it to staging",
                            modifiers={"ship_requested": True, "env_hint": "staging"})
        self.unattended()
        self.assertRefused(cr.verify_stage(ws, "deploy", env="staging", chain=chain), "no deploy target for staging")
        self.assertEqual(pw.list_actions(ws), [])


class JobRecipe(_Case):
    """F-K: a scheduled run works its job's recipe, whatever the request's words would score."""

    def jobs(self) -> list[dict[str, Any]]:
        return json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))["jobs"]

    def run_as(self, job: str) -> None:
        os.environ.update({**RUN, "LOOP_RUN_JOB": job})

    def test_each_template_job_routes_to_its_recipe(self) -> None:
        ws = self.workspace({"src/app.py": SMALL, "plan/SCHEDULES.json":
                             (ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8")})
        for job in self.jobs():
            with self.subTest(job=job["id"]):
                self.run_as(job["id"])
                routed = cr.route(job["request"], ws)
                self.assertEqual((routed["kind"], routed["intent"]), ("recipe", job["recipe"]))

    def test_the_main_workspace_spec_counts_inside_a_worktree(self) -> None:
        main = self.workspace({"plan/SCHEDULES.json":
                               (ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8")})
        wt = main / ".loop" / "runs" / "drift-sweep" / "20261210T0300Z" / "wt"
        _write(wt, "src/app.py", SMALL)
        self.run_as("drift-sweep")
        os.environ["LOOP_RUN_HOME"] = str(main)
        self.assertEqual(cr.route("sweep for drift and fix only docs drift", wt)["intent"], "docs")

    def test_the_session_meta_recipe_wins_and_automation_never_pins(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        _write(ws, ".loop/session.json", json.dumps({"mode": "unattended", "run": {"id": "r-1", "job": "x",
                                                                                    "recipe": "docs"}}))
        self.assertEqual(cr.route("fix the login bug", ws)["intent"], "docs")
        _write(ws, ".loop/session.json", json.dumps({"mode": "unattended", "run": {"id": "r-1", "job": "x",
                                                                                    "recipe": "automation"}}))
        self.assertEqual(cr.route("fix the login bug", ws)["intent"], "fix-bug")

    def test_an_unpinned_run_never_routes_to_automation(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        text = "every night, triage new issues labelled loop-auto and fix the ones that reproduce"
        self.assertEqual(cr.route(text, ws)["intent"], "automation")
        self.unattended()
        self.assertEqual(cr.route(text, ws)["intent"], "issue-triage")
        self.assertNotEqual(cr.route("overnight, build the next three tasks", ws).get("label"), "automation")

    def test_attended_routing_ignores_the_job(self) -> None:
        ws = self.workspace({"src/app.py": SMALL, "plan/SCHEDULES.json":
                             (ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8")})
        os.environ["LOOP_RUN_JOB"] = "drift-sweep"
        self.assertEqual(cr.route("fix the login bug", ws)["intent"], "fix-bug")


class ModeLine(unittest.TestCase):
    """RUN-02: the mode line names the run brief's copy of the unattended contract, the path the run's prompt
    names; with no run brief in the workspace, the runtime's own file by an absolute path that exists."""

    def test_the_contract_path_is_the_run_brief_else_absolute_and_exists(self) -> None:
        import scheduled_run
        from session_lifecycle import UNATTENDED_READ, UNATTENDED_SOURCE

        self.assertEqual(UNATTENDED_READ, f"{scheduled_run.RUN_BRIEF}/unattended.md")
        path = Path(UNATTENDED_SOURCE)
        self.assertTrue(path.is_absolute(), UNATTENDED_SOURCE)
        self.assertTrue(path.is_file(), UNATTENDED_SOURCE)
        self.assertEqual(path.resolve(), (ROOT / "skills" / "loop-engine" / "unattended.md").resolve())


if __name__ == "__main__":
    unittest.main()
