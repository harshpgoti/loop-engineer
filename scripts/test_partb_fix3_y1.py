"""Part B fix round 3, section Y1: the runtime.

1. A worker spawned inside a scheduled run leaves the run deliverable. The run's exclude file hides the execution
   runtime's own state (registry, run folders, worktrees, leases), anchored at the workspace and never a product's
   own workers/ or locks/ files; and the runtime checks the checkout before it writes its registry and leases, so
   a workspace inside the checkout no longer makes every spawn refuse itself.
2. A worker merge refused while unattended parks one 'other' note in the main workspace (LOOP_RUN_HOME), naming the
   run, the target and the attended command. The note approves nothing, and a retry finds the same note.
3. The job's stop_at is in the run meta, next to run.job, and in run.json, for the router to enforce.
4. The no-test-command refusal names test.command in the main workspace's .loop/dev_config.json.
5. An allow rule that would start another coding agent is refused by `loop schedule check`.

Synthetic data in temporary folders only; nothing touches the network.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as guard_rules  # noqa: E402
import pending_writes as pw  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
from execution_runtime import RUN_ID_GLOB, STATE_PATTERNS, ExecutionError, ExecutionRuntime  # noqa: E402
from test_partb_fix2_x1 import FIX, STOP, _Product  # noqa: E402
from test_scheduled_run import JOB, git  # noqa: E402

ACT = re.compile(r"act-[0-9a-f]{12}")
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")

# The round-2 fake agent, plus: the run id a `loop worker spawn` prints is kept, and "{rid}" in a later step's
# arguments stands for it; "meta" keeps what .loop/session.json holds while the run is on.
AGENT = r'''
import json, os, re, subprocess, sys
from pathlib import Path

scripts = os.environ["FAKE_SCRIPTS"]
trail = {"brief": {}, "steps": [], "meta": None, "rid": ""}
prompt = sys.argv[-1]
named = re.fullmatch(r"Read (\S+) and (\S+) first\.", (prompt.splitlines() or [""])[0])
trail["brief"] = {path: Path(path).is_file() for path in (named.groups() if named else ())}


def run(argv):
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    trail["steps"].append({"run": argv[1:], "code": done.returncode, "out": (done.stdout + done.stderr)[-3000:]})
    return done


try:
    for op, *args in json.loads(os.environ["FAKE_STEPS"]):
        args = [arg.replace("{rid}", trail["rid"] or "no-worker") for arg in args]
        if op == "write":
            Path(args[0]).parent.mkdir(parents=True, exist_ok=True)
            Path(args[0]).write_text(args[1], encoding="utf-8")
        elif op == "replace":
            path = Path(args[0])
            path.write_text(path.read_text(encoding="utf-8").replace(args[1], args[2]), encoding="utf-8")
        elif op == "meta":
            trail["meta"] = json.loads(Path(".loop/session.json").read_text(encoding="utf-8"))
        elif op == "loop":
            done = run([sys.executable, os.path.join(scripts, "loop_cli.py"), *args])
            hit = re.search(r'"run_id": "(run-[0-9a-f]{12})"', done.stdout)
            if args[:2] == ["worker", "spawn"] and hit:
                trail["rid"] = hit.group(1)
        elif op == "git":
            run(["git", *args])
finally:
    Path(os.environ["FAKE_TRAIL"]).write_text(json.dumps(trail, indent=1), encoding="utf-8")
'''

TASKS = ("version: 1\n\ntasks:\n  - id: TASK-001\n    title: Make add add\n    status: pending\n"
         "    acceptance:\n      - add(2, 3) is 5\n")
WORKER = json.dumps([sys.executable, "-c", "pass"])
SPAWN = ["loop", "worker", "spawn", "TASK-001", "--repository", ".", "--delivery-mode", "local-only",
         "--command-json", WORKER]
COMMIT = (["git", "add", "-A"], ["git", "commit", "-q", "-m", "fix: add adds"])


def _clean_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1")
    return env


class _Run(_Product):
    """The round-2 product (a real test command in the main workspace only), with a task a worker can take."""

    def setUp(self) -> None:
        super().setUp()
        agent = self.box / "y1_agent.py"
        agent.write_text(AGENT, encoding="utf-8")
        os.environ["LOOP_RUN_TOOL"] = json.dumps([sys.executable, str(agent)])
        (self.ws / "TASKS.yml").write_text(TASKS, encoding="utf-8")
        git(self.ws, "add", "TASKS.yml")
        git(self.ws, "commit", "-q", "-m", "a task")
        git(self.ws, "push", "-q", "origin", "main")

    def notes(self) -> list[dict]:
        return [row for row in pw.list_actions(self.ws) if row["action"] == "other"]


# ---------------------------------------------------------------------------- item 1


class WorkerStateInARun(_Run):
    """Y1 item 1, end to end: in round 2 the spawn was refused ("primary checkout is dirty") and the registry it
    left behind voided the evidence and blocked the delivery."""

    def test_a_worker_spawned_in_the_run_leaves_the_run_deliverable(self) -> None:
        self.steps(["brief"], FIX, ["loop", "test"], *COMMIT, SPAWN, ["git", "add", "-A"],
                   ["git", "status", "--porcelain", "--untracked-files=all"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertEqual(self.step("worker", "spawn")["code"], 0, self.context())
        self.assertRegex(self.trail()["rid"], r"^run-[0-9a-f]{12}$")
        self.assertEqual(self.step("status", "--porcelain")["out"].strip(), "", "the agent's git sees no worker state")
        wt = self.run_dir() / "wt"
        self.assertTrue((wt / "workers" / "registry.json").is_file())
        self.assertTrue((wt / "workers" / "worktrees" / self.trail()["rid"] / ".git").exists())
        self.assertTrue((wt / "locks" / "delivery.lock").is_file())
        self.assertEqual(len(list((wt / "locks").glob("task-*.lock"))), 1)
        self.assertTrue(self.record()["evidence"], self.context())
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())

    def test_a_products_own_workers_and_locks_files_are_still_its_work(self) -> None:
        own = ["locks/README.md", "locks/task-list.md", "workers/handler.py", "workers/run-book.md",
               "workers/worktrees.md"]
        self.steps(["brief"], FIX, *(["write", name, "the product's own\n"] for name in own), ["loop", "test"],
                   *COMMIT, STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertEqual(self.delivered(), sorted([*own, "src/app.py"]), self.context())


class ExcludePatterns(unittest.TestCase):
    """Y1 item 1: the worker lines of the run's exclude file, read by git itself."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()

    def exclude(self, rel: str) -> Path:
        run = types.SimpleNamespace(rel=rel, repo=None, run_dir=self.root / "run")
        return sr._write_exclude(run)  # noqa: SLF001

    def test_the_runtime_patterns_are_anchored_at_the_workspace(self) -> None:
        lines = self.exclude("apps/web").read_text(encoding="utf-8").splitlines()
        for pattern in ("workers/registry.json", f"workers/{RUN_ID_GLOB}/", f"workers/worktrees/{RUN_ID_GLOB}/",
                        "locks/task-*.lock", "locks/delivery.lock"):
            with self.subTest(pattern=pattern):
                self.assertIn(pattern, STATE_PATTERNS)
                self.assertIn(f"/apps/web/{pattern}", lines)
        self.assertFalse([line for line in lines if line.lstrip("/").startswith(("workers", "locks"))],
                         "nothing is left unanchored")
        self.assertNotIn("/apps/web/workers/", lines, "never the whole folder")
        self.assertNotIn("/apps/web/locks/", lines, "never the whole folder")

    def test_git_hides_the_runtimes_files_and_shows_the_products(self) -> None:
        repo = self.root / "repo"
        git(self.root, "init", "-q", str(repo))
        rid = "run-0123456789ab"
        hidden = ["workers/registry.json", f"workers/{rid}/meta.json", f"workers/{rid}/inbox/000001.msg",
                  f"workers/worktrees/{rid}/src/app.py", "workers/actions.jsonl", "workers/dispatch.json",
                  "locks/task-task-001.lock", "locks/delivery.lock"]
        shown = ["workers/handler.py", "workers/run-book.md", "workers/run-notes/x.md", "workers/run-0123/x",
                 "workers/policy.json", "locks/README.md", "locks/task-001.txt", "sub/workers/registry.json",
                 "sub/locks/delivery.lock", f"sub/workers/{rid}/meta.json"]
        for name in hidden + shown:
            (repo / name).parent.mkdir(parents=True, exist_ok=True)
            (repo / name).write_text("x\n", encoding="utf-8")
        path = self.exclude(".")
        seen = git(repo, "-c", f"core.excludesFile={path.as_posix()}", "status", "--porcelain", "--untracked-files=all")
        listed = sorted(line[3:] for line in seen.splitlines())
        self.assertEqual(listed, sorted(shown))


