"""Unattended safety floor for chains: a run nobody watches never deploys, and a person's yes is recorded.

Covers chain routing while unattended (a stage that needs a person is parked, never
current, offered or verifiable), SAF-06 (`verify stage deploy` waits for
`loop pending approve <id>`, bound to one chain, environment and source), check rule
13, run ids on ledger rows, and the session manifest's mode line. Temp folders only.
"""
from __future__ import annotations

import copy
import json
import os
import re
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
    BIG, DEPLOYMENT_PLAN, RELEASABLE, ROOT, SMALL, _bundle, _item, _ledger, _row, _StateCase, _table_row, _write,
)

RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT")
RUN = {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-20261210T0900Z", "LOOP_RUN_JOB": "nightly",
       "LOOP_RUN_SLOT": "20261210T0900Z"}
ACT_ID = re.compile(r"act-[0-9a-f]{12}")
SHIP = " and ship it to staging"


def _needs_person(stage: dict[str, Any]) -> bool:
    """Read from the frozen stage itself, not from the router's helper under test."""
    loads = [*(stage.get("primary") or []), *(stage.get("forced") or [])]
    return stage.get("approval") is True or stage.get("exit") == "deployed" or "deploy" in loads


def _deploy_rows(ws: Path) -> list[dict[str, Any]]:
    return [row for row in _ledger(ws).values() if row.get("kind") == "stage" and row.get("stage") == "deploy"]


class _Case(_StateCase):
    """Attended unless a test says otherwise, whatever the shell running the suite has set."""

    def setUp(self) -> None:
        super().setUp()
        for key in RUN_ENV:
            os.environ.pop(key, None)

    def unattended(self) -> None:
        os.environ.update(RUN)

    def attended(self) -> None:
        for key in RUN_ENV:
            os.environ.pop(key, None)

    def shipping(self) -> tuple[Path, dict[str, Any]]:
        """A releasable workspace with a staging target and a prepared deploy chain."""
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        chain = self.custom(ws, ["deploy-prep", "deploy"], text="ship it to staging",
                            modifiers={"ship_requested": True, "env_hint": "staging"})
        return ws, chain

    def assertRefused(self, result: dict[str, Any], needle: str) -> None:
        self.assertEqual((result["ok"], result["blocked"], result["evidence_id"]), (False, True, ""), result)
        self.assertIn(needle, result["reason"])


