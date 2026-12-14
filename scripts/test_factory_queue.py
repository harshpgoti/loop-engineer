"""F5, the intake queue: `.loop/queue.jsonl` and `loop queue`, lanes, a job's `"intake": "queue"`, parallel
runs (`defaults.parallel` seats), `loop checks sweep`, the guard's leash on the queue, and the Queue section of
`loop status`.

Synthetic queues and git history in temporary folders only; nothing is installed and nothing touches the network.
Run from scripts/: python -m unittest test_factory_queue
"""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as rules  # noqa: E402
import checks  # noqa: E402
import event_store  # noqa: E402
import factory  # noqa: E402
import intake  # noqa: E402
import runtime_storage  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import status  # noqa: E402
from test_factory_checks import _Repo as _ChecksRepo  # noqa: E402
from test_factory_checks import entry  # noqa: E402
from test_scheduled_run import JOB, git  # noqa: E402
from test_scheduled_run import _Repo as _RunRepo  # noqa: E402
from test_scheduled_run_wiring import _Wired  # noqa: E402

CLI = SCRIPTS / "loop_cli.py"
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")
TOKEN = "ghp_" + "Ab1" * 12


def _clean_env(**extra: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


def loop(*argv: str, env: dict[str, str] | None = None) -> tuple[int, str, str]:
    done = subprocess.run([sys.executable, str(CLI), *argv], text=True, capture_output=True, check=False,
                          encoding="utf-8", errors="replace", env=env or _clean_env())
    return done.returncode, done.stdout, done.stderr


class _Queue(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "product"
        (self.ws / ".loop").mkdir(parents=True)

    def add(self, title: str, kind: str = "bug", source: str = "manual", **kwargs) -> dict:
        return intake.add(self.ws, title, kind, source, **kwargs)[0]

    def state(self, item: dict, now: datetime | None = None) -> str:
        return intake.items(self.ws, now)[item["id"]]["state"]

    def unattended(self, run_id: str = "nightly-fix-20261210T0300Z"):
        return mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": run_id})

    def log(self) -> list[dict]:
        return [json.loads(line) for line in (self.ws / intake.LOG).read_text(encoding="utf-8").splitlines() if line]


# ---------------------------------------------------------------------------- the queue itself


class Order(_Queue):
    def test_customer_bugs_first_then_bugs_performance_maintenance_check_sweep_oldest_first(self) -> None:
        sweep = self.add("docs drift", "sweep", "sweep", ref="s1")
        maintenance = self.add("bump lib", "maintenance", "keep-pr-green", ref="pr-1")
        bug = self.add("crash on blank input", "bug", "triage", ref="#1")
        perf = self.add("slow search", "performance", "manual", ref="p1")
        customer = self.add("login fails", "bug", "triage", ref="#2", customer=True)
        check = self.add("shrink baseline", "check", "ratchet", ref="c1")
        older_bug = bug
        newer_bug = self.add("crash on emoji", "bug", "triage", ref="#3")
        feature = self.add("dark mode", "feature", "manual", ref="f1")
        order = [item["id"] for item in intake.ordered(intake.items(self.ws), lane_name="agent")]
        self.assertEqual(order, [customer["id"], older_bug["id"], newer_bug["id"], perf["id"], maintenance["id"],
                                 check["id"], sweep["id"]])
        self.assertEqual(intake.peek(self.ws)["id"], customer["id"])
        self.assertEqual(intake.peek(self.ws, kinds=("sweep", "check"))["id"], check["id"])
        self.assertEqual([item["id"] for item in intake.ordered(intake.items(self.ws), lane_name="person")],
                         [feature["id"]])

    def test_lanes_follow_the_kind(self) -> None:
        for kind in intake.KINDS:
            with self.subTest(kind=kind):
                item = self.add(f"a {kind}", kind, ref=kind)
                self.assertEqual(item["lane"], "person" if kind in ("feature", "experience") else "agent")
                self.assertRegex(item["id"], r"^Q-[0-9a-f]{12}$")


class Add(_Queue):
    def test_the_same_source_and_ref_return_the_item_already_there_even_once_dropped(self) -> None:
        first, new = intake.add(self.ws, "crash on blank input", "bug", "triage", ref="#12")
        self.assertTrue(new)
        again, new = intake.add(self.ws, "crash on blank input (again)", "bug", "triage", ref="#12")
        self.assertEqual((again["id"], new), (first["id"], False))
        intake.drop(self.ws, first["id"], why="not a bug: documented behaviour")
        dropped, new = intake.add(self.ws, "crash on blank input", "bug", "triage", ref="#12")
        self.assertEqual((dropped["id"], dropped["state"], new), (first["id"], "dropped", False))
        other, new = intake.add(self.ws, "crash on blank input", "bug", "manual", ref="#12")
        self.assertTrue(new)
        self.assertNotEqual(other["id"], first["id"])
        self.assertEqual(sum(1 for event in self.log() if event["op"] == "add"), 2)

    def test_a_closed_item_can_come_back(self) -> None:
        first = self.add("crash", ref="#4")
        intake.close(self.ws, first["id"], why="fixed by hand")
        again, new = intake.add(self.ws, "crash", "bug", "manual", ref="#4")
        self.assertTrue(new)
        self.assertNotEqual(again["id"], first["id"])

    def test_one_run_adds_at_most_the_cap(self) -> None:
        with mock.patch.object(intake, "RUN_CAP", 2), self.unattended("run-a"):
            self.add("one", ref="1")
            self.add("two", ref="2")
            with self.assertRaisesRegex(intake.QueueError, "already added 2 queue items"):
                self.add("three", ref="3")
            self.add("two", ref="2")  # a repeat is not a new item
        self.add("a person's", ref="4")

    def test_text_is_one_redacted_line_and_events_carry_no_text(self) -> None:
        item = self.add(f"leaks {TOKEN}\nsecond line", detail=f"token={TOKEN}", ref="#9")
        self.assertNotIn(TOKEN, (self.ws / intake.LOG).read_text(encoding="utf-8"))
        self.assertNotIn("\n", item["title"])
        [event] = event_store.read(self.ws, "queue.added")
        self.assertEqual(set(event["payload"]), {"id", "kind", "lane", "source", "customer", "run_id"})

    def test_kind_and_source_are_checked(self) -> None:
        with self.assertRaisesRegex(intake.QueueError, "--kind"):
            self.add("x", "defer")
        with self.assertRaisesRegex(intake.QueueError, "--source"):
            self.add("x", "bug", "slack")
        with self.assertRaisesRegex(intake.QueueError, "needs a title"):
            self.add("   ")


class Claims(_Queue):
    def test_an_unattended_claim_never_takes_the_person_lane(self) -> None:
        self.add("dark mode", "feature", ref="f1")
        with self.unattended():
            self.assertIsNone(intake.claim(self.ws, lane_name="person"))
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):  # unattended, with no run id to mark the claim
            self.assertIsNone(intake.claim(self.ws, lane_name="person"))
        self.assertIsNone(intake.claim(self.ws, lane_name="person", run_id="nightly-fix-20261210T0300Z"))
        self.assertEqual([event["op"] for event in self.log()], ["add"], "nothing was even tried")
        self.assertIsNotNone(intake.claim(self.ws, lane_name="person"), "a person may take one")

    def test_a_hand_written_run_claim_on_a_person_item_is_ignored(self) -> None:
        feature = self.add("dark mode", "experience", ref="e1")
        until = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds")
        intake._write(self.ws, "claim", feature["id"], "some-run", until=until, token="t")  # noqa: SLF001
        self.assertEqual(self.state(feature), "open")

    def test_the_first_claim_in_the_file_holds_and_the_next_taker_moves_on(self) -> None:
        first = self.add("first", ref="1")
        second = self.add("second", ref="2")
        until = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds")
        intake._write(self.ws, "claim", first["id"], "run-a", until=until, token="a")  # noqa: SLF001
        intake._write(self.ws, "claim", first["id"], "run-b", until=until, token="b")  # noqa: SLF001
        held = intake.items(self.ws)[first["id"]]
        self.assertEqual((held["state"], held["claim"]["token"]), ("claimed", "a"))
        taken = intake.claim(self.ws, run_id="run-b")
        self.assertEqual(taken["id"], second["id"])

    def test_a_claim_that_loses_the_race_retries_on_the_next_item(self) -> None:
        first = self.add("first", ref="1")
        second = self.add("second", ref="2")
        real = intake._write  # noqa: SLF001
        until = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat(timespec="seconds")

        def racing(home, op, item_id, run_id, **fields):
            if op == "claim" and fields.get("token") != "rival" and item_id == first["id"]:
                real(home, "claim", item_id, "rival-run", until=until, token="rival")
            return real(home, op, item_id, run_id, **fields)

        with mock.patch.object(intake, "_write", side_effect=racing):
            taken = intake.claim(self.ws, run_id="run-a")
        self.assertEqual(taken["id"], second["id"])
        self.assertEqual(intake.items(self.ws)[first["id"]]["claim"]["run_id"], "rival-run")

    def test_an_expired_claim_is_open_again(self) -> None:
        item = self.add("crash", ref="#1")
        taken = intake.claim(self.ws, run_id="run-a", seconds=60)
        self.assertEqual(taken["id"], item["id"])
        later = datetime.now(timezone.utc) + timedelta(minutes=5)
        self.assertEqual(self.state(item), "claimed")
        again = intake.items(self.ws, later)[item["id"]]
        self.assertEqual((again["state"], again["expired_claim"]["run_id"]), ("open", "run-a"))
        self.assertNotIn("token", intake._public(again)["expired_claim"])  # noqa: SLF001
        with mock.patch.object(intake, "_now", return_value=later):
            self.assertEqual(intake.claim(self.ws, run_id="run-b")["claim"]["run_id"], "run-b")

    def test_a_run_releases_only_its_own_claim(self) -> None:
        item = self.add("crash", ref="#1")
        taken = intake.claim(self.ws, run_id="run-a")
        with self.assertRaisesRegex(intake.QueueError, "claimed by run run-a"):
            intake.release(self.ws, item["id"], run_id="run-b")
        with self.assertRaisesRegex(intake.QueueError, "claimed by run run-a"):
            intake.release(self.ws, item["id"], run_id="run-a", token="not-the-token")
        intake.release(self.ws, item["id"], run_id="run-a", token=taken["claim"]["token"])
        self.assertEqual(self.state(item), "open")


class PersonSteps(_Queue):
    def test_close_drop_and_deliver_are_refused_unattended(self) -> None:
        item = self.add("crash", ref="#1")
        with self.unattended():
            for step in (lambda: intake.close(self.ws, item["id"], why="done"),
                         lambda: intake.drop(self.ws, item["id"], why="no"),
                         lambda: intake.deliver(self.ws, item["id"], "fix/crash")):
                with self.assertRaisesRegex(intake.QueueError, "refused in an unattended run"):
                    step()
        self.assertEqual(self.state(item), "open")
        hand = intake.fold([{"op": "add", "id": item["id"], "at": "2026-12-10T03:00:00+00:00", "kind": "bug",
                             "source": "manual", "title": "x"},
                            {"op": "close", "id": item["id"], "at": "2026-12-10T03:01:00+00:00", "run_id": "r"},
                            {"op": "drop", "id": item["id"], "at": "2026-12-10T03:02:00+00:00", "run_id": "r"}])
        self.assertEqual(hand[item["id"]]["state"], "open", "a run's close or drop written by hand does nothing")

    def test_the_cli_exits_2_on_a_refused_step(self) -> None:
        item = self.add("crash", ref="#1")
        env = _clean_env(LOOP_UNATTENDED="1", LOOP_RUN_ID="nightly-fix-20261210T0300Z")
        for argv in (("close", item["id"], "--why", "x"), ("drop", item["id"], "--why", "x"),
                     ("deliver", item["id"], "--branch", "fix/x")):
            with self.subTest(argv=argv):
                code, _, err = loop("queue", *argv, "--workspace", str(self.ws), env=env)
                self.assertEqual(code, 2, err)
                self.assertIn("refused in an unattended run", err)
        code, out, err = loop("queue", "add", "slow page", "--kind", "performance", "--source", "manual",
                              "--workspace", str(self.ws), env=env)
        self.assertEqual(code, 0, err)
        self.assertIn("agent lane", out)

    def test_a_customer_bug_closes_only_naming_its_branch_or_a_reason(self) -> None:
        bug = self.add("login fails", ref="#2", customer=True)
        with self.assertRaisesRegex(intake.QueueError, "is a customer bug"):
            intake.close(self.ws, bug["id"])
        with self.assertRaisesRegex(intake.QueueError, "neither"):
            intake.close(self.ws, bug["id"], branch="some/other")
        intake.deliver(self.ws, bug["id"], "loop/auto/nightly-fix/20261210T0300Z")
        with self.assertRaisesRegex(intake.QueueError, "is a customer bug"):
            intake.close(self.ws, bug["id"])
        closed = intake.close(self.ws, bug["id"], branch="loop/auto/nightly-fix/20261210T0300Z")
        self.assertEqual(closed["state"], "closed")
        other = self.add("logout fails", ref="#3", customer=True)
        self.assertEqual(intake.close(self.ws, other["id"], why="fixed upstream in 2.4.1")["state"], "closed")

    def test_a_merged_branch_closes_a_customer_bug(self) -> None:
        git(self.ws.parent, "init", "-q", "-b", "main", str(self.ws))
        for key, value in (("user.email", "q@example.invalid"), ("user.name", "Q"), ("commit.gpgsign", "false")):
            git(self.ws, "config", key, value)
        (self.ws / "a.txt").write_text("a\n", encoding="utf-8")
        git(self.ws, "add", "a.txt")
        git(self.ws, "commit", "-q", "-m", "a")
        bug = self.add("login fails", ref="#2", customer=True)  # the fix is made after the bug is queued
        git(self.ws, "checkout", "-q", "-b", "fix/merged")
        (self.ws / "b.txt").write_text("b\n", encoding="utf-8")
        git(self.ws, "add", "b.txt")
        git(self.ws, "commit", "-q", "-m", "b")
        git(self.ws, "checkout", "-q", "-b", "fix/open")
        (self.ws / "c.txt").write_text("c\n", encoding="utf-8")
        git(self.ws, "add", "c.txt")
        git(self.ws, "commit", "-q", "-m", "c")
        git(self.ws, "checkout", "-q", "main")
        git(self.ws, "merge", "-q", "--ff-only", "fix/merged")
        with self.assertRaisesRegex(intake.QueueError, "neither"):
            intake.close(self.ws, bug["id"], branch="fix/open")
        self.assertEqual(intake.close(self.ws, bug["id"], branch="fix/merged")["state"], "closed")

    def test_drop_takes_an_open_item_and_a_reason(self) -> None:
        item = self.add("crash", ref="#1")
        with self.assertRaisesRegex(intake.QueueError, "say why"):
            intake.drop(self.ws, item["id"], why="  ")
        intake.claim(self.ws, run_id="run-a")
        with self.assertRaisesRegex(intake.QueueError, "only an open item is dropped"):
            intake.drop(self.ws, item["id"], why="no")
        self.assertEqual(not hasattr(intake, "defer"), True, "there is no defer")

    def test_a_run_delivers_only_its_own_claim(self) -> None:
        item = self.add("crash", ref="#1")
        with self.assertRaisesRegex(intake.QueueError, "only an open or claimed item"):
            intake.deliver(self.ws, item["id"], "fix/x", run_id="run-a")
        taken = intake.claim(self.ws, run_id="run-a")
        with self.assertRaisesRegex(intake.QueueError, "claimed by run run-a"):
            intake.deliver(self.ws, item["id"], "fix/x", run_id="run-b")
        with self.assertRaisesRegex(intake.QueueError, "branch name"):
            intake.deliver(self.ws, item["id"], "--force", run_id="run-a", token=taken["claim"]["token"])
        done = intake.deliver(self.ws, item["id"], "fix/x", run_id="run-a", token=taken["claim"]["token"])
        self.assertEqual((done["state"], done["branch"]), ("delivered", "fix/x"))


class Trim(_Queue):
    def test_the_tail_drops_only_closed_and_dropped_items(self) -> None:
        live = self.add("keep me", ref="live")
        gone = [self.add(f"old {n}", ref=f"old-{n}") for n in range(4)]
        for item in gone:
            intake.close(self.ws, item["id"], why="done")
        claimed = intake.claim(self.ws, run_id="run-a")
        self.assertEqual(claimed["id"], live["id"])
        with mock.patch.object(intake, "MAX_EVENTS", 4):
            intake._trim(self.ws / intake.LOG)  # noqa: SLF001
        state = intake.items(self.ws)
        self.assertEqual(state[live["id"]]["state"], "claimed")
        self.assertLess(len(state), 5)
        self.assertLessEqual(len(self.log()), 4)

    def test_a_torn_line_is_skipped_and_the_next_event_starts_its_own_line(self) -> None:
        first = self.add("first", ref="1")
        with (self.ws / intake.LOG).open("a", encoding="utf-8") as handle:
            handle.write('{"op": "add", "id": "Q-0000')
        second = self.add("second", ref="2")
        self.assertEqual(set(intake.items(self.ws)), {first["id"], second["id"]})


class SyncTasks(_Queue):
    def test_ready_tasks_become_plan_task_items_by_their_type(self) -> None:
        (self.ws / "TASKS.yml").write_text(
            "version: 1\ntasks:\n"
            "  - id: TASK-001\n    title: Fix the date parser\n    type: bug\n    status: pending\n"
            "  - id: TASK-002\n    title: Rename the config module\n    type: chore\n    status: pending\n"
            "  - id: TASK-003\n    title: Add sign-in\n    status: pending\n"
            "  - id: TASK-004\n    title: Already built\n    type: bug\n    status: done\n"
            "  - id: TASK-005\n    title: Waits on sign-in\n    type: bug\n    status: pending\n"
            "    blocked_by: [TASK-003]\n"
            "  - id: TASK-006\n    title: Onboarding flow\n    type: experience\n    status: pending\n",
            encoding="utf-8")
        proposed = intake.sync_tasks(self.ws, write=False)
        self.assertFalse((self.ws / intake.LOG).exists(), "--dry-run writes nothing")
        found = {item["ref"]: (item["kind"], item["lane"]) for item, _ in proposed}
        self.assertEqual(found, {"TASK-001": ("bug", "agent"), "TASK-002": ("maintenance", "agent"),
                                 "TASK-003": ("feature", "person"), "TASK-006": ("experience", "person")})
        written = intake.sync_tasks(self.ws)
        self.assertTrue(all(new for _, new in written))
        self.assertFalse(any(new for _, new in intake.sync_tasks(self.ws)), "a second sync adds nothing")
        self.assertEqual({item["source"] for item in intake.items(self.ws).values()}, {"plan-task"})


class Brief(_Queue):
    def test_nothing_open_means_no_section(self) -> None:
        self.assertEqual(intake.brief_lines(self.ws), [])
        item = self.add("crash", ref="#1")
        intake.close(self.ws, item["id"], why="done")
        self.assertEqual(intake.brief_lines(self.ws), [])

    def test_customer_bugs_come_first_then_the_lanes(self) -> None:
        customer = self.add("login fails", ref="#2", customer=True)
        self.add("bump lib", "maintenance", "keep-pr-green", ref="pr-1")
        self.add("dark mode", "feature", ref="f1")
        intake.claim(self.ws, run_id="run-a")
        lines = intake.brief_lines(self.ws)
        self.assertEqual(lines[0], "## Queue")
        self.assertEqual(lines[2], f"- Customer bugs waiting: 1 (`{customer['id']}` claimed (#2)); only you close one")
        self.assertEqual(lines[3:], ["- Agent lane: 1 open, 1 claimed, 0 delivered", "- Person lane: 1 open"])
        self.assertNotIn("login fails", "\n".join(lines), "titles stay out of the brief")

    def test_status_renders_the_queue_after_overnight_and_before_factory(self) -> None:
        self.add("crash", ref="#1")
        with mock.patch.object(status, "overnight_lines", return_value=["## Overnight"]), \
                mock.patch.object(status, "factory_lines", return_value=["## Factory"]):
            text = status._with_overnight(f"# Status\n\n{status.OVERNIGHT_ANCHOR}\n", self.ws)  # noqa: SLF001
        self.assertLess(text.index("## Overnight"), text.index("## Queue"))
        self.assertLess(text.index("## Queue"), text.index("## Factory"))
        self.assertLess(text.index("## Factory"), text.index(status.OVERNIGHT_ANCHOR))


# ---------------------------------------------------------------------------- the schedule spec


class SpecKeys(unittest.TestCase):
    def spec(self, defaults: dict | None = None, **job: object) -> dict:
        base = {"id": "fixer", "enabled": False, "request": "fix the next queued bug", "recipe": "fix-bug",
                "schedule": "0 3 * * *", "host": "cron", "done_when": "loop test is green", "stop_at": "review",
                "budget": {"minutes": 30, "usd": 2}, "delivery": "branch", "intake": "queue"}
        base.update(job)
        return {"version": 1, "defaults": {"timezone": "UTC", **(defaults or {})}, "jobs": [base]}

    def problems(self, defaults: dict | None = None, **job: object) -> list[str]:
        return schedules.check(self.spec(defaults, **job))

    def test_a_queue_job_passes(self) -> None:
        self.assertEqual(self.problems(), [])
        self.assertEqual(self.problems(kinds=["bug", "performance"]), [])
        self.assertEqual(self.problems(recipe="docs"), [], "docs takes sweep and check items by default")

    def test_the_intake_rules(self) -> None:
        cases = {
            "kinds without intake": ({"intake": None, "kinds": ["bug"]}, "kinds"),
            "another intake": ({"intake": "inbox"}, "intake"),
            "a person-lane kind": ({"kinds": ["bug", "feature"]}, "feature"),
            "an empty kinds list": ({"kinds": []}, "kinds"),
            "no default for the recipe": ({"recipe": "build-feature"}, "set kinds"),
            "nothing delivered": ({"delivery": "none"}, "delivery must be branch or draft-pr"),
            "github-actions": ({"host": "github-actions"}, "on this machine"),
            "claude-cloud": ({"host": "claude-cloud"}, "on this machine"),
        }
        for name, (change, needle) in cases.items():
            with self.subTest(case=name):
                job = {key: value for key, value in change.items() if value is not None}
                spec = self.spec(**job)
                if change.get("intake", "queue") is None:
                    spec["jobs"][0].pop("intake")
                found = [p for p in schedules.check(spec) if "intake" in p or "kinds" in p]
                self.assertTrue(any(needle in p for p in found), found)

    def test_parallel_is_a_whole_number_from_1_to_3(self) -> None:
        for good in (1, 2, 3):
            with self.subTest(parallel=good):
                self.assertEqual(self.problems({"parallel": good}), [])
        for bad in (0, 4, "2", True, 1.5):
            with self.subTest(parallel=bad):
                self.assertTrue(any("parallel must be a whole number from 1 to 3" in p
                                    for p in self.problems({"parallel": bad})))
        spec = self.spec()
        spec["jobs"][0]["parallel"] = 2
        self.assertTrue(any("parallel" in p for p in schedules.check(spec)), "parallel is a defaults key only")

    def test_the_template_ships_parallel_1_and_a_queue_fed_drift_sweep_all_off(self) -> None:
        template = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        self.assertEqual(template["defaults"]["parallel"], 1)
        self.assertFalse([job["id"] for job in template["jobs"] if job.get("enabled")])
        drift = next(job for job in template["jobs"] if job["id"] == "drift-sweep")
        self.assertEqual((drift["intake"], drift["kinds"]), ("queue-first", ["sweep", "check"]))
        self.assertIn("loop checks baseline <id>", drift["request"])
        self.assertIn("Bash(loop checks baseline:*)", drift["allow"])
        self.assertNotIn(drift["host"], schedules.AWAY_HOSTS)
        self.assertFalse([rule for rule in template["defaults"]["allow"] if "queue" in rule])
        for job in template["jobs"]:
            job["enabled"] = True
            if job["id"] == "explore-staging":  # F6: enabled, it needs the URL a person names
                job["inputs"]["url"] = "https://staging.example.test"
        self.assertEqual(schedules.check(template), [])


# ---------------------------------------------------------------------------- the runner


def _hold_seat(ws: Path, number: int, *, heartbeat: datetime | None = None, machine: str | None = None,
               pid: int | None = None) -> Path:
    lock = ws / ".loop" / "runs" / f"parallel-{number}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    beat = (heartbeat or datetime.now(timezone.utc)).isoformat(timespec="seconds")
    lock.write_text(json.dumps({"run_id": "other-job-20261210T0255Z", "pid": pid or os.getpid(),
                                "machine": machine or socket.gethostname(), "host": "cron", "started_at": beat,
                                "heartbeat": beat, "budget_minutes": 10, "claim": "theirs"}), encoding="utf-8")
    return lock


class Runner(_RunRepo):
    def setUp(self) -> None:
        super().setUp()
        self.write_spec(intake="queue")

    def add(self, title: str, kind: str = "bug", **kwargs) -> dict:
        return intake.add(self.ws, title, kind, kwargs.pop("source", "triage"), **kwargs)[0]

    def item(self, item: dict) -> dict:
        return intake.items(self.ws)[item["id"]]

    def set_defaults(self, **defaults: object) -> None:
        path = self.ws / "plan" / "SCHEDULES.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["defaults"].update(defaults)
        path.write_text(json.dumps(data), encoding="utf-8")

    def test_a_run_takes_the_next_item_and_marks_it_delivered_on_its_branch(self) -> None:
        later = self.add("parser drops the last field", ref="#11")
        customer = self.add("login fails on blank password", ref="#12", customer=True)
        chore = self.add("bump lib", "maintenance", source="keep-pr-green", ref="pr-3")
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        taken = self.item(customer)
        self.assertEqual((taken["state"], taken["branch"]), ("delivered", self.branch()))
        self.assertEqual((self.item(later)["state"], self.item(chore)["state"]), ("open", "open"))
        [session] = self.sessions()
        lines = session["argv"][-1].splitlines()
        self.assertEqual(len(lines), 7, "the item rides on the request line")
        self.assertTrue(lines[2].startswith("Request: fix the flaky parser test Queue item "))
        self.assertIn(f"Queue item {customer['id']} (bug, customer, ref #12;", lines[2])
        self.assertIn(": login fails on blank password", lines[2])
        record = self.record()
        self.assertEqual((record["intake"]["id"], record["intake"]["kind"], record["intake"]["customer"]),
                         (customer["id"], "bug", True))
        self.assertIn("delivered on", record["intake"]["outcome"])
        self.assertNotIn("token", record["intake"])
        self.assertIn(f"- Queue item: {customer['id']} (bug, customer, from triage, ref #12)", self.report())
        self.assertEqual([e["id"] for e in self.events("queue.delivered")], [customer["id"]])

    def test_nothing_queued_stops_before_a_worktree_and_leaves_the_breaker_alone(self) -> None:
        state = self.ws / ".loop" / "runs" / JOB / "state.json"
        state.parent.mkdir(parents=True, exist_ok=True)
        state.write_text(json.dumps({"failed_in_a_row": 1}), encoding="utf-8")
        self.add("dark mode", "feature", source="manual", ref="f1")  # the person lane is never taken
        self.add("slow page", "performance", source="manual", ref="p1")  # not a kind this job takes
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = sr.run_job(self.ws, JOB, now=self.at(0))
        self.assertEqual(code, sr.DONE)
        self.assertIn("STOP: nothing queued (exit 0, done)", out.getvalue())
        self.assertFalse(self.run_dir().exists(), "no run folder, no worktree")
        self.assertEqual(self.sessions(), [])
        self.assertEqual(self.failed_in_a_row(), 1)
        [ended] = self.events("run.ended")
        self.assertEqual((ended["stop"], ended["exit"], ended["sessions"]), ("nothing queued", 0, 0))
        self.assertFalse(list((self.ws / ".loop" / "runs").glob("**/*.lock")), "job lock and seat released")
        [row] = sr.runs_summary(self.ws)
        self.assertEqual((row["state"], row["stop"], row["exit"]), ("ended", "nothing queued", 0))

    def test_a_run_that_delivers_nothing_puts_its_item_back(self) -> None:
        bug = self.add("crash on blank input", ref="#1")
        self.plan([["stop", ["SC4", "the report has no steps to reproduce"]]])
        self.assertNotEqual(self.run_job(), sr.DONE)
        self.assertEqual(self.item(bug)["state"], "open")
        self.assertEqual(self.record()["intake"]["outcome"], "released back to the queue")
        self.assertEqual([e["id"] for e in self.events("queue.released")], [bug["id"]])

    def test_a_refused_preflight_puts_the_item_back(self) -> None:
        bug = self.add("crash on blank input", ref="#1")
        with mock.patch.object(sr, "_preflight", return_value=[("tool-missing", "no agent here")]):
            self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(self.item(bug)["state"], "open")

    def test_a_runner_that_breaks_puts_the_item_back(self) -> None:
        bug = self.add("crash on blank input", ref="#1")
        with mock.patch.object(sr, "_execute", side_effect=RuntimeError("disk gone")):
            with self.assertRaises(RuntimeError):
                self.run_job()
        self.assertEqual(self.item(bug)["state"], "open")

    def test_the_dry_run_names_the_item_and_claims_nothing(self) -> None:
        bug = self.add("crash on blank input", ref="#1")
        self.assertEqual(self.run_job(dry_run=True), sr.DONE)
        report = (self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run" / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn(f"queue item {bug['id']}", report)
        self.assertIn(f"Queue item {bug['id']} (bug, ref #1;", report, "the prompt the run would send")
        self.assertNotIn("would refuse", report)
        self.assertEqual(self.item(bug)["state"], "open")
        self.assertFalse(list((self.ws / ".loop" / "runs").glob("parallel-*.lock")))
        intake.drop(self.ws, bug["id"], why="duplicate of #2")
        self.assertEqual(self.run_job(1, dry_run=True), sr.DONE)
        report = (self.ws / ".loop" / "runs" / JOB / f"{self.slot(1)}-dry-run" / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("STOP: nothing queued", report)
        self.assertNotIn("would refuse", report)

    def test_the_queue_steps_a_person_takes_are_held_back_from_the_agent(self) -> None:
        for rule in ("Bash(loop queue close:*)", "Bash(loop queue drop:*)", "Bash(loop queue deliver:*)"):
            with self.subTest(rule=rule):
                self.assertIn(rule, sr.DENY)
                self.assertTrue(sr.allow_rule_problem(rule))
        self.assertEqual(sr.allow_rule_problem("Bash(loop queue add:*)"), "")


class Seats(_RunRepo):
    def set_defaults(self, **defaults: object) -> None:
        path = self.ws / "plan" / "SCHEDULES.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["defaults"].update(defaults)
        path.write_text(json.dumps(data), encoding="utf-8")

    def busy(self, offset: int = 0) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sr.run_job(self.ws, JOB, now=self.at(offset)), sr.NOT_YET)
        return out.getvalue()

    def test_no_free_seat_is_busy_exit_1_and_not_a_breaker_failure(self) -> None:
        seat = _hold_seat(self.ws, 1)
        said = self.busy()
        self.assertIn("STOP: busy (exit 1, not yet)", said)
        self.assertEqual(self.sessions(), [])
        self.assertFalse(self.run_dir().exists())
        self.assertFalse((self.ws / ".loop" / "runs" / JOB / "state.json").exists(), "the breaker is not touched")
        self.assertEqual([(e["reason"], e["exit"]) for e in self.events("run.refused")], [("busy", sr.NOT_YET)])
        self.assertFalse(list((self.ws / ".loop" / "runs" / JOB).glob("*.lock")), "the job lock is let go")
        self.assertTrue(seat.exists(), "someone else's seat is left alone")

    def test_parallel_2_takes_the_free_seat_unless_a_recipe_is_held(self) -> None:
        self.set_defaults(parallel=2)
        held = _hold_seat(self.ws, 1)
        with mock.patch.object(factory, "evaluate", return_value={}):
            self.assertEqual(self.run_job(), sr.DONE)
        self.assertTrue(held.exists())
        self.assertFalse((self.ws / ".loop" / "runs" / "parallel-2.lock").exists(), "the seat is given back")
        hold = {"docs": {"since": "2026-12-09T00:00:00+00:00", "reasons": ["a revert"]}}
        with mock.patch.object(factory, "evaluate", return_value=hold):
            self.assertIn("1 because docs on HOLD", self.busy(1))
        def unreadable(workspace, *, recipe=None, **kwargs):
            if recipe:
                return {}  # the job's own recipe is clear, so the run gets as far as the seats
            raise factory.HoldError("HOLD.json is unreadable")

        with mock.patch.object(factory, "evaluate", side_effect=unreadable):
            self.assertIn("could not be evaluated (HoldError), so it counts as held", self.busy(2))

    def test_a_stale_seat_is_taken_over(self) -> None:
        old = datetime.now(timezone.utc) - timedelta(minutes=10 + sr.GRACE_MINUTES + 1)
        seat = _hold_seat(self.ws, 1, heartbeat=old, machine="another-machine")
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertFalse(seat.exists())
        self.assertIn("took over a stale parallel-run seat (parallel-1.lock)", self.report())
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        _hold_seat(self.ws, 1, pid=gone.pid)  # this machine, its process gone
        self.assertEqual(self.run_job(1), sr.DONE)

    def test_the_heartbeat_beats_the_seat_too(self) -> None:
        run = sr.Run(self.ws, {"id": JOB, "budget": {"minutes": 10}}, self.slot(), "cron", self.at(0))
        self.assertTrue(sr._take_seat(run, 1))  # noqa: SLF001
        holder = json.loads(run.seat.read_text(encoding="utf-8"))
        old = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(timespec="seconds")
        run.seat.write_text(json.dumps({**holder, "heartbeat": old}), encoding="utf-8")
        sr._heartbeat(run)  # noqa: SLF001
        self.assertNotEqual(json.loads(run.seat.read_text(encoding="utf-8"))["heartbeat"], old)
        seat = run.seat
        sr._leave_seat(run)  # noqa: SLF001
        self.assertFalse(seat.exists())


class ResumeKeepsItsItem(_Wired):
    def setUp(self) -> None:
        super().setUp()
        self.spec(intake="queue")

    def paused(self, item_id: str) -> None:
        branch = self.branch(0)
        git(self.ws, "branch", branch)
        folder = self.run_dir(0)
        folder.mkdir(parents=True)
        (folder / "RESUME.md").write_text("# Resume\n", encoding="utf-8")
        (folder / "run.json").write_text(json.dumps({"run_id": self.run_id(0), "slot": self.slot(0), "stop": "deadline",
                                                      "exit": 1, "delivered": False, "branch": branch,
                                                      "intake": {"id": item_id}}), encoding="utf-8")

    def test_a_resumed_run_takes_its_paused_runs_item(self) -> None:
        mine = intake.add(self.ws, "parser drops the last field", "bug", "triage", ref="#11")[0]
        intake.add(self.ws, "login fails", "bug", "triage", ref="#12", customer=True)
        self.paused(mine["id"])
        self.assertEqual(self.run_job(1), sr.DONE)
        record = self.record(1)
        self.assertEqual((record["resumed_from"], record["intake"]["id"]), (self.run_id(0), mine["id"]))

    def test_a_paused_item_a_person_dropped_starts_fresh_on_the_next_item(self) -> None:
        mine = intake.add(self.ws, "parser drops the last field", "bug", "triage", ref="#11")[0]
        other = intake.add(self.ws, "login fails", "bug", "triage", ref="#12", customer=True)[0]
        intake.drop(self.ws, mine["id"], why="not reproducible")
        self.paused(mine["id"])
        self.assertEqual(self.run_job(1), sr.DONE)
        record = self.record(1)
        self.assertEqual((record["resumed_from"], record["intake"]["id"]), ("", other["id"]))
        self.assertIn(f"its queue item ({mine['id']}) is no longer open", self.report(1))


# ---------------------------------------------------------------------------- the guard and the registries


class Guard(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve()
        (self.ws / ".git").mkdir()
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# plan\n", encoding="utf-8")

    def reason(self, command: str, *, unattended: bool = True, tool: str = "Bash", **tool_input: str) -> str | None:
        data = {"hook_event_name": "PreToolUse", "tool_name": tool,
                "tool_input": tool_input or {"command": command}, "cwd": str(self.ws)}
        return rules.decide(data, unattended_mode=unattended, workspace=self.ws)[0]

    def test_the_queue_file_is_on_the_leash(self) -> None:
        self.assertTrue(rules.is_leash_path(".loop/queue.jsonl"))
        self.assertIn(".loop/queue.jsonl", [sample for sample in rules.LEASH_SAMPLES])
        self.assertIn("queue.jsonl", rules.LEASH_NAMES)
        self.assertIsNotNone(self.reason("echo x >> .loop/queue.jsonl"))
        self.assertIsNotNone(self.reason("", tool="Write", file_path=str(self.ws / ".loop" / "queue.jsonl"),
                                         content="{}"))
        self.assertIsNone(self.reason("echo x >> .loop/queue.jsonl", unattended=False))

    def test_a_person_s_queue_steps_are_refused_unattended_and_feeding_is_not(self) -> None:
        refused = ["loop queue close Q-0123456789ab --why done", "loop queue drop Q-0123456789ab --why no",
                   "loop queue deliver Q-0123456789ab --branch fix/x",
                   "python scripts/intake.py close Q-0123456789ab --why done",
                   "python -c \"import intake; intake.close('.', 'Q-0123456789ab', why='x')\""]
        for command in refused:
            with self.subTest(command=command):
                self.assertIsNotNone(self.reason(command))
                self.assertIsNone(self.reason(command, unattended=False))
        for command in ('loop queue add "crash on blank input" --kind bug --source triage --ref 12',
                        "loop queue list", "loop queue next --json"):
            with self.subTest(command=command):
                self.assertIsNone(self.reason(command))


class Registries(unittest.TestCase):
    def test_the_queue_events_are_in_the_manifest_and_the_file_is_registered(self) -> None:
        manifest = json.loads((ROOT / "manifests" / "events.json").read_text(encoding="utf-8"))
        for op in ("added", "claimed", "released", "delivered", "closed", "dropped"):
            with self.subTest(op=op):
                self.assertIn(f"queue.{op}", manifest["events"])
        self.assertIn("queue.jsonl", runtime_storage.FILES)


# ---------------------------------------------------------------------------- F1's sweep


class Sweep(_ChecksRepo):
    def setUp(self) -> None:
        super().setUp()
        self.register(entry("no-eval"))
        # the older key comes second in the file, so the sweep must read git, not the file order
        self.write("checks/no-eval.baseline", 'src/app.py: legacy = eval("1 + 1")\n')
        older = "2026-01-05T10:00:00+00:00"  # two commits in one second would tie, and a tie keeps file order
        with mock.patch.dict(os.environ, {"GIT_COMMITTER_DATE": older, "GIT_AUTHOR_DATE": older}):
            self.commit("baseline the legacy eval")
        self.write("src/zeta.py", "y = eval('3')\n")
        self.write("checks/no-eval.baseline", "src/zeta.py: y = eval('3')\nsrc/app.py: legacy = eval(\"1 + 1\")\n")
        self.commit("baseline the zeta eval")
        self.accept_directly("no-eval")
        self.commit("accept no-eval")

    def test_one_item_per_accepted_check_its_oldest_key(self) -> None:
        [item] = checks.sweep(self.ws)
        key = 'src/app.py: legacy = eval("1 + 1")'
        self.assertEqual((item["title"], item["kind"], item["source"]), (f"shrink baseline no-eval: fix {key}",
                                                                         "check", "ratchet"))
        self.assertEqual(item["ref"], f"no-eval:{hashlib.sha256(key.encode('utf-8')).hexdigest()[:8]}")
        self.assertIn("loop checks baseline no-eval", item["detail"])
        self.assertFalse((self.ws / intake.LOG).exists(), "without --write nothing is queued")

    def test_write_queues_once_per_site(self) -> None:
        [first] = checks.sweep(self.ws, write=True)
        [again] = checks.sweep(self.ws, write=True)
        self.assertTrue(first["new"])
        self.assertEqual((again["queued"], again["new"]), (first["queued"], False))
        [queued] = intake.items(self.ws).values()
        self.assertEqual((queued["kind"], queued["source"], queued["lane"]), ("check", "ratchet", "agent"))

    def test_proposed_and_empty_checks_give_nothing(self) -> None:
        self.register(entry("no-eval"), entry("no-exec", word="exec"))
        self.accept_directly("no-exec")  # accepted, with no baseline file at all
        self.assertEqual(checks.sweep(self.ws), [])

    def test_the_cli(self) -> None:
        code, out, err = loop("checks", "sweep", "--workspace", str(self.ws))
        self.assertEqual(code, 0, err)
        self.assertIn("would queue: shrink baseline no-eval", out)
        code, out, err = loop("checks", "sweep", "--write", "--workspace", str(self.ws))
        self.assertEqual(code, 0, err)
        self.assertRegex(out, r"queued Q-[0-9a-f]{12} \(open\): shrink baseline no-eval")


# ---------------------------------------------------------------------------- the review's findings and decisions


NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
SC4 = [["stop", ["SC4", "the report has no steps to reproduce"]]]


class WaitsForAPerson(_Queue):
    """Finding 2: an item runs keep taking and giving back blocked every item behind it."""

    def give_back(self, item: dict, run_id: str) -> dict:
        taken = intake.claim(self.ws, run_id=run_id)
        self.assertEqual(taken["id"], item["id"])
        return intake.release(self.ws, item["id"], run_id=run_id, token=taken["claim"]["token"], tried=True)

    def test_an_item_runs_could_not_deliver_waits_and_the_lane_moves_on(self) -> None:
        poison = self.add("login fails, no steps", ref="#12", customer=True)
        other = self.add("parser drops the last field", ref="#13")
        self.assertFalse(intake.waits(self.give_back(poison, "run-a")))
        self.assertTrue(intake.waits(self.give_back(poison, "run-b")))
        self.assertEqual(intake.claim(self.ws, run_id="run-c")["id"], other["id"])
        self.assertIsNone(intake.claim(self.ws, item_id=poison["id"], run_id="run-d"))
        self.assertIsNone(intake.peek(self.ws, for_run=True))
        self.assertEqual(intake.peek(self.ws)["id"], poison["id"], "a person still sees it first")
        self.assertEqual(self.state(poison), "open", "nothing closes, drops or defers it")
        lines = intake.brief_lines(self.ws)
        self.assertIn(f"`{poison['id']}` open and waits for you (#12)", lines[2])
        self.assertTrue(any(line.startswith("- Waiting for you: 1 open item(s)") for line in lines))
        intake._write(self.ws, "release", poison["id"], "run-e")  # noqa: SLF001 - a run's release hands nothing back
        until = intake._iso(intake._now() + timedelta(hours=1))  # noqa: SLF001
        intake._write(self.ws, "claim", poison["id"], "run-e", until=until, token="forged")  # noqa: SLF001
        self.assertEqual(self.state(poison), "open", "the log ignores a run's claim on an item that waits")
        self.assertTrue(intake.waits(intake.items(self.ws)[poison["id"]]))
        with self.unattended("run-f"), self.assertRaisesRegex(intake.QueueError, "only a person hands it back"):
            intake.release(self.ws, poison["id"])
        self.assertFalse(intake.waits(intake.release(self.ws, poison["id"])))
        self.assertEqual(intake.claim(self.ws, run_id="run-g")["id"], poison["id"])

    def test_a_run_s_release_that_did_not_try_counts_nothing(self) -> None:
        item = self.add("crash", ref="#1")
        for n in range(3):
            taken = intake.claim(self.ws, run_id=f"run-{n}")
            intake.release(self.ws, item["id"], run_id=f"run-{n}", token=taken["claim"]["token"])
        self.assertEqual(intake.items(self.ws)[item["id"]]["tries"], 0)

    def test_runs_stop_churning_the_log_with_an_item_they_cannot_deliver(self) -> None:
        item = self.add("login fails", ref="#12")
        for n in range(30):
            taken = intake.claim(self.ws, run_id=f"run-{n}")
            if taken is None:
                break
            intake.release(self.ws, item["id"], run_id=f"run-{n}", token=taken["claim"]["token"], tried=True)
        self.assertEqual(len(self.log()), 1 + 2 * intake.TRIES)


class TrimAndLock(_Queue):
    """Findings 4 and 9: the trim's rewrite, its lock, and what it keeps."""

    def test_a_dropped_item_outlives_the_trim_so_a_feeder_never_brings_it_back(self) -> None:
        with mock.patch.object(intake, "MAX_EVENTS", 10):
            dropped = self.add("not a bug", ref="#7")
            taken = intake.claim(self.ws, run_id="run-a")
            intake.release(self.ws, dropped["id"], run_id="run-a", token=taken["claim"]["token"])
            intake.drop(self.ws, dropped["id"], why="documented behaviour")
            for n in range(12):
                done = self.add(f"other {n}", ref=f"#{100 + n}")
                intake.close(self.ws, done["id"], why="done")
            self.assertLessEqual(len(self.log()), 10)
            again, new = intake.add(self.ws, "not a bug", "bug", "manual", ref="#7")
        self.assertEqual((again["id"], again["state"], new), (dropped["id"], "dropped", False))
        self.assertEqual([event["op"] for event in self.log() if event["id"] == dropped["id"]], ["add", "drop"])

    def test_over_the_cap_with_only_live_items_nothing_is_rewritten(self) -> None:
        with mock.patch.object(intake, "MAX_EVENTS", 4):
            for n in range(6):
                self.add(f"live {n}", ref=f"#{n}")
            with mock.patch.object(intake.os, "replace", wraps=os.replace) as replace:
                self.add("one more", ref="#9")
            replace.assert_not_called()
        self.assertEqual(len(self.log()), 7)

    def test_a_trim_drops_closed_items_below_the_cap_so_it_rewrites_rarely(self) -> None:
        with mock.patch.object(intake, "MAX_EVENTS", 10):
            for n in range(6):
                done = self.add(f"old {n}", ref=f"old-{n}")
                intake.close(self.ws, done["id"], why="done")
            self.assertLessEqual(len(self.log()), int(10 * intake.TRIM_TO))

    def test_every_write_waits_for_the_queue_lock(self) -> None:
        lock = self.ws / ".loop" / "queue.jsonl.lock"
        lock.write_text("another writer", encoding="utf-8")
        done, failed = threading.Event(), []

        def write() -> None:
            try:
                self.add("crash", ref="#1")
            except Exception as exc:  # noqa: BLE001 - reported by the assertion below
                failed.append(exc)
            done.set()

        thread = threading.Thread(target=write)
        thread.start()
        self.assertFalse(done.wait(0.5), "the add waits while another process holds the lock")
        self.assertFalse((self.ws / intake.LOG).exists())
        lock.unlink()
        thread.join(20)
        self.assertEqual((done.is_set(), failed), (True, []))
        self.assertEqual(len(self.log()), 1)
        self.assertFalse(lock.exists(), "the writer lets go of its own lock")

    def test_a_lock_left_by_a_writer_that_died_is_removed(self) -> None:
        lock = self.ws / ".loop" / "queue.jsonl.lock"
        lock.write_text("dead writer", encoding="utf-8")
        old = time.time() - intake.LOCK_STALE_S - 5
        os.utime(lock, (old, old))
        self.add("crash", ref="#1")
        self.assertFalse(lock.exists())
        self.assertIn("queue.jsonl.lock", runtime_storage.FILES)


class CloseNeedsTheFix(_Queue):
    """Finding 5: the default branch, or a branch merged before the item, is not its fix."""

    def commit(self, name: str, date: str | None = None) -> None:
        (self.ws / name).write_text(name + "\n", encoding="utf-8")
        git(self.ws, "add", name)
        dated = {"GIT_COMMITTER_DATE": date, "GIT_AUTHOR_DATE": date} if date else {}
        with mock.patch.dict(os.environ, dated):
            git(self.ws, "commit", "-q", "-m", name)

    def setUp(self) -> None:
        super().setUp()
        git(self.ws.parent, "init", "-q", "-b", "main", str(self.ws))
        for key, value in (("user.email", "q@example.invalid"), ("user.name", "Q"), ("commit.gpgsign", "false")):
            git(self.ws, "config", key, value)
        self.commit("a.txt", "2026-01-05T10:00:00+00:00")

    def test_the_default_branch_is_not_a_fix_branch(self) -> None:
        bug = self.add("login fails", ref="#2", customer=True)
        self.commit("b.txt")
        for branch in ("main", "master"):
            with self.subTest(branch=branch), self.assertRaisesRegex(intake.QueueError, "is the default branch"):
                intake.close(self.ws, bug["id"], branch=branch)
        self.assertEqual(self.state(bug), "open")

    def test_a_branch_merged_before_the_item_was_queued_holds_no_fix(self) -> None:
        git(self.ws, "checkout", "-q", "-b", "fix/old")
        self.commit("old.txt", "2026-01-06T10:00:00+00:00")
        git(self.ws, "checkout", "-q", "main")
        git(self.ws, "merge", "-q", "--ff-only", "fix/old")
        bug = self.add("login fails", ref="#2", customer=True)
        with self.assertRaisesRegex(intake.QueueError, "older than"):
            intake.close(self.ws, bug["id"], branch="fix/old")
        self.assertEqual(self.state(bug), "open")
        closed = intake.close(self.ws, bug["id"], why="fixed by fix/old before it was queued")
        self.assertEqual(closed["state"], "closed")


class ReadyTasks(_Queue):
    def test_a_task_in_review_or_verifying_is_not_ready(self) -> None:
        """Finding 10: a built task awaiting review or verification is not queued as new work."""
        (self.ws / "TASKS.yml").write_text(
            "version: 1\ntasks:\n"
            "  - id: TASK-001\n    title: Built, in review\n    type: bug\n    status: review\n"
            "  - id: TASK-002\n    title: Built, verifying\n    type: bug\n    status: verifying\n"
            "  - id: TASK-003\n    title: Not started\n    type: bug\n    status: pending\n",
            encoding="utf-8")
        self.assertEqual([task["id"] for task in intake.ready_tasks(self.ws)], ["TASK-003"])


class ClaimById(_Queue):
    def claim(self, item_id: str) -> tuple[int, str]:
        args = argparse.Namespace(queue_cmd="claim", id=item_id, kinds=None, lane="agent", minutes=60, json=False)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = intake.cli(self.ws, args)
        return code, err.getvalue()

    def test_an_unattended_claim_of_a_person_lane_item_says_so(self) -> None:
        """D5: not "nothing queued to claim"."""
        feature = self.add("dark mode", "feature", ref="f1")
        with self.unattended():
            code, said = self.claim(feature["id"])
        self.assertEqual(code, 1)
        self.assertIn(f"{feature['id']} is in the person lane (feature)", said)
        self.assertNotIn("nothing queued", said)
        self.assertEqual(self.state(feature), "open")

    def test_an_item_that_waits_says_who_hands_it_back(self) -> None:
        bug = self.add("crash", ref="#1")
        for n in range(intake.TRIES):
            taken = intake.claim(self.ws, run_id=f"run-{n}")
            intake.release(self.ws, bug["id"], run_id=f"run-{n}", token=taken["claim"]["token"], tried=True)
        with self.unattended():
            code, said = self.claim(bug["id"])
        self.assertEqual(code, 1)
        self.assertIn(f"`loop queue release {bug['id']}`", said)


class RunnerFixes(_RunRepo):
    def setUp(self) -> None:
        super().setUp()
        self.write_spec(intake="queue")

    def add(self, title: str, kind: str = "bug", **kwargs) -> dict:
        return intake.add(self.ws, title, kind, kwargs.pop("source", "triage"), **kwargs)[0]

    def item(self, item: dict) -> dict:
        return intake.items(self.ws)[item["id"]]

    def test_two_undelivered_runs_leave_the_item_waiting_and_the_next_run_takes_the_next_item(self) -> None:
        """Finding 2, through the runner."""
        poison = self.add("login fails, no steps", ref="#12", customer=True)
        other = self.add("parser drops the last field", ref="#13")
        for n in range(intake.TRIES):
            self.plan(SC4)
            self.assertEqual(self.run_job(n), sr.PARKED)
            self.assertEqual(self.record(n)["intake"]["id"], poison["id"])
        self.assertIn("waits for a person", self.record(intake.TRIES - 1)["intake"]["outcome"])
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(intake.TRIES), sr.DONE)
        self.assertEqual(self.record(intake.TRIES)["intake"]["id"], other["id"])
        self.assertEqual(self.item(poison)["state"], "open")

    def test_a_refused_run_counts_no_try(self) -> None:
        bug = self.add("crash on blank input", ref="#1")
        for n in range(intake.TRIES + 1):
            with mock.patch.object(sr, "_preflight", return_value=[("tool-missing", "no agent here")]):
                self.assertEqual(self.run_job(n), sr.REFUSED)
        self.assertEqual(self.item(bug)["tries"], 0)

    def test_with_no_origin_the_branch_kept_here_delivers_the_item(self) -> None:
        """Finding 3: released, the next run would redo it on a second branch."""
        git(self.ws, "remote", "remove", "origin")
        bug = self.add("login fails", ref="#12", customer=True)
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        record = self.record()
        self.assertEqual((record["delivery"], record["delivered"]), ("skipped (no origin)", False))
        self.assertEqual((self.item(bug)["state"], self.item(bug)["branch"]), ("delivered", self.branch()))
        self.assertIn("kept on this machine (no origin)", record["intake"]["outcome"])
        self.assertTrue(git(self.ws, "branch", "--list", self.branch()).strip())
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sr.run_job(self.ws, JOB, now=self.at(1)), sr.DONE)
        self.assertIn("STOP: nothing queued", out.getvalue())

    def test_a_claim_that_lapsed_while_the_run_delivered_is_taken_again_and_marked(self) -> None:
        """Finding 8: the lease ends with the budget plus 15 minutes, and delivery can run past it."""
        bug = self.add("login fails", ref="#12", customer=True)
        self.plan(self.deliverable())
        real_now, real_deliver, late = intake._now, sr._deliver, []  # noqa: SLF001

        def deliver_late(run) -> None:
            real_deliver(run)
            late.append(timedelta(days=1))

        with mock.patch.object(intake, "_now", side_effect=lambda: real_now() + sum(late, timedelta())), \
                mock.patch.object(sr, "_deliver", side_effect=deliver_late):
            self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual((self.item(bug)["state"], self.item(bug)["branch"]), ("delivered", self.branch()))
        self.assertIn("delivered on", self.record()["intake"]["outcome"])
        self.assertIn("claim lapsed before the run ended; it was claimed again", self.report())

    def test_the_report_and_the_pr_body_carry_no_item_title(self) -> None:
        """Finding 11: REPORT.md is the draft PR's body, and a title can quote a report."""
        bug = self.add("Jane Roe cannot log in from the clinic", ref="#12", customer=True)
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        report = self.report()
        self.assertIn(f"- Queue item: {bug['id']} (bug, customer, from triage, ref #12) - delivered on", report)
        self.assertNotIn("Jane Roe", report)
        self.assertIn("Jane Roe", self.sessions()[0]["argv"][-1], "the agent still reads the item's text")


class SeatsPastTheLimit(_RunRepo):
    """Finding 1: a lowered limit counts every live seat, not only the seats up to it."""

    def setUp(self) -> None:
        super().setUp()
        self.write_spec()

    def set_defaults(self, **defaults: object) -> None:
        path = self.ws / "plan" / "SCHEDULES.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["defaults"].update(defaults)
        path.write_text(json.dumps(data), encoding="utf-8")

    def busy(self, offset: int = 0) -> str:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(sr.run_job(self.ws, JOB, now=self.at(offset)), sr.NOT_YET)
        return out.getvalue()

    def test_a_hold_counts_the_seat_a_run_took_before_it(self) -> None:
        self.set_defaults(parallel=2)
        _hold_seat(self.ws, 2)
        hold = {"docs": {"since": "2026-12-09T00:00:00+00:00", "reasons": ["a revert"]}}
        with mock.patch.object(factory, "evaluate", return_value=hold):
            said = self.busy()
        self.assertIn("STOP: busy (exit 1, not yet)", said)
        self.assertIn("1 run(s) of this workspace hold a parallel-run seat, and the limit is 1 (1 because docs on "
                      "HOLD)", said)
        self.assertEqual(self.sessions(), [])
        self.assertFalse((self.ws / ".loop" / "runs" / "parallel-1.lock").exists(), "the seat it took is given back")

    def test_a_live_seat_above_the_limit_counts_and_a_stale_one_does_not(self) -> None:
        seat = _hold_seat(self.ws, 3)  # taken while parallel was 3; it is 1 now
        self.busy()
        old = datetime.now(timezone.utc) - timedelta(minutes=10 + sr.GRACE_MINUTES + 1)
        _hold_seat(self.ws, 3, heartbeat=old, machine="another-machine")
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(1), sr.DONE)
        self.assertTrue(seat.exists(), "a seat above the limit is counted, never taken over")


