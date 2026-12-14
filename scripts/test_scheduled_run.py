"""`loop run`: one scheduled job, nobody watching, on a leash, delivered by the runner alone.

Every case runs against a temporary git repository with a local bare origin, a fake agent
(LOOP_RUN_TOOL) that follows a per-session plan, and a fake gh (LOOP_RUN_GH) that records
its argv. Nothing touches the network.
"""
from __future__ import annotations

import contextlib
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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import event_store  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402

CLI = SCRIPTS / "loop_cli.py"
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE",
           "LOOP_AUTOMATION", "LOOP_RUN_TOOL", "LOOP_RUN_GH")
TOKEN = "ghp_" + "Ab1" * 12
JOB = "nightly-fix"
GUARD_CONFIG = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [
    {"type": "command", "command": "python scripts/hook_unattended_guard.py"}]}]}}

AGENT = r'''
"""A stand-in for a headless agent: follows FAKE_AGENT_PLAN, one list of steps per session."""
import json, os, subprocess, sys, time
from pathlib import Path

scripts = os.environ["FAKE_SCRIPTS"]
sys.path.insert(0, scripts)
ws = Path(os.environ.get("LOOP_WORKSPACE") or os.getcwd())
counter = Path(os.environ["FAKE_AGENT_COUNTER"])
index = int(counter.read_text()) if counter.exists() else 0
counter.write_text(str(index + 1))
plan = json.loads(Path(os.environ["FAKE_AGENT_PLAN"]).read_text(encoding="utf-8"))
steps = plan[min(index, len(plan) - 1)] if plan else []
names = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE")
with open(os.environ["FAKE_AGENT_LOG"], "a", encoding="utf-8") as log:
    log.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(),
                          "env": {name: os.environ.get(name) for name in names}}) + "\n")


def git(*args):
    subprocess.run(["git", *args], cwd=ws, check=True, capture_output=True)


for op, arg in steps:
    if op == "print":
        print(arg, flush=True)
    elif op == "write":
        path = ws / arg[0]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(arg[1], encoding="utf-8")
    elif op == "commit":
        git("add", "-A")
        git("commit", "-q", "-m", arg)
    elif op == "test":
        import verification
        verification.record(ws, kind="test", command="fake test", exit_code=int(arg))
    elif op == "park":
        import pending_writes
        pending_writes.stage_action(ws, action="push", subject=arg, binding=pending_writes.action_binding(arg),
                                    command="git push origin main", reason="a run never pushes main",
                                    run_id=os.environ.get("LOOP_RUN_ID", ""))
    elif op == "doubt":
        with (ws / "DOUBTS.md").open("a", encoding="utf-8") as handle:
            handle.write(f"\n## {arg[0]}: {arg[1]}\n\n- **Status:** open\n")
    elif op == "touch":
        Path(arg).parent.mkdir(parents=True, exist_ok=True)
        Path(arg).write_text("off\n", encoding="utf-8")
    elif op == "child":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        Path(arg).write_text(str(child.pid), encoding="utf-8")
    elif op == "sleep":
        time.sleep(float(arg))
    elif op == "wait_for":
        end = time.time() + 60
        while not Path(arg).exists() and time.time() < end:
            time.sleep(0.05)
    elif op == "stop":
        done = subprocess.run([sys.executable, os.path.join(scripts, "loop_cli.py"), "run-stop", "--reason", arg[0],
                               "--note", arg[1]], capture_output=True, text=True)
        print(f"run-stop exit {done.returncode}: {done.stdout.strip()} {done.stderr.strip()}", flush=True)
    elif op == "cost":
        print(json.dumps({"type": "result", "total_cost_usd": arg}), flush=True)
'''

FAKE_GH = r'''
import json, os, sys
with open(os.environ["FAKE_GH_LOG"], "a", encoding="utf-8") as handle:
    handle.write(json.dumps(sys.argv[1:]) + "\n")
print("https://git.example/acme/app/pull/7")
'''


def _clean_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1")
    return env


def git(root: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=check,
                          encoding="utf-8", errors="replace")
    return done.stdout.strip()


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