class AttendedSpawnOrder(unittest.TestCase):
    """Y1 item 1, the runtime's own order: it saved its registry before the checkout's dirty check, so a workspace
    inside the checkout refused every spawn as dirty. Attended, nothing else changes."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        git(Path(tmp.name), "init", "-q", str(self.repo))
        for key, value in (("user.email", "loop@example.invalid"), ("user.name", "Loop Test"),
                           ("commit.gpgsign", "false")):
            git(self.repo, "config", key, value)
        (self.repo / "README.md").write_text("base\n", encoding="utf-8")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-q", "-m", "base")

    def test_a_workspace_inside_the_checkout_does_not_refuse_its_own_spawn(self) -> None:
        run = ExecutionRuntime(self.repo).prepare("TASK-1", "delivery", self.repo, "t", ["a"], delivery_mode="local-only")
        self.assertTrue((Path(run["worktree"]) / ".git").exists())
        self.assertEqual(run["state"], "created")
        self.assertTrue((self.repo / "workers" / "registry.json").is_file())

    def test_a_dirty_checkout_is_refused_before_anything_is_written(self) -> None:
        (self.repo / "work.txt").write_text("uncommitted\n", encoding="utf-8")
        with self.assertRaisesRegex(ExecutionError, "primary checkout is dirty"):
            ExecutionRuntime(self.repo).prepare("TASK-1", "delivery", self.repo, "t", ["a"])
        self.assertFalse((self.repo / "workers").exists(), "no registry or run folder is left behind")
        self.assertFalse((self.repo / "locks").exists(), "no lease is left behind")


# ---------------------------------------------------------------------------- item 2


class _RunWorkspace(unittest.TestCase):
    """A main workspace and a run worktree under its run folders, as the runner lays them out. The worker runtime
    keeps its state in the worktree's ignored .loop/wk, so only the merge path is under test here."""

    RUN = "nightly-20261211T0300Z"

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.home = self.root / "home"
        self.wt = self.home / ".loop" / "runs" / "nightly" / "20261211T0300Z" / "wt"
        self.wt.mkdir(parents=True)
        git(self.root, "init", "-q", str(self.wt))
        for key, value in (("user.email", "loop@example.invalid"), ("user.name", "Loop Test"),
                           ("commit.gpgsign", "false")):
            git(self.wt, "config", key, value)
        (self.wt / ".gitignore").write_text(".loop/\n", encoding="utf-8")
        (self.wt / "README.md").write_text("base\n", encoding="utf-8")
        git(self.wt, "add", "-A")
        git(self.wt, "commit", "-q", "-m", "base")
        self.branch = git(self.wt, "rev-parse", "--abbrev-ref", "HEAD")
        self.data = self.wt / ".loop" / "wk"
        self.runtime = ExecutionRuntime(self.data)

    def unattended(self):
        return mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": self.RUN, "LOOP_RUN_JOB": "nightly",
                                            "LOOP_RUN_SLOT": "20261211T0300Z", "LOOP_RUN_HOME": str(self.home)})

    def ready(self, task: str, mode: str) -> tuple[dict, str]:
        delivery = self.runtime.prepare(task, "delivery", self.wt, task, ["land"], delivery_mode=mode, executor="builder")
        worktree = Path(delivery["worktree"])
        (worktree / "README.md").write_text("worker change\n", encoding="utf-8")
        git(worktree, "commit", "-q", "-am", "worker change")
        validation = self.runtime.start_validation(delivery["run_id"], "reviewer")
        self.runtime.submit_validation(validation["run_id"], "pass", "pass", "pass")
        return delivery, git(worktree, "rev-parse", "HEAD")

    def notes(self) -> list[dict]:
        return [row for row in pw.list_actions(self.home) if row["action"] == "other"]


