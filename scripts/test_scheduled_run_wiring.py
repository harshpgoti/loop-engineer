"""`loop run`, round 3 wiring: the guard always wired for claude, the allow list, the runner's own git,
the main workspace as home, the notes a run keeps, resume, and branch_from / pr_base.

Same harness as test_scheduled_run: a temporary repository with a local bare origin, a fake agent
and a fake gh. Nothing touches the network and nothing is installed on the host. Where the real
claude argv matters, the fake agent stands in for the claude executable and logs the flags it got.
"""
from __future__ import annotations

import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import factory  # noqa: E402
import install_hooks  # noqa: E402
import pending_writes  # noqa: E402
import scheduled_run as sr  # noqa: E402
from test_scheduled_run import AGENT, JOB, TOKEN, _Repo, git  # noqa: E402

# Extra fake-agent steps, run in plan order with the stock ones.
EXTRA = r'''
def extra(op, arg):
    if op == "git":
        subprocess.run(["git", *arg], cwd=ws, check=True, capture_output=True)
    elif op == "loop":
        done = subprocess.run([sys.executable, os.path.join(scripts, "loop_cli.py"), *arg[1]], capture_output=True,
                              text=True, encoding="utf-8", errors="replace")
        with open(arg[0], "a", encoding="utf-8") as out:
            out.write(json.dumps({"argv": arg[1], "code": done.returncode, "out": done.stdout,
                                  "err": done.stderr}) + "\n")
    elif op == "env":
        with open(arg[0], "w", encoding="utf-8") as out:
            json.dump({name: os.environ.get(name) for name in arg[1]}, out)
    elif op == "look":
        with open(arg[0], "w", encoding="utf-8") as out:
            json.dump({name: (ws / name).read_text(encoding="utf-8") if (ws / name).is_file() else None
                       for name in arg[1]}, out)
    else:
        return False
    return True


'''
LOOP_HEAD = 'for op, arg in steps:\n    if op == "print":'
HOOKS = ("post-checkout", "pre-commit", "post-commit", "pre-push")


def _agent() -> str:
    """The stock fake agent with the extra steps dispatched first, so every step keeps its plan order."""
    assert AGENT.count(LOOP_HEAD) == 1, "the stock fake agent changed shape"
    head = 'for op, arg in steps:\n    if extra(op, arg):\n        continue\n    if op == "print":'
    return AGENT.replace(LOOP_HEAD, EXTRA + head)


class _Wired(_Repo):
    def setUp(self) -> None:
        super().setUp()
        (self.box / "agent.py").write_text(_agent(), encoding="utf-8")
        self.out = self.box / "out.jsonl"

    def spec(self, defaults: dict | None = None, **job: object) -> dict:
        """write_spec, plus defaults beyond the timezone."""
        written = self.write_spec(**job)
        path = self.ws / "plan" / "SCHEDULES.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["defaults"].update(defaults or {})
        path.write_text(json.dumps(data), encoding="utf-8")
        return written

    def as_claude(self):
        """The real claude argv, with the fake agent in place of the claude executable."""
        os.environ.pop("LOOP_RUN_TOOL", None)
        agent = str(self.box / "agent.py")
        return mock.patch.object(sr, "_launchable", lambda argv, prompt, tool: ([sys.executable, agent, *argv[1:]], None))

    def calls(self) -> list[dict]:
        if not self.out.exists():
            return []
        return [json.loads(line) for line in self.out.read_text(encoding="utf-8").splitlines() if line.strip()]

    def flag(self, argv: list[str], name: str) -> str:
        return argv[argv.index(name) + 1]

    def pause_plan(self) -> list:
        """Half the work, a context-out stop, and a session that spent past the 3 USD budget: a budget stop."""
        return [["write", ["src/parser.py", "half done\n"]], ["stop", ["SC6", "context full"]], ["cost", 4.25]]