class QueueFirst(_RunRepo):
    """D2: drift-sweep keeps its general sweep when nothing is queued."""

    def setUp(self) -> None:
        super().setUp()
        self.write_spec(intake="queue-first", kinds=["bug", "check"])

    def dry_report(self) -> str:
        path = self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run" / "REPORT.md"
        return path.read_text(encoding="utf-8")

    def test_with_nothing_queued_it_runs_the_request_as_written(self) -> None:
        self.plan(self.deliverable())
        with mock.patch.object(checks, "sweep", return_value=[]):
            self.assertEqual(self.run_job(), sr.DONE)
        [session] = self.sessions()
        request = session["argv"][-1].splitlines()[2]
        self.assertEqual(request, f"Request: fix the flaky parser test {sr.QUEUE_FIRST_NONE}")
        self.assertNotIn("intake", self.record())
        self.assertNotIn("Queue item", self.report())

    def test_with_an_item_queued_it_takes_it(self) -> None:
        bug = intake.add(self.ws, "crash on blank input", "bug", "triage", ref="#1")[0]
        self.plan(self.deliverable())
        with mock.patch.object(checks, "sweep", return_value=[]):
            self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual(self.record()["intake"]["id"], bug["id"])
        self.assertNotIn(sr.QUEUE_FIRST_NONE, self.sessions()[0]["argv"][-1])

    def test_a_job_that_takes_check_items_sweeps_before_it_claims(self) -> None:
        calls = []

        def sweep(workspace, *, write=False):
            calls.append(write)
            queued, new = intake.add(workspace, "shrink baseline no-eval: fix src/a.py: x", "check", "ratchet",
                                     ref="no-eval:0123abcd")
            return [{"ref": "no-eval:0123abcd", "queued": queued["id"], "new": new}]

        self.plan(self.deliverable())
        with mock.patch.object(checks, "sweep", side_effect=sweep):
            self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual(calls, [True])
        self.assertEqual(self.record()["intake"]["kind"], "check")
        self.assertIn("the checks' sweep queued 1 new check item(s)", self.report())

    def test_a_sweep_that_fails_is_a_note_and_the_run_carries_on(self) -> None:
        bug = intake.add(self.ws, "crash on blank input", "bug", "triage", ref="#1")[0]
        self.plan(self.deliverable())
        with mock.patch.object(checks, "sweep", side_effect=checks.CheckError("plan/CHECKS.json could not be read")):
            self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual(self.record()["intake"]["id"], bug["id"])
        self.assertIn("the checks' sweep could not run (CheckError", self.report())

    def test_a_job_whose_kinds_take_no_check_does_not_sweep(self) -> None:
        self.write_spec(intake="queue-first", kinds=["bug"])
        self.plan(self.deliverable())
        with mock.patch.object(checks, "sweep") as sweep:
            self.assertEqual(self.run_job(), sr.DONE)
        sweep.assert_not_called()

    def test_the_dry_run_reports_what_the_sweep_would_queue_and_writes_nothing(self) -> None:
        with mock.patch.object(checks, "sweep", return_value=[{"ref": "no-eval:0123abcd"}]) as sweep:
            self.assertEqual(self.run_job(dry_run=True), sr.DONE)
        sweep.assert_called_once_with(self.ws, write=False)
        report = self.dry_report()
        self.assertIn("the checks' sweep would queue 1 new check item(s) first: no-eval:0123abcd (dry run: nothing "
                      "written)", report)
        self.assertIn("a real run would run the request as written, with no queue item", report)
        self.assertIn(sr.QUEUE_FIRST_NONE, report)
        self.assertNotIn("would refuse", report)
        self.assertFalse((self.ws / intake.LOG).exists())

    def test_schedule_check_takes_both_intakes_and_nothing_else(self) -> None:
        job = {"id": "sweeper", "enabled": False, "request": "r", "recipe": "docs", "schedule": "0 3 * * *",
               "host": "cron", "done_when": "d", "stop_at": "review", "delivery": "branch"}
        for value in ("queue", "queue-first"):
            with self.subTest(intake=value):
                self.assertEqual(schedules.check({"version": 1, "jobs": [{**job, "intake": value}]}), [])
        [problem] = schedules.check({"version": 1, "jobs": [{**job, "intake": "queue-maybe"}]})
        self.assertIn('intake must be "queue" or "queue-first"', problem)
        self.assertIn("queue-first", schedules.KEYS_HELP)