class RefusedMergeParksANote(_RunWorkspace):
    def test_a_refused_local_merge_parks_one_note_in_the_main_workspace(self) -> None:
        delivery, head = self.ready("TASK-1", "local-only")
        rid, before = delivery["run_id"], git(self.wt, "rev-parse", self.branch)
        with self.unattended():
            with self.assertRaisesRegex(ExecutionError, rf"refused in an unattended run \(run {self.RUN}\)") as first:
                self.runtime.merge_local(rid, self.branch)
            with self.assertRaises(ExecutionError) as again:
                self.runtime.merge_local(rid, self.branch)
        [note] = self.notes()
        self.assertEqual(ACT.findall(str(first.exception)), [note["id"]], "the refusal names what it parked")
        self.assertEqual(ACT.findall(str(again.exception)), [note["id"]], "a retry finds the same note")
        command = shlex.join(["loop", "--workspace", self.data.as_posix(), "worker", "merge-local", rid,
                              "--target", self.branch])
        self.assertEqual((note["status"], note["run_id"], note["subject"], note["command"]),
                         ("proposed", self.RUN, f"merge worker {rid} into {self.branch}", command))
        for words in (self.RUN, rid, delivery["branch"], head[:12], self.branch, "attended", "approves nothing"):
            self.assertIn(words, note["reason"])
        self.assertEqual(note["evidence"], [f"head:{head}"])
        self.assertIn(f"parked {note['id']}: a person runs `{command}` attended", str(first.exception))
        self.assertFalse((self.data / ".loop" / "pending").exists(), "the note is in the main workspace only")
        self.assertEqual([row for row in pw.list_actions(self.home) if row["action"] == "worker-merge"], [])
        self.assertEqual(before, git(self.wt, "rev-parse", self.branch))

        # The note approves nothing: approved, it still leaves the merge to a worker-merge approval of its own.
        pw.approve_action(self.home, note["id"])
        with self.assertRaisesRegex(ExecutionError, "merge needs a person's approval: loop pending approve act-"):
            self.runtime.merge_local(rid, self.branch)
        self.assertEqual(before, git(self.wt, "rev-parse", self.branch))

    def test_a_refused_github_merge_parks_a_note_and_never_reaches_gh(self) -> None:
        delivery, head = self.ready("TASK-GH", "direct-pr")
        calls = self.root / "gh-calls.jsonl"
        fake = self.root / "gh.py"
        fake.write_text("import json, sys\n"
                        f"open({str(calls)!r}, 'a').write(json.dumps(sys.argv[1:]) + '\\n')\n", encoding="utf-8")
        with self.unattended():
            with self.assertRaisesRegex(ExecutionError, r"refused in an unattended run.*parked act-") as refused:
                self.runtime.merge_github(delivery["run_id"], "7", gh=[sys.executable, str(fake)])
        self.assertFalse(calls.exists(), "an unattended merge never reaches gh")
        [note] = self.notes()
        self.assertIn(note["id"], str(refused.exception))
        self.assertEqual(note["subject"], f"merge worker {delivery['run_id']} into PR 7")
        self.assertTrue(note["command"].endswith(f"worker merge-github {delivery['run_id']} --pr 7"), note["command"])
        self.assertIn("approves nothing", note["reason"])

    def test_attended_nothing_is_parked_but_the_merge_approval(self) -> None:
        delivery, _ = self.ready("TASK-ATT", "local-only")
        with self.assertRaisesRegex(ExecutionError, "merge needs a person's approval"):
            self.runtime.merge_local(delivery["run_id"], self.branch)
        self.assertEqual(self.notes(), [])
        self.assertEqual([row["action"] for row in pw.list_actions(self.data)], ["worker-merge"])