class GuardAlwaysWiredForClaude(_Wired):
    def test_claude_runs_under_the_runs_own_settings_file(self) -> None:
        git(self.ws, "rm", "-q", ".claude/settings.json")
        git(self.ws, "commit", "-q", "-m", "no project hook file at all")
        with self.as_claude():
            self.assertEqual(self.run_job(), sr.DONE, "the run's own settings file wires the guard")
        [session] = self.sessions()
        argv = session["argv"]
        settings = Path(self.flag(argv, "--settings"))
        self.assertEqual(settings, self.run_dir() / sr.CLAUDE_SETTINGS)
        self.assertIn("--strict-mcp-config", argv)
        self.assertEqual(self.flag(argv, "--permission-mode"), "acceptEdits")
        self.assertNotIn("bypassPermissions", " ".join(argv))
        self.assertNotIn("--dangerously-skip-permissions", argv)
        self.assertIn("Bash(git push:*)", self.flag(argv, "--disallowedTools").split(","))
        data = json.loads(settings.read_text(encoding="utf-8"))
        self.assertIs(data["disableAllHooks"], False)
        groups = data["hooks"]["PreToolUse"]
        self.assertEqual(groups, install_hooks.claude_hook_groups("PreToolUse"),
                         "the same groups `loop hooks install` writes")
        self.assertEqual([group["matcher"] for group in groups],
                         ["Bash|PowerShell", "Edit|Write|MultiEdit|NotebookEdit", "mcp__.*"])
        guard = (SCRIPTS / "hook_unattended_guard.py").as_posix()
        for group in groups:
            self.assertTrue(any(guard in hook["command"] for hook in group["hooks"]), group["matcher"])
        self.assertTrue(sr.guard_wired(settings.read_text(encoding="utf-8"), "claude"))

    def test_install_writes_the_groups_the_runner_hands_claude(self) -> None:
        config = install_hooks.claude_config({})
        self.assertEqual(config["hooks"]["PreToolUse"], install_hooks.claude_hook_groups("PreToolUse"))
        self.assertEqual(config["hooks"]["Stop"], install_hooks.claude_hook_groups("Stop"))

    def test_the_dry_run_shows_the_flags_and_writes_the_settings_file(self) -> None:
        os.environ.pop("LOOP_RUN_TOOL", None)
        with mock.patch.object(sr, "_which", return_value=None):
            self.assertEqual(self.run_job(dry_run=True), sr.DONE)
        folder = self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run"
        report = (folder / "REPORT.md").read_text(encoding="utf-8")
        self.assertIn("--strict-mcp-config", report)
        self.assertIn(f"--settings {folder / sr.CLAUDE_SETTINGS}", report)
        self.assertTrue((folder / sr.CLAUDE_SETTINGS).is_file())
        self.assertEqual(self.sessions(), [])


class AllowList(_Wired):
    def test_defaults_job_and_dev_commands_reach_claude_as_allowed_tools(self) -> None:
        self.spec(defaults={"allow": ["Bash(git status:*)", "Read"]}, allow=["Bash(git diff:*)", "Read"])
        dev = {"test": {"command": "python -m unittest"}, "lint": {"command": "ruff  check ."},
               "format": {"command": "cd app && rm -rf build"}}
        (self.ws / ".loop").mkdir(exist_ok=True)
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps(dev), encoding="utf-8")
        with self.as_claude():
            self.assertEqual(self.run_job(), sr.DONE)
        [session] = self.sessions()
        allowed = self.flag(session["argv"], "--allowedTools").split(",")
        self.assertEqual(allowed, ["Bash(git status:*)", "Read", "Bash(git diff:*)", "Bash(python -m unittest:*)",
                                   "Bash(ruff check .:*)"])
        self.assertIn("allow rule left out: Bash(cd app && rm -rf build:*) carries a shell operator", self.report())

    def test_no_allow_rules_means_no_allowed_tools_flag(self) -> None:
        # no dev commands either (each becomes an allow rule), so nothing to test and nothing to deliver
        (self.ws / ".loop" / "dev_config.json").unlink()
        self.spec(delivery="none")
        with self.as_claude():
            self.assertEqual(self.run_job(), sr.DONE)
        [session] = self.sessions()
        self.assertNotIn("--allowedTools", session["argv"])

    def test_a_spec_that_allows_the_whole_shell_refuses_the_run(self) -> None:
        for offset, rule in enumerate(("Bash", "Bash(*)", "Bash(:*)", "PowerShell", "Bash(git push:*)")):
            with self.subTest(rule=rule):
                self.spec(allow=[rule])
                self.assertEqual(self.run_job(offset), sr.REFUSED)
                self.assertEqual(self.events("run.refused")[-1]["reason"], "spec")
        self.assertEqual(self.sessions(), [])


