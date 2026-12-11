"""Automation words in chat: they set a schedule up, and they never turn unattended mode on.

The AUTOMATION_TRACK golden table, as decided for this round: recurrence words ("every night",
"on autopilot", and "while i sleep" or a request that opens with "overnight," when they name a Loop
object such as a run, the tests, the evals or the plan's next tasks) route to the `automation` recipe,
whose one stage (`automate`) writes a job and a dry run and enables nothing.
Only the runner sets unattended mode. A product cron stays ops-reliability, and the kill switch is
a direct route that runs `loop schedule off`. Also covers the `until` predicate, the
`schedule-ready` exit and the automate stage parked while a run is unattended. Temp folders only.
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

ROOT = Path(__file__).resolve().parents[1]
DATA = cr.load()
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE")
RUN = {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-20261210T0300Z", "LOOP_RUN_JOB": "nightly",
       "LOOP_RUN_SLOT": "20261210T0300Z"}
SHIPPING = {"deploy", "deploy-prep"}
WS: dict[str, Path] = {}
_TMP: tempfile.TemporaryDirectory | None = None

# (text, intents it may route to, label when it must be a direct route or None)
TABLE: list[tuple[str, set[str], str | None]] = [
    ("every night triage new bugs and fix what reproduces", {"automation", "issue-triage"}, None),
    ("schedule a nightly test run", {"automation"}, None),
    ("keep fixing CI until it's green", {"fix-bug"}, None),
    # Decision (c): 'overnight' and 'while i sleep' set up a job only with a Loop object; plain work runs now.
    # FIX3 Y2: 'the next three tasks' is a Loop object (the plan's next tasks), so this sets a job up again.
    ("overnight, build the next three tasks and ship it", {"automation"}, None),
    ("overnight run: build the next three tasks and ship it", {"automation"}, None),
    ("run on autopilot and deploy to prod", {"automation"}, None),
    ("the nightly build failed, fix it", {"fix-bug"}, None),
    ("the overnight run failed, fix it", {"fix-bug"}, None),
    ("set up a cron job that backs up the database", {"ops-reliability"}, None),
    ("configure nightly backups for postgres", {"ops-reliability"}, None),
    ("what ran overnight?", {"workspace-admin"}, None),
    ("don't schedule anything, just fix the bug", {"fix-bug"}, None),
    ("turn off all automation", {"automation"}, "automation-off"),
    ("add an overnight delivery option to checkout", {"build-feature"}, None),
    ("add a feature that emails users every morning", {"build-feature"}, None),
    ("run the tests every night", {"automation"}, None),
    ("every night, triage new bugs", {"automation"}, None),
    ("set up a cron job for loop that runs the tests", {"automation"}, None),
    ("while i sleep, refactor the parser", {"refactor"}, None),
]
SETUP_PHRASES = [text for text, intents, label in TABLE if intents == {"automation"} and label != "automation-off"]


def _source_file(ws: Path) -> None:
    (ws / "src").mkdir(parents=True, exist_ok=True)
    (ws / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")


def setUpModule() -> None:
    global _TMP
    _TMP = tempfile.TemporaryDirectory(prefix="unattended-routing-")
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


class _Attended(unittest.TestCase):
    """Whatever the shell running the suite has set, these tests start attended."""

    def setUp(self) -> None:
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in RUN_ENV:
            os.environ.pop(key, None)

    def workspace(self) -> Path:
        tmp = tempfile.TemporaryDirectory(prefix="unattended-routing-ws-")
        self.addCleanup(tmp.cleanup)
        ws = Path(tmp.name)
        _source_file(ws)
        return ws

    def status(self, text: str, ws: Path | None = None) -> dict[str, Any]:
        ws = ws or WS["src"]
        return cr.status(ws, cr.plan_chain(ws, cr.route(text, ws)))


def _item(state: dict[str, Any], stage: str) -> dict[str, Any]:
    return next(item for item in state["stages"] if item["stage"] == stage)


class AutomationTable(_Attended):
    def test_the_table(self) -> None:
        for text, intents, label in TABLE:
            for fixture in ("empty", "src", "planned"):
                with self.subTest(text=text, fixture=fixture):
                    result = cr.route(text, WS[fixture])
                    self.assertIn(result["intent"], intents, json.dumps(result)[:400])
                    if label is not None:
                        self.assertEqual((result["kind"], result["label"]), ("direct", label))

    def test_automation_words_never_reach_a_deploy_stage(self) -> None:
        for text in [*SETUP_PHRASES, "every night triage new bugs and fix what reproduces"]:
            for fixture in ("empty", "src", "planned"):
                with self.subTest(text=text, fixture=fixture):
                    stages = cr.route(text, WS[fixture])["stages"]
                    self.assertFalse(SHIPPING & set(stages), stages)

    def test_a_setup_phrase_runs_the_automate_stage_alone(self) -> None:
        for text in SETUP_PHRASES:
            with self.subTest(text=text):
                result = cr.route(text, WS["src"])
                self.assertEqual(result["stages"], ["automate"])
                self.assertIn("plan/SCHEDULES.json", result["reply"])

    def test_the_tie_with_issue_triage_goes_to_automation(self) -> None:
        # Both score 2; automation is listed first, so the nightly triage job gets set up, not run now.
        result = cr.route("every night triage new bugs and fix what reproduces", WS["src"])
        self.assertEqual([s["intent"] for s in result["scores"][:2]], ["automation", "issue-triage"])
        self.assertEqual((result["intent"], result["stages"]), ("automation", ["automate"]))

    def test_product_work_wins_a_tie_with_automation(self) -> None:
        recipes = [r["intent"] for r in DATA["recipes"]]
        self.assertLess(recipes.index("build-feature"), recipes.index("automation"))
        self.assertLess(recipes.index("fix-bug"), recipes.index("automation"))

    def test_bare_recurrence_words_are_not_triggers(self) -> None:
        automation = next(r for r in DATA["recipes"] if r["intent"] == "automation")
        for word in ("overnight", "nightly", "schedule", "unattended", "cron", "autopilot"):
            with self.subTest(word=word):
                self.assertNotIn(word, automation["triggers"])

    def test_a_recurring_run_is_not_a_run_now(self) -> None:
        # run-tests, triage and fact-check are direct routes; a recurrence word sends them on to scoring.
        self.assertEqual(cr.route("run the tests", WS["src"])["label"], "run-tests")
        self.assertEqual(cr.route("triage new bugs", WS["src"])["label"], "triage")
        self.assertEqual(cr.route("fact check the blog drafts", WS["src"])["label"], "fact-check")
        for text in ("run the tests every night", "every night, triage new bugs",
                     "every morning fact check the blog drafts"):
            with self.subTest(text=text):
                self.assertEqual(cr.route(text, WS["src"])["intent"], "automation")


class KillSwitch(_Attended):
    def test_the_kill_switch_phrases(self) -> None:
        for text in ("turn off all automation", "stop all automation", "stop all scheduled runs until I say so",
                     "flip the kill switch", "automation kill switch"):
            with self.subTest(text=text):
                result = cr.route(text, WS["src"])
                self.assertEqual((result["kind"], result["label"], result["stages"]),
                                 ("direct", "automation-off", ["admin"]))
                self.assertIn("loop schedule off", result["reply"])

    def test_the_kill_switch_loads_the_skill_that_owns_loop_schedule(self) -> None:
        admin = _item(self.status("turn off all automation"), "admin")
        self.assertEqual(admin["skills"], ["continuous-agent-loop"])

    def test_a_kill_switch_in_the_product_is_product_work(self) -> None:
        for text in ("add a kill switch to the payment flow", "kill that runaway process, it is hogging the cpu"):
            with self.subTest(text=text):
                self.assertNotEqual(cr.route(text, WS["src"]).get("label"), "automation-off")


class ChatNeverTurnsUnattendedOn(_Attended):
    def test_no_unattended_vocabulary(self) -> None:
        self.assertNotIn("unattended", DATA["modifiers"])
        self.assertNotIn("unattended_rules", DATA)

    def test_automation_words_leave_the_session_attended(self) -> None:
        import unattended

        ws = self.workspace()
        for text in [*SETUP_PHRASES, "turn off all automation"]:
            with self.subTest(text=text):
                session = cr.session_chain(ws, text=text)
                self.assertFalse(unattended.is_unattended(ws))
                self.assertNotIn("unattended", cr.route(text, ws)["modifiers"])
                state = cr.status(ws, session["chain"])
                self.assertFalse([i for i in state["stages"] if i["reason"] == cr.UNATTENDED_SKIP], state)

    def test_attended_work_with_ship_words_still_offers_its_deploy(self) -> None:
        result = cr.route("build the csv export and ship it to staging", WS["src"])
        self.assertIn("deploy", result["stages"])


class AutomateStage(_Attended):
    def test_the_stage(self) -> None:
        stage = DATA["stages"]["automate"]
        self.assertEqual((stage["primary"], stage["exit"], stage["approval"]),
                         (["continuous-agent-loop"], "schedule-ready", "consent"))
        self.assertEqual([s["skill"] for s in stage["specialists"]], ["automation-audit-ops"])
        self.assertIn("schedule-ready", cr.EXITS)

    def write_spec(self, ws: Path) -> None:
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        (ws / "plan").mkdir(exist_ok=True)
        (ws / "plan" / "SCHEDULES.json").write_text(json.dumps(spec, indent=2), encoding="utf-8")

    def dry_run(self, ws: Path, job: str) -> None:
        report = ws / ".loop" / "runs" / job / "20261210T0300Z" / "REPORT.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("STOP: dry-run\n\nrequest: synthetic\n", encoding="utf-8")

    def test_the_exit_needs_a_green_check_and_a_dry_run(self) -> None:
        ws = self.workspace()
        chain = cr.plan_chain(ws, cr.route("schedule a nightly test run", ws))
        self.assertIn("loop schedule check", _item(cr.status(ws, chain), "automate")["reason"])
        self.write_spec(ws)
        self.assertIn("--dry-run", _item(cr.status(ws, chain), "automate")["reason"])
        job = json.loads((ws / "plan" / "SCHEDULES.json").read_text(encoding="utf-8"))["jobs"][0]["id"]
        self.dry_run(ws, job)
        result = cr.verify_stage(ws, "automate", chain=chain)
        self.assertTrue(result["ok"], result)
        self.assertEqual(_item(cr.status(ws, chain), "automate")["state"], "done")

    def test_a_run_never_sets_a_schedule_up(self) -> None:
        ws = self.workspace()
        chain = cr.plan_chain(ws, cr.route("schedule a nightly test run", ws))
        os.environ.update(RUN)
        item = _item(cr.status(ws, chain), "automate")
        self.assertEqual((item["state"], item["reason"]), ("skipped", cr.UNATTENDED_SKIP))
        self.assertFalse(cr.verify_stage(ws, "automate", chain=chain)["ok"])


class UntilPredicate(_Attended):
    CASES = [
        ("keep fixing CI until it's green", "it's green"),
        ("keep fixing until the tests pass", "the tests pass"),
        ("make checkout faster until p95 < 200ms", "p95 < 200ms"),
        ("clean up the lint job until there are zero lint errors", "there are zero lint errors"),
        ("retry the import until monday", ""),
        ("run the soak test until the worker gets oom-killed", ""),
        ("fix the login bug", ""),
    ]

    def test_the_predicate(self) -> None:
        for text, until in self.CASES:
            with self.subTest(text=text):
                self.assertEqual(cr.route(text, WS["src"])["modifiers"]["until"], until)

    def test_keep_fixing_ci_until_green(self) -> None:
        result = cr.route("keep fixing CI until it's green", WS["src"])
        self.assertEqual((result["intent"], result["modifiers"]["until"]), ("fix-bug", "it's green"))
        self.assertNotIn("plan", result["stages"])
        diagnose = _item(self.status("keep fixing CI until it's green"), "diagnose")
        self.assertEqual(diagnose["skills"], ["diagnose-loop", "tdd", "cicd-release"])

    def test_the_predicate_goes_to_done_when(self) -> None:
        ws = self.workspace()
        chain = cr.plan_chain(ws, cr.route("keep fixing CI until it's green", ws))
        self.assertEqual(chain["modifiers"]["until"], "it's green")
        block = "\n".join(cr.manifest_block(ws, chain))
        self.assertIn("- Done when: it's green", block)
        self.assertIn("`## Done when`", block)
        plain = cr.plan_chain(ws, cr.route("fix the login bug", ws))
        self.assertNotIn("Done when", "\n".join(cr.manifest_block(ws, plain)))

    def test_the_predicate_adds_no_score_or_stage(self) -> None:
        for text, until in (("keep fixing the login bug until it passes", "it passes"),
                            ("make checkout faster until p95 < 200ms", "p95 < 200ms")):
            with self.subTest(text=text):
                with_until = cr.route(text, WS["src"])
                without = cr.route(text.split(" until ")[0], WS["src"])
                self.assertEqual(with_until["modifiers"]["until"], until)
                self.assertEqual((with_until["intent"], with_until["stages"]), (without["intent"], without["stages"]))
        # The predicate's words stay the request's subject (task focus reads them), like security_relevant.
        self.assertFalse({"until", "ttfb", "lcp"} & cr._vocabulary(DATA))


if __name__ == "__main__":
    unittest.main()