class RefusedMergeInARun(_Run):
    """Y1 item 2, end to end: the note shows up in the main workspace's `loop pending list`."""

    def test_the_merge_note_reaches_the_main_workspace_and_the_report(self) -> None:
        wk = ".loop/wk"
        spawn = ["loop", "worker", "spawn", "TASK-001", "--workspace", wk, "--repository", ".",
                 "--delivery-mode", "local-only", "--command-json", WORKER]
        merge = ["loop", "worker", "merge-local", "{rid}", "--workspace", wk, "--target", "main"]
        self.steps(["brief"], FIX, ["loop", "test"], *COMMIT, ["write", f"{wk}/TASKS.yml", TASKS], spawn, merge, merge,
                   STOP)
        self.assertEqual(self.run_job(), sr.PARKED, self.context())
        rid = self.trail()["rid"]
        self.assertTrue(rid, self.context())
        tries = [step for step in self.trail()["steps"] if "merge-local" in step["run"]]
        self.assertEqual([step["code"] for step in tries], [2, 2])
        [note] = self.notes()
        self.assertEqual([ACT.findall(step["out"]) for step in tries], [[note["id"]], [note["id"]]])
        self.assertEqual((note["run_id"], note["subject"]), (self.run_id(), f"merge worker {rid} into main"))
        self.assertIn(f"worker merge-local {rid} --target main", note["command"])
        listed = subprocess.run([sys.executable, str(SCRIPTS / "loop_cli.py"), "--workspace", str(self.ws), "pending",
                                 "list"], capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertIn(f"action {note['id']} other merge worker {rid} into main", listed.stdout)
        self.assertIn(f"parked by run: {self.run_id()}", listed.stdout)
        self.assertIn(note["id"], self.report().split("## Parked for a person", 1)[1])
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())