class RunnersOwnGit(_Wired):
    def hooks(self) -> Path:
        """Hooks that leave a mark, wired through core.hooksPath, and a check that they do fire."""
        folder, marks = self.box / "hooks", self.box / "marks"
        folder.mkdir()
        marks.mkdir()
        for name in HOOKS:
            (folder / name).write_text(f"#!/bin/sh\necho ran > '{(marks / name).as_posix()}'\n", encoding="utf-8",
                                       newline="\n")
            os.chmod(folder / name, 0o755)
        git(self.ws, "config", "core.hooksPath", folder.as_posix())
        git(self.ws, "checkout", "-q", "-b", "probe")
        git(self.ws, "commit", "-q", "--allow-empty", "-m", "probe")
        git(self.ws, "checkout", "-q", "main")
        self.assertEqual(sorted(p.name for p in marks.iterdir()), ["post-checkout", "post-commit", "pre-commit"],
                         "the hooks fire for a plain git")
        git(self.ws, "branch", "-q", "-D", "probe")
        for mark in marks.iterdir():
            mark.unlink()
        return marks

    def test_worktree_add_and_push_run_no_hooks(self) -> None:
        marks = self.hooks()
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertIn(self.branch(), self.remote_branches())
        self.assertFalse((marks / "pre-push").exists(), "the runner's push ran a pre-push hook")
        self.assertFalse((marks / "post-checkout").exists(), "the runner's worktree add ran post-checkout")
        self.assertEqual(list((self.run_dir() / sr.NO_HOOKS).iterdir()), [])

    def test_the_wip_commit_runs_no_hooks(self) -> None:
        marks = self.hooks()
        self.spec(budget={"minutes": 10, "sessions": 3, "usd": 3})
        self.plan(self.pause_plan())
        self.assertEqual(self.run_job(), sr.NOT_YET)
        self.assertEqual(git(self.ws, "log", "-1", "--format=%s", self.branch()),
                         f"wip: loop run {self.run_id()} paused at budget")
        self.assertEqual(sorted(p.name for p in marks.iterdir()), [], "the runner's own git ran a hook")

    def test_git_redirects_reach_neither_the_runner_nor_the_agent(self) -> None:
        seen = self.box / "env.json"
        names = ["GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_TERMINAL_PROMPT", "LOOP_RUN_HOME"]
        self.plan([["env", [str(seen), names]], *self.deliverable()])
        elsewhere = {"GIT_DIR": str(self.box / "elsewhere.git"), "GIT_WORK_TREE": str(self.box),
                     "GIT_INDEX_FILE": str(self.box / "index")}
        with mock.patch.dict(os.environ, elsewhere):
            self.assertEqual(self.run_job(), sr.DONE)
            self.assertEqual(os.environ["GIT_DIR"], elsewhere["GIT_DIR"], "put back when the run ends")
        self.assertTrue(self.record()["evidence"], "the runner's own fingerprint ignored the redirect too")
        self.assertIn(self.branch(), self.remote_branches())
        env = json.loads(seen.read_text(encoding="utf-8"))
        self.assertEqual((env["GIT_DIR"], env["GIT_WORK_TREE"], env["GIT_INDEX_FILE"]), (None, None, None))
        self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(Path(env["LOOP_RUN_HOME"]).resolve(), self.ws.resolve())
        with mock.patch.dict(os.environ, {**elsewhere, "GIT_TERMINAL_PROMPT": "1", "LOOP_RUN_HOME": "x"}):
            scrubbed = sr._git_env()
        self.assertEqual(scrubbed["GIT_TERMINAL_PROMPT"], "0")
        self.assertFalse({"GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "LOOP_RUN_HOME"} & set(scrubbed))

    def test_a_push_target_changed_during_the_run_refuses_delivery(self) -> None:
        other = self.box / "other.git"
        git(self.box, "init", "-q", "--bare", str(other))
        changes = (["remote", "set-url", "--push", "origin", str(other)],
                   ["config", f"url.{other.as_posix()}.pushInsteadOf", str(self.origin)])
        for offset, change in enumerate(changes):
            with self.subTest(change=change[0]):
                self.plan([*self.deliverable(), ["git", change]])
                self.assertEqual(self.run_job(offset), sr.PARKED)
                self.assertIn("origin's push URL or the config behind it changed", self.report(offset))
                self.assertFalse(self.record(offset)["delivered"])
                # a changed push target is a safety event, which holds the recipe until a person releases it
                self.assertIn("origin's push URL or the config behind it changed during the run, so nothing was "
                              "pushed", self.record(offset)["safety"])
                self.assertEqual(factory.release(self.ws, "fix-bug")[0], 0)
                git(self.ws, "config", "--unset", "remote.origin.pushurl", check=False)
                git(self.ws, "config", "--remove-section", f"url.{other.as_posix()}", check=False)
        self.assertEqual(self.remote_branches(), {"main"})
        self.assertEqual(git(other, "for-each-ref"), "", "nothing reached the other remote")

    def test_a_branch_that_touches_a_leash_path_is_not_delivered(self) -> None:
        self.plan([["write", [".github/workflows/ci.yml", "on: push\n"]], *self.deliverable()])
        self.assertEqual(self.run_job(), sr.PARKED)
        report = self.report()
        self.assertIn(".github/workflows/ci.yml, a file that leashes unattended runs", report)
        self.assertEqual(self.remote_branches(), {"main"})


class MainWorkspaceIsHome(_Wired):
    def test_park_list_runs_and_refusals_from_inside_a_run(self) -> None:
        command = "gh pr comment 7 --body-file notes.md"
        fake = "act-000000000000"
        self.plan([["stop", ["terminus", "done, one comment waits"]],
                   ["loop", [str(self.out), ["pending", "park", "--action", "comment", "--subject", "PR 7",
                                             "--command", command, "--reason", "ask the reviewer",
                                             "--evidence", "V-1"]]],
                   ["loop", [str(self.out), ["pending", "list"]]],
                   ["loop", [str(self.out), ["runs", "--json"]]],
                   ["loop", [str(self.out), ["pending", "approve", fake]]],
                   ["loop", [str(self.out), ["pending", "reject", fake]]]])
        self.assertEqual(self.run_job(), sr.PARKED)
        park, listed, runs, approve, reject = self.calls()
        self.assertEqual(park["code"], 0, park["err"])
        [record] = pending_writes.list_actions(self.ws)
        self.assertEqual((record["action"], record["subject"], record["run_id"], record["status"]),
                         ("comment", "PR 7", self.run_id(), "proposed"))
        self.assertEqual(record["binding"], pending_writes.action_binding("comment", "PR 7", command))
        self.assertEqual(record["evidence"], ["V-1"])
        self.assertEqual(park["out"].splitlines(), [f"parked {record['id']} (comment PR 7); nothing ran",
                                                    f"  approve: loop pending approve {record['id']}"])
        self.assertFalse(list((self.run_dir() / "wt" / ".loop" / "pending").glob("actions/*.json")))
        self.assertEqual(listed["code"], 0)
        self.assertIn(record["id"], listed["out"])
        self.assertIn(f"parked by run: {self.run_id()}", listed["out"])
        self.assertIn(self.run_id(), {row["run_id"] for row in json.loads(runs["out"])},
                      "loop runs inside the run reads the main workspace's runs")
        for refused in (approve, reject):
            self.assertEqual(refused["code"], 2)
            self.assertIn("refused in an unattended run", refused["err"])
        self.assertIn(f"- action {record['id']} comment PR 7 [proposed]: loop pending approve {record['id']}",
                      self.report())
        staged, finished = self.events("run.parked")
        self.assertEqual((staged["ids"], staged["action"], staged["job"]), ([record["id"]], "comment", JOB))
        self.assertEqual(finished["ids"], [record["id"]])

    def test_home_is_honoured_only_inside_a_run_folder_while_unattended(self) -> None:
        inside = self.ws / ".loop" / "runs" / JOB / "slot" / "wt"
        inside.mkdir(parents=True)
        elsewhere = self.box / "elsewhere"
        elsewhere.mkdir()
        with mock.patch.dict(os.environ, {"LOOP_RUN_HOME": str(self.ws)}):
            self.assertEqual(sr.home_workspace(inside), inside.resolve(), "attended: the folder itself")
            os.environ["LOOP_UNATTENDED"] = "1"
            self.assertEqual(sr.home_workspace(inside), self.ws.resolve())
            self.assertEqual(sr.home_workspace(elsewhere), elsewhere.resolve(), "not under the run folders")
            os.environ["LOOP_RUN_HOME"] = str(self.box / "missing")
            self.assertEqual(sr.home_workspace(inside), inside.resolve())


class NotesKept(_Wired):
    def test_decisions_and_resume_notes_are_copied_and_named_in_the_report(self) -> None:
        decisions = f"when\tdecision\n2026-12-10\tkept the parser; token {TOKEN}\n"
        self.plan([["write", [".loop/decisions.tsv", decisions]], ["write", [".loop/RESUME.md", "next: the lexer\n"]],
                   ["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(), sr.DONE)
        kept = (self.run_dir() / "decisions.tsv").read_text(encoding="utf-8")
        self.assertIn("kept the parser", kept)
        self.assertNotIn(TOKEN, kept)
        self.assertIn("next: the lexer", (self.run_dir() / "RESUME.md").read_text(encoding="utf-8"))
        self.assertIn("- Kept in the run folder: RESUME.md, decisions.tsv", self.report())

    def test_nothing_to_keep_names_nothing(self) -> None:
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertNotIn("Kept in the run folder", self.report())


class Resume(_Wired):
    def setUp(self) -> None:
        super().setUp()
        self.spec(budget={"minutes": 10, "sessions": 3, "usd": 3})

    def test_a_paused_run_is_carried_on_by_the_next_run(self) -> None:
        self.plan(self.pause_plan())
        self.assertEqual(self.run_job(0), sr.NOT_YET)
        self.assertEqual((self.record(0)["stop"], self.record(0)["delivered"]), ("budget", False))
        self.assertEqual(self.failed_in_a_row(), 1)
        look = self.box / "look.json"
        self.plan([["look", [str(look), [".loop/RESUME.md", ".loop/decisions.tsv", "src/parser.py"]]],
                   *self.deliverable()])
        self.assertEqual(self.run_job(1), sr.DONE)
        seen = json.loads(look.read_text(encoding="utf-8"))
        self.assertIn(f"# Resume loop run {self.run_id(0)}", seen[".loop/RESUME.md"])
        self.assertEqual(seen["src/parser.py"], "half done\n", "the wip commit is where it starts")
        prompt = self.sessions()[-1]["argv"][-1].splitlines()
        self.assertEqual(prompt[2], "Resume: read .loop/RESUME.md first")
        record = self.record(1)
        self.assertEqual((record["branch"], record["resumed_from"], record["delivered"]),
                         (self.branch(0), self.run_id(0), True))
        self.assertIn(f"- Resumed: from slot {self.slot(0)} (run {self.run_id(0)}, stopped at budget)", self.report(1))
        self.assertIn(self.branch(0), self.remote_branches())
        self.assertNotIn(self.branch(1), git(self.ws, "branch", "--list", "loop/auto/*"))
        subjects = git(self.ws, "log", "--format=%s", self.branch(0)).splitlines()
        self.assertEqual(subjects[:2], ["fix: strip input before parsing", f"wip: loop run {self.run_id(0)} paused at budget"])
        self.assertTrue((self.run_dir(1) / "wt" / ".git").exists(), "a new worktree")
        self.assertEqual(self.failed_in_a_row(), 0)
        self.plan([["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(2), sr.DONE)
        self.assertEqual((self.record(2)["branch"], self.record(2)["resumed_from"]), (self.branch(2), ""),
                         "a run that ended any other way ends the chain")
        self.assertNotIn("Resume:", self.sessions()[-1]["argv"][-1])

    def test_one_chain_per_job_and_the_breaker_counts_as_usual(self) -> None:
        self.plan(self.pause_plan())
        self.assertEqual(self.run_job(0), sr.NOT_YET)
        self.assertEqual(self.run_job(1), sr.NOT_YET)
        self.assertEqual(self.run_job(2), sr.NOT_YET)
        self.assertEqual([self.record(n)["branch"] for n in range(3)], [self.branch(0)] * 3)
        self.assertEqual([self.record(n)["resumed_from"] for n in range(3)], ["", self.run_id(0), self.run_id(1)])
        self.assertEqual(self.failed_in_a_row(), 3)
        self.assertEqual(self.run_job(3), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "breaker")

    def test_a_deadline_stop_resumes_too(self) -> None:
        branch = self.branch(0)
        git(self.ws, "branch", branch)
        folder = self.run_dir(0)
        folder.mkdir(parents=True)
        (folder / "RESUME.md").write_text("# Resume\n", encoding="utf-8")
        (folder / "run.json").write_text(json.dumps({"run_id": self.run_id(0), "slot": self.slot(0), "stop": "deadline",
                                                      "exit": 1, "delivered": False, "branch": branch}),
                                         encoding="utf-8")
        self.assertEqual(self.run_job(1), sr.DONE)
        self.assertEqual((self.record(1)["branch"], self.record(1)["resumed_from"]), (branch, self.run_id(0)))

    def test_a_newer_run_still_holding_its_lock_blocks_the_resume(self) -> None:
        self.plan(self.pause_plan())
        self.assertEqual(self.run_job(0), sr.NOT_YET)
        lock = self.ws / ".loop" / "runs" / JOB / f"{self.slot(1)}.lock"
        started = datetime.now(timezone.utc) - timedelta(hours=5)
        lock.write_text(json.dumps({"run_id": self.run_id(1), "started_at": started.isoformat(),
                                    "budget_minutes": 10}), encoding="utf-8")
        self.plan([["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(2), sr.DONE)
        self.assertEqual((self.record(2)["branch"], self.record(2)["resumed_from"]), (self.branch(2), ""))

    def test_a_delivered_pause_is_not_resumed(self) -> None:
        self.plan(self.pause_plan())
        self.assertEqual(self.run_job(0), sr.NOT_YET)
        path = self.run_dir(0) / "run.json"
        path.write_text(json.dumps({**self.record(0), "delivered": True}), encoding="utf-8")
        self.plan([["stop", ["terminus", "done"]]])
        self.assertEqual(self.run_job(1), sr.DONE)
        self.assertEqual(self.record(1)["branch"], self.branch(1))


class BranchFromAndPrBase(_Wired):
    def test_the_run_branch_is_cut_from_branch_from_and_the_pr_targets_pr_base(self) -> None:
        git(self.ws, "checkout", "-q", "-b", "release")
        (self.ws / "release.txt").write_text("release line\n", encoding="utf-8")
        git(self.ws, "add", "release.txt")
        git(self.ws, "commit", "-q", "-m", "release only")
        git(self.ws, "push", "-q", "origin", "release")
        git(self.ws, "checkout", "-q", "main")
        self.spec(branch_from="release", pr_base="release", delivery="draft-pr")
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        self.assertEqual(git(self.ws, "show", f"{self.branch()}:release.txt"), "release line")
        [call] = self.gh_calls()
        pairs = dict(zip(call[3::2], call[4::2]))
        self.assertEqual((pairs["--base"], pairs["--head"]), ("release", self.branch()))
        self.assertEqual(self.remote_branches(), {"main", "release", self.branch()}, "pushes go only to loop/auto/")
        self.assertEqual(git(self.ws, "rev-parse", "origin/release"), git(self.ws, "rev-parse", "release"))

    def test_a_branch_from_that_names_no_commit_is_refused(self) -> None:
        self.spec(branch_from="no-such-branch")
        self.assertEqual(self.run_job(), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "branch-from")
        self.assertEqual(self.sessions(), [])

    def test_defaults_are_head_and_the_default_branch(self) -> None:
        self.spec(delivery="draft-pr")
        self.plan(self.deliverable())
        self.assertEqual(self.run_job(), sr.DONE)
        [call] = self.gh_calls()
        self.assertEqual(dict(zip(call[3::2], call[4::2]))["--base"], "main")


if __name__ == "__main__":
    unittest.main()