class UnattendedRouting(_Case):
    def requests(self) -> list[str]:
        """Every recipe's own example with ship words, plus a pipeline, a named route and a bare ship."""
        texts = [f"{recipe['example']}{SHIP}" for recipe in cr.load()["recipes"]]
        # S2: a forced /deploy on a stage that does not list it (here review).
        return texts + ["implement -> test -> deploy to staging", f"/cicd-release{SHIP}", "just ship it",
                        "/code-reviewer /deploy review my changes"]

    def test_no_route_that_ships_offers_a_stage_that_needs_a_person(self) -> None:
        # PROPERTY: whatever recipe the words reach, nothing that asks a person is current,
        # offered or verifiable while nobody is watching; it shows as skipped, with the reason.
        ws = self.workspace({**RELEASABLE, "DEPLOYMENT_PLAN.md": DEPLOYMENT_PLAN})
        attended = {text: cr.plan_chain(ws, cr.route(text, ws)) for text in self.requests()}
        asking = [text for text, chain in attended.items() if any(i["approval"] for i in cr.status(ws, chain)["stages"])]
        self.assertGreaterEqual(len(asking), 10, "the property would hold vacuously")
        self.unattended()
        for text in self.requests():
            with self.subTest(text=text):
                chain = cr.plan_chain(ws, cr.route(text, ws))
                state = cr.status(ws, chain)
                parked = {s["stage"] for s in chain["stages"] if _needs_person(s)}
                for item in state["stages"]:
                    if item["stage"] in parked:
                        self.assertEqual((item["state"], item["reason"]), ("skipped", cr.UNATTENDED_SKIP))
                    else:
                        self.assertFalse(item["approval"], item)
                self.assertNotIn(state["current"], parked)
                for stage in sorted(parked):
                    self.assertRefused(cr.verify_stage(ws, stage, env="dev", chain=chain), "unattended run")
                self.assertNotIn("- Deploy target:", "\n".join(cr.manifest_block(ws, chain)))
        self.assertEqual(_ledger(ws), {})

    def test_ship_words_add_no_deploy_tail_to_a_continuation_or_a_named_route(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        fix = {"intent": "fix-bug", "stages": ["diagnose", "test", "review"], "modifiers": {}}
        self.assertEqual(cr.route("ok, ship it", ws, previous=fix)["stages"][-1], "deploy")
        self.assertIn("deploy", cr.route(f"/cicd-release{SHIP}", ws)["stages"])
        self.unattended()
        self.assertEqual(cr.route("ok, ship it", ws, previous=fix)["stages"], ["diagnose", "test", "review"])
        self.assertNotIn("deploy", cr.route(f"/cicd-release{SHIP}", ws)["stages"])
        first = cr.session_chain(ws, text="add tests for the csv parser")["chain"]
        kept = cr.session_chain(ws, text="ship it", previous=first)["chain"]
        self.assertEqual([s["stage"] for s in kept["stages"]], ["cover", "test", "review"])

    def test_a_consent_skill_is_never_picked_unattended(self) -> None:
        ws = self.workspace({"src/app.py": SMALL})
        text = "council: postgres or dynamo, with a second opinion from an external model"
        plan = _item(cr.status(ws, cr.plan_chain(ws, cr.route(text, ws))), "plan")
        self.assertEqual((plan["skills"], plan["approval"]), (["plan-loop", "council", "council-multi-model"], True))
        self.unattended()
        plan = _item(cr.status(ws, cr.plan_chain(ws, cr.route(text, ws))), "plan")
        self.assertEqual((plan["state"], plan["approval"]), ("current", False))
        self.assertNotIn("council-multi-model", plan["skills"] + plan["overflow"])
        review = _item(cr.status(ws, cr.plan_chain(ws, cr.route("fix the login bug", ws))), "review")
        self.assertNotEqual(review["state"], "skipped")  # never_skip stages that only ask for consent still run

    def test_a_session_json_run_counts_without_the_environment(self) -> None:
        ws, chain = self.shipping()
        _write(ws, ".loop/session.json", json.dumps({"mode": "unattended", "run": {"id": "r-7", "job": "weekly"}}))
        self.assertEqual(_item(cr.status(ws, chain), "deploy")["reason"], cr.UNATTENDED_SKIP)
        # PB-PEND-3: the refusal names the run only once the stages before deploy are closed.
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.assertIn("(run r-7)", cr.verify_stage(ws, "deploy", env="staging", chain=chain)["reason"])


class UnattendedDeploy(_Case):
    def test_verify_deploy_unattended_is_refused_and_parked_once(self) -> None:
        import cloud_inventory

        ws, chain = self.shipping()
        self.unattended()
        prep = cr.verify_stage(ws, "deploy-prep", chain=chain)
        self.assertTrue(prep["ok"], prep)
        self.assertEqual(_ledger(ws)[prep["evidence_id"]]["run_id"], RUN["LOOP_RUN_ID"])
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        result = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        self.assertRefused(result, f"refused in an unattended run (run {RUN['LOOP_RUN_ID']})")
        self.assertEqual(_deploy_rows(ws), [])
        actions = pw.list_actions(ws)
        self.assertEqual(len(actions), 1)
        parked = actions[0]
        self.assertIn(parked["id"], result["reason"])
        # PB-PEND-1/F-M: a note for a person (action 'other'), never a deploy approval: the run's chain is not
        # the one a person verifies in, so a deploy record bound to it could never be used, and it would
        # supersede the person's own open deploy proposal for staging (F9).
        self.assertEqual((parked["action"], parked["subject"], parked["status"], parked["run_id"]),
                         ("other", "deploy staging", "proposed", RUN["LOOP_RUN_ID"]))
        self.assertEqual(parked["command"], "loop verify stage deploy --env staging")
        self.assertIn(f"loop/auto/{RUN['LOOP_RUN_JOB']}/{RUN['LOOP_RUN_SLOT']}", parked["reason"])
        self.assertIn("in an attended session", parked["reason"])
        again = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        self.assertEqual(set(ACT_ID.findall(again["reason"])), {parked["id"]})
        self.assertEqual(len(pw.list_actions(ws)), 1)
        with self.assertRaises(pw.PendingError):
            pw.approve_action(ws, parked["id"])
        # A person, later, attended: approving the note deploys nothing; the attended verify asks for its
        # own approval, bound to this chain and source, and that one closes the deploy.
        self.attended()
        pw.approve_action(ws, parked["id"])
        waiting = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        asked = [record for record in pw.list_actions(ws) if record["action"] == "deploy"]
        self.assertEqual(len(asked), 1)
        self.assertNotEqual(asked[0]["id"], parked["id"])
        self.assertNotYet(waiting, f"`loop pending approve {asked[0]['id']}`")
        pw.approve_action(ws, asked[0]["id"])
        self.assertClosed(ws, chain, "deploy", cr.verify_stage(ws, "deploy", env="staging", chain=chain))

    def test_an_unnamed_prod_is_refused_unattended_and_nothing_is_parked(self) -> None:
        ws, chain = self.shipping()
        self.unattended()
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.assertRefused(cr.verify_stage(ws, "deploy", env="production", chain=chain), "prod was not named")
        self.assertEqual(pw.list_actions(ws), [])

    def test_the_manifest_block_shows_deploy_parked_and_no_target(self) -> None:
        ws, chain = self.shipping()
        self.assertIn("- Deploy target:", "\n".join(cr.manifest_block(ws, chain)))
        self.unattended()
        block = cr.manifest_block(ws, chain)
        self.assertIn(cr.UNATTENDED_SKIP, _table_row(block, "deploy"))
        self.assertNotIn("- Deploy target:", "\n".join(block))


class AttendedApproval(_Case):
    """SAF-06: the user's yes is a recorded approval for one chain, environment and source."""

    def ready(self) -> tuple[Path, dict[str, Any]]:
        import cloud_inventory

        ws, chain = self.shipping()
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        cloud_inventory.add(ws, env="staging", provider="aws", service="ecs", resource="api-staging", purpose="api")
        return ws, chain

    def asked(self, ws: Path, chain: dict[str, Any]) -> str:
        result = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        self.assertNotYet(result, "deploy to staging needs the user's approval: ask them, then `loop pending approve act-")
        self.assertIn("it holds for this source only", result["reason"])
        found = ACT_ID.findall(result["reason"])
        self.assertEqual(len(found), 1, result["reason"])
        return found[0]

    def test_deploy_waits_for_the_recorded_yes_then_uses_it_up(self) -> None:
        ws, chain = self.ready()
        first = self.asked(ws, chain)
        self.assertEqual(self.asked(ws, chain), first)
        self.assertEqual(_deploy_rows(ws), [])
        record = pw.list_actions(ws)[0]
        self.assertEqual((record["status"], record["run_id"]), ("proposed", ""))
        pw.approve_action(ws, first)
        done = cr.verify_stage(ws, "deploy", env="staging", chain=chain)
        row = self.assertClosed(ws, chain, "deploy", done)
        self.assertNotIn("run_id", row)
        used = next(a for a in pw.list_actions(ws) if a["id"] == first)
        self.assertEqual((used["status"], used["evidence"][-1]), ("done", done["evidence_id"]))
        self.assertEqual(cr.verify_stage(ws, "deploy", env="staging", chain=chain)["evidence_id"], done["evidence_id"])
        self.assertEqual(len(pw.list_actions(ws)), 1)

    def test_a_source_change_after_the_yes_needs_a_new_one(self) -> None:
        ws, chain = self.ready()
        first = self.asked(ws, chain)
        pw.approve_action(ws, first)
        _write(ws, "src/app.py", BIG)
        # The change brings test and review back in front of deploy; close them for the new source.
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        self.assertTrue(cr.verify_stage(ws, "test", chain=chain)["ok"])
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        self.assertTrue(cr.verify_stage(ws, "review", chain=chain)["ok"])
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        second = self.asked(ws, chain)
        self.assertNotEqual(second, first)
        self.assertEqual(pw.approved_action(ws, action="deploy", subject="staging",
                                            binding=pw.action_binding(chain["id"], "staging", cr._fingerprint(ws))),
                         None)
        self.assertEqual(_deploy_rows(ws), [])

    def test_a_done_deploy_does_not_cover_a_new_source(self) -> None:
        # S1: the done-record fallback counts only for the same binding; a later source needs a new yes.
        ws, chain = self.ready()
        pw.approve_action(ws, self.asked(ws, chain))
        self.assertClosed(ws, chain, "deploy", cr.verify_stage(ws, "deploy", env="staging", chain=chain))
        _write(ws, "src/app.py", BIG)
        _row(ws, "test", fingerprint=cr._fingerprint(ws))
        self.assertTrue(cr.verify_stage(ws, "test", chain=chain)["ok"])
        _bundle(ws, chain)
        _write(ws, cr.CODE_REVIEW, "# Review\n\nApprove\n")
        self.assertTrue(cr.verify_stage(ws, "review", chain=chain)["ok"])
        self.assertTrue(cr.verify_stage(ws, "deploy-prep", chain=chain)["ok"])
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="staging", chain=chain),
                          "deploy to staging needs the user's approval")
        self.assertEqual(len(_deploy_rows(ws)), 1)

    def test_a_yes_for_one_environment_does_not_cover_another(self) -> None:
        import cloud_inventory

        ws, chain = self.ready()
        pw.approve_action(ws, self.asked(ws, chain))
        cloud_inventory.add(ws, env="dev", provider="aws", service="ecs", resource="api-dev", purpose="api")
        self.assertNotYet(cr.verify_stage(ws, "deploy", env="dev", chain=chain), "deploy to dev needs the user's approval")