# ---------------------------------------------------------------------------- item 3


class StopAtInTheRunMeta(_Run):
    def test_the_jobs_stop_at_is_next_to_the_job_in_the_meta_and_in_run_json(self) -> None:
        self.steps(["brief"], ["meta"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        meta = self.trail()["meta"]
        self.assertEqual(meta["mode"], "unattended")
        self.assertEqual(meta["run"], {"id": self.run_id(), "job": JOB, "slot": self.slot(), "stop_at": "review"})
        self.assertEqual(self.record()["stop_at"], "review")


# ---------------------------------------------------------------------------- item 4


class NoTestCommandMessage(_Run):
    def test_the_refusal_names_the_main_workspaces_dev_config(self) -> None:
        self.dev_config({"lint": {"command": self.lint}})
        self.assertEqual(self.run_job(dry_run=True), sr.DONE)
        report = (self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run" / "REPORT.md").read_text(encoding="utf-8")
        [line] = [line for line in report.splitlines() if "would refuse (no-test-command)" in line]
        self.assertIn("the main workspace's .loop/dev_config.json names no test.command", line)
        self.assertIn(f"set test.command in {(self.ws / '.loop' / 'dev_config.json').as_posix()}", line)
        self.assertNotIn("loop dev", line)


# ---------------------------------------------------------------------------- item 5


NESTED = ("Bash(claude:*)", "Bash(claude -p fix:*)", "Bash(claude)", "Bash(codex:*)", "Bash(codex exec:*)",
          "Bash(codex exec fix the tests)", "Bash(cursor-agent:*)", "Bash(cursor-agent -p x)", "Bash(npx claude:*)",
          "Bash(npx -y claude -p x)", "Bash(npx @anthropic-ai/claude-code:*)", "Bash(npx @anthropic-ai/claude-code -p x)",
          "Bash(npx @anthropic-ai/claude-code@latest:*)", "Bash(npx --package=@anthropic-ai/claude-code claude:*)",
          "Bash(bunx claude:*)", "Bash(bunx @anthropic-ai/claude-code:*)", "Bash(pnpm dlx claude:*)",
          "Bash(pnpm dlx @anthropic-ai/claude-code:*)", "Bash(pnpm dlx:*)", "Bash(npx cl*)", "Bash(npx @anthropic-ai/*)",
          "Bash(env claude -p x)", "Bash(timeout 60 codex exec x)", "Bash(node_modules/.bin/claude -p x)",
          "Bash(claude.exe -p x)", "PowerShell(codex exec:*)")
NOT_AGENTS = ("Bash(claude --version)", "Bash(codex --help)", "Bash(npx prettier --check:*)",
              "Bash(pnpm dlx prettier:*)", "Bash(bunx vitest run:*)", "Bash(python -m pytest:*)",
              "Bash(grep -r claude src)", "Bash(git log --author=codex:*)", "Bash(loop test:*)")


class NestedAgentAllowRules(unittest.TestCase):
    def test_a_rule_that_starts_another_agent_is_refused(self) -> None:
        for rule in NESTED:
            with self.subTest(rule=rule):
                self.assertTrue(sr.allow_rule_problem(rule))
                spec = _spec_with_allow([rule])
                self.assertTrue([p for p in schedules.check(spec) if "allow" in p and rule in p], schedules.check(spec))

    def test_the_message_names_the_agent(self) -> None:
        self.assertIn("could start codex, another coding agent", sr.allow_rule_problem("Bash(codex exec:*)"))
        self.assertIn("could start claude-code", sr.allow_rule_problem("Bash(npx @anthropic-ai/claude-code:*)"))

    def test_rules_that_start_no_agent_still_pass(self) -> None:
        for rule in NOT_AGENTS:
            with self.subTest(rule=rule):
                self.assertEqual(sr.allow_rule_problem(rule), "")
        self.assertEqual(schedules.check(_spec_with_allow(list(NOT_AGENTS))), [])

    def test_the_agent_names_are_the_guards(self) -> None:
        self.assertEqual(sr.AGENT_CLIS, frozenset(guard_rules.AGENT_CLIS))
        self.assertEqual(sr.AGENT_SAFE, frozenset(guard_rules.AGENT_SAFE))


def _spec_with_allow(rules: list[str]) -> dict:
    spec = json.loads((SCRIPTS.parent / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
    spec["jobs"][0]["allow"] = rules
    return spec


if __name__ == "__main__":
    unittest.main()