class Overlaps(unittest.TestCase):
    """Finding 6: the template's jobs on this machine collided at parallel 1, and the check said nothing."""

    def template(self) -> dict:
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        for job in spec["jobs"]:
            job["enabled"] = True
            if job["id"] == "explore-staging":
                job["inputs"]["url"] = "https://staging.example.test"
        return spec

    def job(self, spec: dict, job_id: str) -> dict:
        return next(job for job in spec["jobs"] if job["id"] == job_id)

    def test_the_template_s_jobs_on_this_machine_do_not_overlap_at_parallel_1(self) -> None:
        spec = self.template()
        self.assertEqual(spec["defaults"]["parallel"], 1)
        self.assertEqual(schedules.parallel_warnings(spec, now=NOW), [])
        self.assertEqual(schedules.check(spec, now=NOW), [])

    def test_an_overlap_past_the_limit_is_a_warning_naming_both_jobs(self) -> None:
        spec = self.template()
        self.job(spec, "until-target")["schedule"] = "15 1 * * 0"  # inside next-tasks' 120 minutes from 01:00
        [warning] = schedules.parallel_warnings(spec, now=NOW)
        self.assertIn("until-target fires Sun 01:15 UTC while next-tasks can still be running", warning)
        self.assertIn("STOP: busy", warning)
        spec["defaults"]["parallel"] = 2
        self.assertEqual(schedules.parallel_warnings(spec, now=NOW), [])

    def test_a_job_on_an_away_host_holds_no_seat_here(self) -> None:
        spec = self.template()
        self.job(spec, "until-target").update(schedule="15 1 * * 0", host="github-actions")
        self.assertEqual(schedules.parallel_warnings(spec, now=NOW), [])

    def test_schedule_check_prints_the_warning_and_still_passes(self) -> None:
        spec = self.template()
        self.job(spec, "until-target")["schedule"] = "15 1 * * 0"
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            workspace = Path(tmp).resolve()
            (workspace / "plan").mkdir()
            (workspace / "plan" / "SCHEDULES.json").write_text(json.dumps(spec), encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = schedules._cmd_check(workspace, argparse.Namespace(json=True))  # noqa: SLF001
        self.assertEqual(code, 0)
        warnings = json.loads(out.getvalue())["warnings"]
        self.assertTrue(any("until-target fires Sun 01:15 UTC while next-tasks" in w for w in warnings), warnings)


class Wording(unittest.TestCase):
    """Findings 7 and 12, and D2's docs."""

    @staticmethod
    def flat(rel: str) -> str:
        return " ".join((ROOT / rel).read_text(encoding="utf-8").split())

    def test_triage_queues_each_reproduced_bug_and_marks_a_customer_only_by_the_job_s_label(self) -> None:
        text = self.flat("skills/issue-triage/SKILL.md")
        self.assertIn("Queue each reproduced bug verdict this run does not fix:", text)
        self.assertIn('`loop queue add "<area: symptom>" --kind bug --source triage --ref <issue>`', text)
        self.assertIn("in batch mode only when the item carries the label `inputs.customer_label` names, never by "
                      "judgement", text)
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        triage = next(job for job in spec["jobs"] if job["id"] == "nightly-triage")
        self.assertEqual(triage["inputs"]["customer_label"], "customer")
        self.assertIn("`inputs.customer_label`", self.flat("docs/FACTORY.md"))

    def test_the_seats_are_the_workspace_s_and_the_docs_say_so(self) -> None:
        self.assertEqual(sr._seat_lock(Path("/w"), 2), Path("/w") / ".loop" / "runs" / "parallel-2.lock")  # noqa: SLF001
        for rel in ("docs/FACTORY.md", "docs/LOOP_SCHEDULE.md", "skills/continuous-agent-loop/SKILL.md"):
            with self.subTest(doc=rel):
                text = self.flat(rel)
                self.assertNotIn("runs this machine starts at once", text)
                self.assertNotIn("caps this machine's runs", text)
                self.assertIn("this workspace's runs", text)
        self.assertIn("this workspace's runs", schedules.KEYS_HELP)
        self.assertNotIn("this machine starts at once", schedules.KEYS_HELP)

    def test_the_docs_name_queue_first(self) -> None:
        for rel in ("docs/FACTORY.md", "docs/LOOP_SCHEDULE.md", "skills/continuous-agent-loop/SKILL.md"):
            with self.subTest(doc=rel):
                self.assertIn('`"queue-first"`', self.flat(rel))


if __name__ == "__main__":
    unittest.main()