class CheckRuleThirteen(unittest.TestCase):
    """Any stage that deploys must declare approval true, so an unattended run parks it."""

    root: Path
    pristine: dict[str, Any]
    _tmp: tempfile.TemporaryDirectory

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory(prefix="chain-rule13-")
        cls.root = Path(cls._tmp.name)
        shutil.copytree(ROOT / "manifests", cls.root / "manifests")
        for skill in sorted((ROOT / "skills").glob("*/SKILL.md")):
            target = cls.root / "skills" / skill.parent.name / "SKILL.md"
            target.parent.mkdir(parents=True)
            shutil.copyfile(skill, target)
        cls.pristine = json.loads((cls.root / cr.MANIFEST).read_text(encoding="utf-8"))
        cls.before = set(cr.check(cls.root))

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    def new_errors(self, mutate) -> list[str]:
        """Errors the mutation adds; whatever the copied manifest already reports is not this rule's."""
        data = copy.deepcopy(self.pristine)
        mutate(data)
        path = self.root / cr.MANIFEST
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        try:
            return sorted(set(cr.check(self.root)) - self.before)
        finally:
            path.write_text(json.dumps(self.pristine, indent=2), encoding="utf-8")

    def test_the_shipped_manifest_has_no_rule_13_error(self) -> None:
        self.assertEqual([e for e in self.before if e.startswith("rule 13")], [])

    def test_a_library_stage_that_deploys_without_approval(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["stages"]["ops"]["exit"] = "deployed"

        self.assertEqual(self.new_errors(mutate), ["rule 13: stage ops deploys (exit deployed or the deploy skill), "
                                                   "so it must declare approval true"])

    def test_consent_is_not_enough_for_a_stage_that_deploys(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["stages"]["ops"].update(exit="deployed", approval="consent")

        self.assertEqual(len(self.new_errors(mutate)), 1)

    def test_a_recipe_entry_that_loads_the_deploy_skill(self) -> None:
        def entry(data: dict[str, Any]) -> dict[str, Any]:
            recipe = next(r for r in data["recipes"] if r["intent"] == "ops-reliability")
            return next(e for e in recipe["stages"] if e["stage"] == "ops")

        def loads(data: dict[str, Any]) -> None:
            entry(data)["primary"] = ["deploy"]

        def asks(data: dict[str, Any]) -> None:
            entry(data).update(primary=["deploy"], approval=True)

        errors = self.new_errors(loads)
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("rule 13: recipe ops-reliability stage ops deploys", errors[0])
        self.assertEqual(self.new_errors(asks), [])

    def test_deploy_itself_stays_rule_4(self) -> None:
        def mutate(data: dict[str, Any]) -> None:
            data["stages"]["deploy"]["approval"] = False

        self.assertEqual(self.new_errors(mutate), ["rule 4: stage deploy must declare approval true"])


class LedgerRunIds(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in RUN_ENV:
            os.environ.pop(key, None)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)

    def write(self, **extra: Any) -> dict[str, Any]:
        from verification import record

        return record(self.ws, kind="test", command="pytest", exit_code=0, fingerprint="fp", extra=extra or None)

    def test_attended_rows_carry_no_run_id(self) -> None:
        self.assertNotIn("run_id", self.write())

    def test_rows_written_unattended_carry_the_run_id(self) -> None:
        os.environ.update(RUN)
        self.assertEqual(self.write()["run_id"], RUN["LOOP_RUN_ID"])
        self.assertEqual(self.write(run_id="someone-else")["run_id"], RUN["LOOP_RUN_ID"])

    def test_a_session_json_run_tags_rows_too(self) -> None:
        _write(self.ws, ".loop/session.json", json.dumps({"mode": "unattended", "run": {"id": "r-9"}}))
        self.assertEqual(self.write()["run_id"], "r-9")


# RUN-02: absolute, because a run's agent works in a checkout of the product, which has no runtime skills.
UNATTENDED_MD = (ROOT / "skills" / "loop-engine" / "unattended.md").resolve().as_posix()


class SessionManifest(unittest.TestCase):
    MODE = ("Mode: unattended run nightly-20261210T0900Z (job nightly) - never ask; park irreversible steps; "
            f"read {UNATTENDED_MD}")

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="unattended-manifest-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        patcher = mock.patch.dict(os.environ, {"LOOP_AUTO_UPDATE": "off", "LOOP_ENGINEER_HOME": str(self.base / "home")})
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in (*RUN_ENV, "LOOP_WORKSPACE", "LOOP_REVIEW_PROVIDER", "LOOP_REVIEW_COMMAND"):
            os.environ.pop(key, None)
        config = mock.patch("providers.load", return_value=({}, ""))
        config.start()
        self.addCleanup(config.stop)

    def start(self, command: str, meta: dict[str, Any] | None = None) -> tuple[list[str], dict[str, Any]]:
        """A fresh workspace at the same path each time, so two manifests differ only by what the run changes."""
        from session_lifecycle import read_meta, session_start

        ws = self.base / "ws"
        shutil.rmtree(ws, ignore_errors=True)
        ws.mkdir()
        if meta is not None:
            _write(ws, ".loop/session.json", json.dumps(meta))
        result = session_start(ws, command=command, tool="test", text="", skip_recall=True)
        # The manifest: the page session start prints, or the file a workspace from before the one record keeps.
        text = result.get("page") or (ws / "plan" / "SESSION_MANIFEST.md").read_text(encoding="utf-8")
        return re.sub(r"\*\*Generated:\*\* \S+", "**Generated:** <T>", text).splitlines(), read_meta(ws)

    def test_attended_manifests_gain_nothing_and_unattended_ones_one_line(self) -> None:
        for command in ("/loop-engine", "/all-in-one"):
            with self.subTest(command=command):
                self.attended_vs_unattended(command)

    def attended_vs_unattended(self, command: str) -> None:
        attended, meta = self.start(command)
        self.assertFalse([line for line in attended if line.startswith("Mode:")])
        self.assertFalse({"mode", "run"} & set(meta))
        at = next(n for n, line in enumerate(attended) if line.startswith("**Workspace:**"))
        self.assertEqual(attended[at + 1], "")
        os.environ.update(RUN)
        try:
            unattended, _ = self.start(command)
        finally:
            for key in RUN_ENV:
                os.environ.pop(key, None)
        self.assertEqual(unattended, attended[: at + 1] + ["", self.MODE] + attended[at + 1:])

    def test_session_start_keeps_the_runner_mode_and_run(self) -> None:
        run = {"id": "r-3", "job": "weekly", "slot": "20261207T0600Z"}
        lines, meta = self.start("/loop-engine", {"mode": "unattended", "run": run})
        self.assertEqual((meta["mode"], meta["run"]), ("unattended", run))
        self.assertIn("Mode: unattended run r-3 (job weekly) - never ask; park irreversible steps; "
                      f"read {UNATTENDED_MD}", lines)


if __name__ == "__main__":
    unittest.main()