class _Repo(unittest.TestCase):
    """A product repo with a wired guard hook, a bare origin, a fake agent and a fake gh."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        self.ws, self.origin, self.box = root / "ws", root / "origin.git", root / "box"
        self.box.mkdir()
        (self.box / "nohooks").mkdir()
        git(root, "init", "-q", "-b", "main", str(self.ws))
        for key, value in (("user.email", "runner@example.invalid"), ("user.name", "Runner Test"),
                           ("commit.gpgsign", "false"), ("core.hooksPath", str(self.box / "nohooks")),
                           ("core.autocrlf", "false")):
            git(self.ws, "config", key, value)
        (self.ws / ".gitignore").write_text(".loop/\nplan/\n", encoding="utf-8")
        (self.ws / "README.md").write_text("# app\n", encoding="utf-8")
        self.write_guard(GUARD_CONFIG)
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "init")
        git(root, "init", "-q", "--bare", "-b", "main", str(self.origin))
        git(self.ws, "remote", "add", "origin", str(self.origin))
        git(self.ws, "push", "-q", "origin", "main")
        agent, fake_gh = self.box / "agent.py", self.box / "gh.py"
        agent.write_text(AGENT, encoding="utf-8")
        fake_gh.write_text(FAKE_GH, encoding="utf-8")
        self.agent_log, self.gh_log = self.box / "agent.jsonl", self.box / "gh.jsonl"
        os.environ.update(LOOP_RUN_TOOL=json.dumps([sys.executable, str(agent)]), LOOP_RUN_GH=str(fake_gh),
                          FAKE_SCRIPTS=str(SCRIPTS), FAKE_AGENT_LOG=str(self.agent_log),
                          FAKE_GH_LOG=str(self.gh_log), FAKE_AGENT_COUNTER=str(self.box / "counter"),
                          FAKE_AGENT_PLAN=str(self.box / "plan.json"))
        self.now = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)
        # the project's own test command: only a `loop test` row that ran it is evidence (the fake agent's
        # "test" op records exactly this command)
        (self.ws / ".loop").mkdir(exist_ok=True)
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps({"test": {"command": "fake test"}}),
                                                          encoding="utf-8")
        self.write_spec()
        self.plan([["stop", ["terminus", "done"]]])

    # ------------------------------------------------------------------ fixtures

    def write_guard(self, config: dict) -> None:
        path = self.ws / ".claude" / "settings.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(config, indent=2), encoding="utf-8")

    def write_spec(self, **overrides: object) -> dict:
        job = {"id": JOB, "enabled": True, "request": "fix the flaky parser test", "recipe": "fix-bug",
               "schedule": "0 3 * * *", "host": "cron", "done_when": "loop test is green for the current source",
               "stop_at": "review", "tool": "claude", "delivery": "branch",
               "budget": {"minutes": 10, "sessions": 2, "usd": 5}, "breaker": {"max_failed_in_a_row": 3}}
        job.update(overrides)
        path = self.ws / "plan" / "SCHEDULES.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": 1, "defaults": {"timezone": "UTC"}, "jobs": [job]}), encoding="utf-8")
        return job

    def plan(self, *sessions: list) -> None:
        """What the fake agent does, one list of [op, arg] steps per session; the last repeats."""
        (self.box / "plan.json").write_text(json.dumps(list(sessions)), encoding="utf-8")
        (self.box / "counter").unlink(missing_ok=True)

    def run_job(self, offset: int = 0, **kwargs: object) -> int:
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return sr.run_job(self.ws, JOB, now=self.at(offset), **kwargs)

    def at(self, offset: int) -> datetime:
        return self.now + timedelta(minutes=5 * offset)

    def slot(self, offset: int = 0) -> str:
        return schedules.slot_of(self.at(offset))

    def run_id(self, offset: int = 0) -> str:
        return f"{JOB}-{self.slot(offset)}"

    def run_dir(self, offset: int = 0) -> Path:
        return self.ws / ".loop" / "runs" / JOB / self.slot(offset)

    def record(self, offset: int = 0) -> dict:
        return json.loads((self.run_dir(offset) / "run.json").read_text(encoding="utf-8"))

    def report(self, offset: int = 0) -> str:
        return (self.run_dir(offset) / "REPORT.md").read_text(encoding="utf-8")

    def sessions(self) -> list[dict]:
        if not self.agent_log.exists():
            return []
        return [json.loads(line) for line in self.agent_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def events(self, kind: str) -> list[dict]:
        return [event["payload"] for event in event_store.read(self.ws, kind)]

    def failed_in_a_row(self) -> int:
        return json.loads((self.ws / ".loop" / "runs" / JOB / "state.json").read_text(encoding="utf-8"))["failed_in_a_row"]

    def remote_branches(self) -> set[str]:
        lines = git(self.ws, "ls-remote", "--heads", "origin").splitlines()
        return {line.split("refs/heads/", 1)[1] for line in lines if "refs/heads/" in line}

    def branch(self, offset: int = 0) -> str:
        return f"loop/auto/{JOB}/{self.slot(offset)}"

    def gh_calls(self) -> list[list[str]]:
        if not self.gh_log.exists():
            return []
        return [json.loads(line) for line in self.gh_log.read_text(encoding="utf-8").splitlines() if line.strip()]

    def deliverable(self) -> list[list]:
        return [["write", ["src/parser.py", "def parse(text):\n    return text.strip()\n"]],
                ["commit", "fix: strip input before parsing"], ["test", 0], ["stop", ["terminus", "fixed"]]]


class ARun(_Repo):
    def test_success_releases_only_the_previous_clean_checkout_and_keeps_evidence(self):
        self.assertEqual(self.run_job(), sr.DONE)
        first = self.run_dir() / "wt"
        self.assertTrue(first.exists())
        self.assertEqual(self.run_job(1), sr.DONE)
        self.assertFalse(first.exists())
        self.assertTrue((self.run_dir(1) / "wt/.git").exists())
        self.assertTrue(self.report())
        self.assertTrue(git(self.ws, "rev-parse", self.branch()))
        self.assertFalse(self.record()["worktree"])
        self.assertTrue((self.ws / self.record()["state_archive"]).is_file())

    def test_superseded_checkout_keeps_staged_edits_even_when_disk_matches_head(self):
        self.assertEqual(self.run_job(), sr.DONE)
        wt = self.run_dir() / "wt"
        path = wt / "README.md"
        original = path.read_bytes()
        path.write_bytes(b"staged only")
        git(wt, "add", "README.md")
        path.write_bytes(original)
        self.assertEqual(self.run_job(1), sr.DONE)
        self.assertEqual(git(wt, "show", ":README.md"), "staged only")

    def test_superseded_checkout_keeps_ignored_notes(self):
        self.assertEqual(self.run_job(), sr.DONE)
        keep = self.run_dir() / "wt/.loop/private.md"
        keep.write_bytes(b"local annotations")
        self.assertEqual(self.run_job(1), sr.DONE)
        self.assertEqual(keep.read_bytes(), b"local annotations")

    def test_prompt_environment_marker_and_records(self) -> None:
        self.assertEqual(self.run_job(), sr.DONE)
        [session] = self.sessions()
        wt = self.run_dir() / "wt"
        prompt = session["argv"][-1]
        self.assertEqual(prompt, sr.thin_prompt(self.run_id(), self.write_spec(), self.slot()))
        self.assertEqual(prompt.splitlines(), [
            "Read .loop/run-brief/AGENTS.md and .loop/run-brief/unattended.md first.",
            f"Mode: unattended. Run {self.run_id()}, job {JOB}, slot {self.slot()}.",
            "Request: fix the flaky parser test",
            "Done when: loop test is green for the current source",
            "Stop at: review",
            "Inputs: {}",
            'Before you stop, record why: loop run-stop --reason <terminus|SC1|SC2|SC3|SC4|SC5|SC6> --note "<one line>"',
        ])
        env = session["env"]
        self.assertEqual((env["LOOP_UNATTENDED"], env["LOOP_RUN_ID"], env["LOOP_RUN_JOB"], env["LOOP_RUN_SLOT"]),
                         ("1", self.run_id(), JOB, self.slot()))
        self.assertEqual(Path(env["LOOP_WORKSPACE"]).resolve(), wt.resolve())
        self.assertEqual(Path(session["cwd"]).resolve(), wt.resolve())
        marker = json.loads((wt / ".loop" / "session.json").read_text(encoding="utf-8"))
        # the run is over: the kept worktree's marker no longer says unattended, and still says whose it was
        self.assertEqual({key: marker[key] for key in ("run",)}, {"run": {"id": self.run_id(), "job": JOB,
                                                                          "slot": self.slot(), "stop_at": "review"}})
        self.assertNotIn("mode", marker)
        self.assertIn("ended_at", marker)
        record = self.record()
        for key in ("run_id", "job", "slot", "host", "started_at", "ended_at", "stop", "exit", "sessions",
                    "minutes", "usd", "delivered"):
            self.assertIn(key, record)
        self.assertEqual((record["stop"], record["exit"], record["sessions"], record["delivered"]),
                         ("terminus", 0, 1, False))
        report = self.report()
        self.assertEqual(report.splitlines()[0], "STOP: terminus")
        self.assertIn("Request: fix the flaky parser test", report)
        self.assertIn("Delivery: nothing to deliver", report)
        self.assertIn(str(wt), report)
        self.assertTrue((wt / ".git").exists(), "the worktree is kept for a person to look at")
        self.assertFalse((self.ws / ".loop" / "runs" / JOB / f"{self.slot()}.lock").exists())
        [started], [ended] = self.events("run.started"), self.events("run.ended")
        self.assertEqual((started["run_id"], ended["run_id"], ended["stop"], ended["exit"]),
                         (self.run_id(), self.run_id(), "terminus", 0))
        log = (self.ws / ".loop" / "events.jsonl").read_text(encoding="utf-8")
        self.assertNotIn("flaky parser", log, "event payloads carry ids and counts, never the request")
        self.assertEqual(self.failed_in_a_row(), 0)

    def test_failing_event_store_is_a_note_not_a_crash(self) -> None:
        with mock.patch.object(event_store, "append", side_effect=OSError("disk full")):
            self.assertEqual(self.run_job(), sr.DONE)
        self.assertIn("event store degraded", self.report())
        self.assertEqual(self.record()["stop"], "terminus")


class OneRunPerSlot(_Repo):
    def test_a_second_run_in_the_same_slot_is_refused(self) -> None:
        release = self.box / "release"
        self.plan([["wait_for", str(release)], ["stop", ["terminus", "done"]]])
        first: list[int] = []
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            thread = threading.Thread(target=lambda: first.append(sr.run_job(self.ws, JOB, now=self.at(0))))
            thread.start()
            try:
                end = time.time() + 60
                while not self.sessions() and time.time() < end:
                    time.sleep(0.05)
                self.assertEqual(len(self.sessions()), 1, "the first run's agent started")
                second = sr.run_job(self.ws, JOB, now=self.at(0) + timedelta(minutes=2))
            finally:
                release.write_text("go", encoding="utf-8")
                thread.join(120)
        self.assertEqual(second, sr.REFUSED)
        self.assertEqual([e["reason"] for e in self.events("run.refused")], ["lock-held"])
        self.assertEqual(first, [sr.DONE])
        self.assertEqual(len(self.sessions()), 1, "the refused run launched nothing")
        self.assertEqual(self.run_job(), sr.DONE, "a slot that already ran does nothing")
        self.assertEqual(len(self.sessions()), 1)

    def test_stale_locks_are_taken_over(self) -> None:
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        fresh = iso(datetime.now(timezone.utc))
        old = iso(datetime.now(timezone.utc) - timedelta(minutes=10 + 16))
        holders = (
            {"pid": gone.pid, "heartbeat": fresh},  # its process is gone
            {"pid": os.getpid(), "heartbeat": old},  # alive, but silent for the budget plus 15 minutes
        )
        for offset, holder in enumerate(holders):
            lock = self.ws / ".loop" / "runs" / JOB / f"{self.slot(offset)}.lock"
            lock.parent.mkdir(parents=True, exist_ok=True)
            lock.write_text(json.dumps({"run_id": self.run_id(offset), "machine": socket.gethostname(),
                                        "host": "cron", "started_at": holder["heartbeat"], "budget_minutes": 10,
                                        "claim": "theirs", **holder}), encoding="utf-8")
            self.assertEqual(self.run_job(offset), sr.DONE)
            self.assertTrue(self.record(offset)["takeover"])
            self.assertFalse(lock.exists())
        self.assertEqual([e["takeover"] for e in self.events("run.started")], [True, True])
        self.assertIn("Took over a stale lock", self.report(1))

    def test_a_branch_already_on_origin_means_the_slot_ran_elsewhere(self) -> None:
        git(self.ws, "push", "-q", "origin", f"main:refs/heads/{self.branch()}")
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual(self.sessions(), [])
        self.assertFalse((self.run_dir() / "wt").exists())


class Refusals(_Repo):
    def test_kill_switch_file_and_env_refuse_before_any_launch(self) -> None:
        switch = self.ws / ".loop" / "AUTOMATION_OFF"
        switch.parent.mkdir(parents=True, exist_ok=True)
        switch.write_text("off\n", encoding="utf-8")
        self.assertEqual(self.run_job(), sr.REFUSED)
        switch.unlink()
        os.environ["LOOP_AUTOMATION"] = "off"
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(self.sessions(), [])
        self.assertFalse(self.run_dir().exists())
        refused = event_store.read(self.ws, "run.refused")
        self.assertEqual([e["payload"]["reason"] for e in refused], ["kill-switch", "kill-switch"])
        self.assertEqual(len({e["idempotency_key"] for e in refused}), 2, "each refusal is its own event")
        del os.environ["LOOP_AUTOMATION"]
        self.assertEqual(self.run_job(), sr.DONE)

    def test_kill_switch_is_checked_again_before_every_session(self) -> None:
        self.write_spec(budget={"minutes": 10, "sessions": 3, "usd": 5})
        self.plan([["touch", str(self.ws / ".loop" / "AUTOMATION_OFF")], ["stop", ["SC6", "context is full"]]])
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(len(self.sessions()), 1)
        self.assertEqual(self.record()["stop"], "refused")
        self.assertEqual(self.report().splitlines()[0], "STOP: refused")

    def test_breaker_trips_after_three_failures_until_reset(self) -> None:
        self.plan([["print", "finished, but never said why"]])
        for offset in range(3):
            self.assertEqual(self.run_job(offset), sr.PARKED)
            self.assertEqual(self.failed_in_a_row(), offset + 1)
        self.assertEqual(self.run_job(3), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "breaker")
        self.assertEqual(len(self.sessions()), 3)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(schedules.main(["--workspace", str(self.ws), "reset", JOB]), 0)
        self.plan([["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(4), sr.DONE)
        self.assertEqual(len(self.sessions()), 4)
        self.assertEqual(self.failed_in_a_row(), 0)

    def test_guard_not_wired_refuses_a_headless_cursor(self) -> None:
        self.write_guard({"hooks": {"PreToolUse": [{"matcher": "Edit", "hooks": [
            {"type": "command", "command": "python scripts/hook_unattended_guard.py"}]}]}})
        git(self.ws, "commit", "-q", "-am", "guard only on edits")
        self.write_spec(tool="cursor")
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "guard-not-wired")
        self.assertEqual(self.sessions(), [])
        self.assertFalse((self.run_dir() / "wt").exists())
        self.assertEqual(self.run_job(dry_run=True), sr.DONE)
        dry = (self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run" / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("would refuse (guard-not-wired)", dry)
        self.write_spec(tool="claude")
        self.assertEqual(self.run_job(1), sr.DONE, "claude runs under the run's own settings file, which wires the guard")
        self.write_spec(tool="codex")
        self.assertEqual(self.run_job(2), sr.DONE, "codex runs in its own sandbox and has no hook file")
        self.assertEqual(len(self.sessions()), 2)

    def test_guard_wired_reads_both_hook_formats(self) -> None:
        command = "python /x/scripts/hook_unattended_guard.py"
        self.assertTrue(sr.guard_wired(json.dumps(GUARD_CONFIG), "claude"))
        self.assertTrue(sr.guard_wired(json.dumps({"hooks": {"preToolUse": [{"command": command}]}}), "cursor"))
        self.assertFalse(sr.guard_wired(json.dumps({"hooks": {"preToolUse": [{"command": "other"}]}}), "cursor"))
        self.assertFalse(sr.guard_wired("not json", "claude"))

    def test_a_run_inside_an_unattended_run_is_refused(self) -> None:
        os.environ["LOOP_UNATTENDED"] = "1"
        self.assertEqual(self.run_job(), sr.REFUSED)
        del os.environ["LOOP_UNATTENDED"]
        marker = self.ws / ".loop" / "session.json"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"mode": "unattended"}), encoding="utf-8")
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual([e["reason"] for e in self.events("run.refused")], ["nested", "nested"])
        self.assertEqual(self.sessions(), [])

    def test_a_job_that_is_off_needs_a_dry_run_or_a_supervised_once(self) -> None:
        self.write_spec(enabled=False)
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "disabled")
        self.assertEqual(self.run_job(once=True), sr.DONE)
        self.assertEqual(len(self.sessions()), 1)

    def test_an_invalid_spec_is_refused(self) -> None:
        self.write_spec(delivery="merge")
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "spec")
        self.assertEqual(self.sessions(), [])


class DryRun(_Repo):
    def test_dry_run_launches_nothing_and_writes_the_report(self) -> None:
        self.write_spec(enabled=False)
        self.assertEqual(self.run_job(dry_run=True), sr.DONE)
        self.assertEqual(self.sessions(), [])
        folder = self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run"
        report = (folder / "REPORT.md").read_text(encoding="utf-8")
        self.assertEqual(report.splitlines()[0], "STOP: dry-run")
        self.assertIn(f"Mode: unattended. Run {JOB}-{self.slot()}-dry-run", report)
        self.assertIn("<prompt>", report)
        self.assertIn("## Delivery", report)
        self.assertIn("- ok: git repository", report)
        self.assertIn("the job is off", report)
        self.assertEqual(schedules.dry_run_report(self.ws, JOB), folder / "REPORT.md")
        self.assertEqual(list((self.ws / ".loop" / "runs" / JOB).glob("*/wt")), [])
        self.assertEqual(git(self.ws, "branch", "--list", "loop/auto/*"), "")
        self.assertFalse((self.ws / ".loop" / "runs" / JOB / "state.json").exists())
        self.assertEqual([e["dry_run"] for e in self.events("run.started")], [True])
        self.assertEqual([e["stop"] for e in self.events("run.ended")], ["dry-run"])
        self.assertEqual(json.loads((folder / "run.json").read_text(encoding="utf-8"))["stop"], "dry-run")


class Sessions(_Repo):
    def test_sc6_starts_another_session_while_budget_lasts(self) -> None:
        self.write_spec(budget={"minutes": 10, "sessions": 3, "usd": 5})
        self.plan([["stop", ["SC6", "context full"]]], [["stop", ["SC6", "context full"]]],
                  [["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(0), sr.DONE)
        self.assertEqual(self.record(0)["sessions"], 3)
        self.plan([["stop", ["SC6", "context full"]]])
        self.assertEqual(self.run_job(1), sr.NOT_YET)
        self.assertEqual((self.record(1)["sessions"], self.record(1)["stop"]), (3, "budget"))
        self.assertEqual(len(self.sessions()), 6)

    def test_any_other_stop_ends_the_run(self) -> None:
        self.write_spec(budget={"minutes": 10, "sessions": 3, "usd": 5})
        self.plan([["stop", ["SC2", "needs a person's call"]]], [["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(), sr.PARKED)
        self.assertEqual((self.record()["sessions"], self.record()["stop"]), (1, "SC2"))
        self.assertIn("needs a person's call", self.report())
        self.assertEqual(len(self.sessions()), 1)
        self.assertEqual(self.failed_in_a_row(), 0, "a stop condition parks; it is not a failure")

    def test_spending_past_the_budget_stops_the_run(self) -> None:
        self.write_spec(budget={"minutes": 10, "sessions": 3, "usd": 3})
        self.plan([["stop", ["SC6", "context full"]], ["cost", 4.25]])
        self.assertEqual(self.run_job(), sr.NOT_YET)
        record = self.record()
        self.assertEqual((record["sessions"], record["stop"], record["usd"]), (1, "budget", 4.25))

    def test_missing_or_unreadable_run_stop_is_unknown_and_a_failure(self) -> None:
        self.plan([["print", "all done, probably"]])
        self.assertEqual(self.run_job(0), sr.PARKED)
        self.plan([["write", [".loop/run_stop.json", "{not json"]]])
        self.assertEqual(self.run_job(1), sr.PARKED)
        self.assertEqual([self.record(n)["stop"] for n in (0, 1)], ["unknown", "unknown"])
        self.assertEqual(self.report(1).splitlines()[0], "STOP: unknown")
        self.assertEqual(self.failed_in_a_row(), 2)

    def test_deadline_kills_the_tree_and_keeps_the_work_as_a_wip_commit(self) -> None:
        self.write_spec(budget={"minutes": 1, "sessions": 2, "usd": 5})
        pidfile = self.box / "child.pid"
        self.plan([["write", ["src/parser.py", "half done\n"]], ["child", str(pidfile)], ["sleep", 120]])
        started = time.monotonic()
        with mock.patch.object(sr, "MINUTE", 8.0):
            self.assertEqual(self.run_job(), sr.NOT_YET)
        self.assertLess(time.monotonic() - started, 90)
        record = self.record()
        self.assertEqual((record["stop"], record["exit"]), ("deadline", 1))
        self.assertEqual(self.report().splitlines()[0], "STOP: deadline")
        resume = (self.run_dir() / "RESUME.md").read_text(encoding="utf-8")
        self.assertIn(self.branch(), resume)
        subject = git(self.ws, "log", "-1", "--format=%s", self.branch())
        self.assertEqual(subject, f"wip: loop run {self.run_id()} paused at deadline")
        files = git(self.ws, "show", "--name-only", "--format=", self.branch()).splitlines()
        self.assertEqual(files, ["src/parser.py"])
        child = int(pidfile.read_text(encoding="utf-8"))
        end = time.time() + 15
        while sr.pid_alive(child) and time.time() < end:
            time.sleep(0.1)
        self.assertFalse(sr.pid_alive(child), "the agent's own child is killed with it")
        self.assertIn("killed at the deadline", (self.run_dir() / "session-1.log").read_text(encoding="utf-8"))
        self.assertNotIn(self.branch(), self.remote_branches(), "a paused run delivers nothing")
        self.assertEqual(self.failed_in_a_row(), 1)

    def test_parked_items_exit_2_with_their_approve_lines(self) -> None:
        self.plan([["park", "origin main"], ["doubt", ["DQ-901", "Which retry policy?"]],
                   ["stop", ["terminus", "done, two things wait for you"]]])
        self.assertEqual(self.run_job(), sr.PARKED)
        report = self.report()
        self.assertRegex(report, r"- action act-[0-9a-f]{12} push origin main \[proposed\]: "
                                 r"loop pending approve act-[0-9a-f]{12}\n")
        self.assertNotIn("loop --workspace", report, "the action was parked in the main workspace")
        self.assertIn("doubt DQ-901", report)
        staged, finished = self.events("run.parked")
        self.assertEqual((staged["run_id"], staged["count"], staged["action"]), (self.run_id(), 1, "push"))
        self.assertEqual((finished["run_id"], finished["count"]), (self.run_id(), 2))
        self.assertEqual(self.failed_in_a_row(), 0, "parked leaves the breaker where it was")

    def test_secrets_never_reach_the_log_or_the_report(self) -> None:
        os.environ["SERVICE_TOKEN"] = "plain-service-value-42"
        self.plan([["print", f"found {TOKEN} in the env"], ["print", "svc=plain-service-value-42"],
                   ["stop", ["SC2", f"blocked: {TOKEN} looks live"]]])
        self.assertEqual(self.run_job(), sr.PARKED)
        log = (self.run_dir() / "session-1.log").read_text(encoding="utf-8")
        self.assertIn("[redacted github token]", log)
        self.assertIn("[redacted $SERVICE_TOKEN]", log)
        written = [log, self.report(), (self.run_dir() / "run.json").read_text(encoding="utf-8"),
                   (self.ws / ".loop" / "events.jsonl").read_text(encoding="utf-8")]
        for text in written:
            self.assertNotIn(TOKEN, text)
            self.assertNotIn("plain-service-value-42", text)


class Delivery(_Repo):
    def test_no_push_without_a_green_test_run_for_the_current_source(self) -> None:
        work = [["write", ["src/parser.py", "x = 1\n"]], ["commit", "fix"]]
        self.plan(work + [["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(0), sr.PARKED)
        self.assertIn("no green `loop test` run", self.report(0))
        self.plan(work + [["test", 1], ["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(1), sr.PARKED)
        self.plan(work + [["test", 0], ["write", ["src/parser.py", "x = 2\n"]], ["commit", "after the test"],
                          ["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(2), sr.PARKED)
        self.assertEqual(self.remote_branches(), {"main"})
        self.assertFalse(any(self.record(n)["delivered"] for n in range(3)))

    def test_branch_delivery_pushes_the_run_branch(self) -> None:
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual(self.remote_branches(), {"main", self.branch()})
        record = self.record()
        self.assertTrue(record["delivered"])
        self.assertTrue(record["evidence"].startswith("V-"))
        self.assertEqual(self.gh_calls(), [])
        self.assertEqual(git(self.ws, "rev-parse", "origin/main", check=False),
                         git(self.ws, "rev-parse", "main"), "the default branch is untouched")

    def test_draft_pr_opens_a_draft_and_never_merges(self) -> None:
        self.write_spec(delivery="draft-pr")
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        [call] = self.gh_calls()
        self.assertEqual(call[:3], ["pr", "create", "--draft"])
        pairs = dict(zip(call[3::2], call[4::2]))
        self.assertEqual((pairs["--base"], pairs["--head"], pairs["--title"]),
                         ("main", self.branch(), f"loop: {JOB} {self.slot()}"))
        self.assertTrue(Path(pairs["--body-file"]).is_file())
        self.assertNotIn("merge", " ".join(call))
        self.assertIn(self.branch(), self.remote_branches())
        self.assertIn("Delivery: draft PR opened", self.report())

    def test_push_branch_refuses_anything_but_a_loop_auto_branch(self) -> None:
        git(self.ws, "branch", "loop/auto/x/1")
        for branch, default in (("main", "main"), ("feature/x", "main"), ("loop/auto/x/1", "loop/auto/x/1")):
            with self.assertRaises(sr.DeliveryError):
                sr.push_branch(self.ws, branch, default)
        self.assertEqual(self.remote_branches(), {"main"})
        self.assertEqual(sr.default_branch(self.ws), "main")

    def test_no_origin_skips_delivery(self) -> None:
        git(self.ws, "remote", "remove", "origin")
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertIn("Delivery: skipped (no origin)", self.report())


class Runs(_Repo):
    def test_a_run_that_never_reported_is_lost(self) -> None:
        now = datetime(2026, 12, 10, 6, 0, tzinfo=timezone.utc)
        root = self.ws / ".loop" / "runs" / JOB
        root.mkdir(parents=True)
        for slot, started in (("20261210T0300Z", now - timedelta(hours=3)), ("20261210T0555Z", now - timedelta(minutes=5))):
            (root / f"{slot}.lock").write_text(json.dumps({"run_id": f"{JOB}-{slot}", "started_at": iso(started),
                                                           "heartbeat": iso(started), "budget_minutes": 60}),
                                               encoding="utf-8")
        event_store.append(self.ws, "run.started", {"run_id": f"{JOB}-20261209T0300Z", "job": JOB,
                                                    "slot": "20261209T0300Z", "budget_minutes": 60,
                                                    "started_at": iso(now - timedelta(days=1))},
                           idempotency_key=f"run:{JOB}-20261209T0300Z:started")
        (root / "20261208T0300Z").mkdir()
        (root / "20261208T0300Z" / "run.json").write_text(json.dumps(
            {"run_id": f"{JOB}-20261208T0300Z", "started_at": iso(now - timedelta(days=2)), "stop": "terminus",
             "exit": 0}), encoding="utf-8")
        states = {row["run_id"]: row["state"] for row in sr.runs_summary(self.ws, now=now)}
        self.assertEqual(states, {f"{JOB}-20261210T0300Z": "lost", f"{JOB}-20261210T0555Z": "running",
                                  f"{JOB}-20261209T0300Z": "lost", f"{JOB}-20261208T0300Z": "ended"})
        recent = sr.runs_summary(self.ws, since=date(2026, 12, 10), now=now)
        self.assertEqual({row["run_id"] for row in recent}, {f"{JOB}-20261210T0300Z", f"{JOB}-20261210T0555Z"})


class Argv(unittest.TestCase):
    def test_headless_commands(self) -> None:
        with mock.patch.dict(os.environ, _clean_env(), clear=True):
            claude = sr.tool_argv("claude", "P")
            self.assertEqual(claude[:7], ["claude", "-p", "P", "--output-format", "json", "--permission-mode",
                                          "acceptEdits"])
            self.assertEqual(claude[7], "--disallowedTools")
            for denied in ("Bash(git push:*)", "Bash(gh pr merge:*)", "Bash(loop pending approve:*)"):
                self.assertIn(denied, claude[8].split(","))
            self.assertEqual(sr.tool_argv("codex", "P"), ["codex", "exec", "--sandbox", "workspace-write", "P"])
            self.assertEqual(sr.tool_argv("cursor", "P"), ["cursor-agent", "-p", "P"])
            os.environ["LOOP_RUN_TOOL"] = json.dumps(["python", "agent.py"])
            self.assertEqual(sr.tool_argv("claude", "P"), ["python", "agent.py", "P"])
            os.environ["LOOP_RUN_TOOL"] = "python agent.py"
            with self.assertRaises(sr.RunRefused):
                sr.tool_argv("claude", "P")


class CommandLine(_Repo):
    def loop(self, *argv: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(CLI), "--workspace", str(self.ws), *argv], text=True,
                              capture_output=True, check=False, encoding="utf-8", errors="replace",
                              env=dict(os.environ))

    def test_round_trip(self) -> None:
        self.assertEqual(self.loop("schedule", "check").returncode, 0)
        dry = self.loop("run", JOB, "--dry-run", "--host", "cron")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertIn("STOP: dry-run", dry.stdout)
        self.assertEqual(self.sessions(), [])
        runs = self.loop("runs", "--json")
        self.assertEqual(runs.returncode, 0, runs.stderr)
        [row] = json.loads(runs.stdout)
        self.assertEqual((row["job"], row["stop"], row["host"]), (JOB, "dry-run", "cron"))
        attended = self.loop("run-stop", "--reason", "terminus")
        self.assertEqual(attended.returncode, 2)
        self.assertFalse((self.ws / ".loop" / "run_stop.json").exists())
        self.assertEqual(self.loop("run-stop", "--reason", "finished").returncode, 2)


if __name__ == "__main__":
    unittest.main()
