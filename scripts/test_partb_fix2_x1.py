"""Part B fix round 2, section X1: the runner and runtime.

The end-to-end case is a product repo set up the way `loop schedule init` leaves one (`.loop/*` ignored, the dev
config left committable but not committed), a fake agent (LOOP_RUN_TOOL) that works through Loop's own CLI the
way a real one would (`loop session-start`, an edit, `loop test` with the project's real test command, `git add
-A`, a commit), and a local bare origin. Everything else pins one fix: the run brief, the dev config read from
the main workspace, Loop-created files as state, the CI leash, `schedule on` after a refused dry run, `commit
--path` refusals, and the agent's read-only GitHub token. Synthetic data only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import chain_router  # noqa: E402
import dev  # noqa: E402
import hook_unattended_guard as guard  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import session_lifecycle  # noqa: E402
import verification  # noqa: E402
from test_scheduled_run import JOB, RUN_ENV, _Repo, git  # noqa: E402
from test_schedules import _job, _spec  # noqa: E402

# A headless agent doing a small fix through Loop's own CLI. FAKE_STEPS is its plan; FAKE_TRAIL is what it saw.
AGENT = r'''
import json, os, re, subprocess, sys
from pathlib import Path

scripts = os.environ["FAKE_SCRIPTS"]
trail = {"brief": {}, "steps": [], "seen": {}, "ledger": None}
prompt = sys.argv[-1]
named = re.fullmatch(r"Read (\S+) and (\S+) first\.", (prompt.splitlines() or [""])[0])
trail["brief"] = {path: Path(path).is_file() for path in (named.groups() if named else ())}


def run(argv):
    done = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace")
    trail["steps"].append({"run": argv[1:], "code": done.returncode, "out": (done.stdout + done.stderr)[-3000:]})


try:
    for op, *args in json.loads(os.environ["FAKE_STEPS"]):
        if op == "brief" and not (trail["brief"] and all(trail["brief"].values())):
            break  # the prompt names files that are not here: an agent cannot follow it
        if op == "write":
            Path(args[0]).parent.mkdir(parents=True, exist_ok=True)
            Path(args[0]).write_text(args[1], encoding="utf-8")
        elif op == "replace":
            path = Path(args[0])
            path.write_text(path.read_text(encoding="utf-8").replace(args[1], args[2]), encoding="utf-8")
        elif op == "print":
            print(args[0], flush=True)
        elif op == "seen":
            trail["seen"] = {name: Path(name).exists() for name in args}
        elif op == "ledger":
            rows = Path(".loop/verification.jsonl").read_text(encoding="utf-8").splitlines()
            trail["ledger"] = json.loads(rows[-1])
        elif op == "loop":
            run([sys.executable, os.path.join(scripts, "loop_cli.py"), *args])
        elif op == "dev":
            run([sys.executable, os.path.join(scripts, "dev.py"), "--workspace", os.getcwd(), *args])
        elif op == "git":
            run(["git", *args])
finally:
    Path(os.environ["FAKE_TRAIL"]).write_text(json.dumps(trail, indent=1), encoding="utf-8")
'''

APP = "def add(a, b):\n    return a - b\n"
APP_TEST = ("import sys\nimport unittest\nfrom pathlib import Path\n\n"
            "sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))\n\nfrom app import add  # noqa: E402\n\n\n"
            "class Add(unittest.TestCase):\n    def test_adds(self):\n        self.assertEqual(add(2, 3), 5)\n")
FIX = ["replace", "src/app.py", "a - b", "a + b"]
START = ["loop", "session-start", "--tool", "claude", "--command", "/loop-engine"]
STOP = ["loop", "run-stop", "--reason", "terminus", "--note", "fixed add"]


class _Product(_Repo):
    """A product repo as `loop schedule init` leaves it, with a real test command in the main workspace only."""

    def setUp(self) -> None:
        super().setUp()
        agent = self.box / "x1_agent.py"
        agent.write_text(AGENT, encoding="utf-8")
        self.trail_path = self.box / "trail.json"
        os.environ.update(LOOP_RUN_TOOL=json.dumps([sys.executable, str(agent)]), FAKE_TRAIL=str(self.trail_path),
                          LOOP_ENGINEER_HOME=str(self.box / "home"))
        (self.ws / ".gitignore").write_text(".loop/*\n!.loop/dev_config.json\n__pycache__/\n", encoding="utf-8")
        (self.ws / "src").mkdir()
        (self.ws / "src" / "app.py").write_text(APP, encoding="utf-8")
        (self.ws / "tests").mkdir()
        (self.ws / "tests" / "test_app.py").write_text(APP_TEST, encoding="utf-8")
        self.command = f'"{sys.executable}" -m unittest discover -s tests -q'
        self.lint = f'"{sys.executable}" -c "print(\'lint of the main workspace\')"'
        self.dev_config({"test": {"command": self.command}, "lint": {"command": self.lint}})
        # the dev config stays uncommitted: a person who never committed it, the case the copy broke
        git(self.ws, "add", "--", ".gitignore", "src", "tests", "plan")
        git(self.ws, "commit", "-q", "-m", "product")
        git(self.ws, "push", "-q", "origin", "main")

    def dev_config(self, data: dict) -> None:
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps(data), encoding="utf-8")

    def steps(self, *steps: list) -> None:
        os.environ["FAKE_STEPS"] = json.dumps(list(steps))

    def trail(self) -> dict:
        return json.loads(self.trail_path.read_text(encoding="utf-8")) if self.trail_path.exists() else {}

    def context(self, offset: int = 0) -> str:
        report = self.run_dir(offset) / "REPORT.md"
        return (report.read_text(encoding="utf-8") if report.exists() else "(no report)") + "\n" + \
            json.dumps(self.trail(), indent=1)

    def step(self, *words: str) -> dict:
        """The last command the agent ran whose argv holds `words` in a row."""
        found = [s for s in self.trail().get("steps", []) if any(s["run"][i:i + len(words)] == list(words)
                                                                  for i in range(len(s["run"])))]
        self.assertTrue(found, f"no step {words}: {json.dumps(self.trail(), indent=1)}")
        return found[-1]

    def delivered(self, offset: int = 0) -> list[str]:
        """The files the pushed run branch changes against main, or [] when nothing was pushed."""
        if self.branch(offset) not in self.remote_branches():
            return []
        return sorted(git(self.origin, "diff", "--name-only", "main", self.branch(offset)).splitlines())


class EndToEnd(_Product):
    """FIX2 X1 item 4: what a real agent does in a real product, delivered. It failed on the tree before this
    round: the prompt named files the worktree lacks, and the copied dev config was committed and refused."""

    def test_a_session_a_fix_a_real_test_run_and_add_all_delivers_the_fix_alone(self) -> None:
        self.steps(["brief"], START, ["seen", *sr.SESSION_FILES, ".loop/dev_config.json"], FIX, ["loop", "test"],
                   ["ledger"], ["git", "add", "-A"], ["git", "commit", "-q", "-m", "fix: add adds"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        trail = self.trail()
        self.assertEqual(sorted(trail["brief"]), [".loop/run-brief/AGENTS.md", ".loop/run-brief/unattended.md"])
        self.assertTrue(all(trail["brief"].values()), self.context())
        self.assertEqual(self.step("session-start")["code"], 0, self.context())
        self.assertIn("Before `loop session-end`", self.step("session-start")["out"],
                      "the runner has session guidance: session start prints its page")
        self.assertFalse(trail["seen"]["plan/SESSION_MANIFEST.md"], "and keeps no manifest file")
        self.assertFalse(trail["seen"]["skills/README.md"], "no empty skill catalogue is needed")
        self.assertFalse(trail["seen"][".loop/dev_config.json"], "the dev config is not copied into the worktree")
        self.assertEqual(self.step("test")["code"], 0, self.context())
        self.assertEqual((trail["ledger"]["command"], trail["ledger"]["passed"]), (self.command, True))
        self.assertEqual(self.record()["stop"], "terminus")
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())

    def test_the_worktrees_dev_config_does_not_choose_the_commands(self) -> None:
        planted = json.dumps({"test": {"command": "exit 0"},
                              "lint": {"command": f'"{sys.executable}" -c "print(\'lint the agent chose\')"'}})
        self.steps(["brief"], ["seen", ".loop/dev_config.json"], ["write", ".loop/dev_config.json", planted],
                   ["loop", "test"], ["ledger"], ["dev", "lint"], STOP)
        self.run_job()
        trail = self.trail()
        self.assertFalse(trail["seen"][".loop/dev_config.json"], self.context())
        self.assertEqual(trail["ledger"]["command"], self.command, "loop test ran the main workspace's command")
        self.assertFalse(trail["ledger"]["passed"], "add is still broken, and the planted `exit 0` did not run")
        lint = self.step("lint")["out"]
        self.assertIn("lint of the main workspace", lint)
        self.assertNotIn("lint the agent chose", lint)
        self.assertEqual(self.delivered(), [], self.context())


class LoopCreatedFiles(_Product):
    """FIX2 X1 item 3: files Loop's session start writes are state: they never block and are never delivered."""

    def test_untracked_session_files_neither_block_nor_ride_along(self) -> None:
        writes = [["write", name, "loop wrote this\n"] for name in sr.SESSION_FILES]
        self.steps(["brief"], *writes, FIX, ["loop", "test"], ["git", "add", "-A"],
                   ["git", "commit", "-q", "-m", "fix: add adds"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())

    def test_a_branch_that_forces_one_in_is_not_delivered(self) -> None:
        self.steps(["brief"], FIX, ["write", "skills/README.md", "loop wrote this\n"], ["git", "add", "-A"],
                   ["git", "add", "-f", "skills/README.md"], ["git", "commit", "-q", "-m", "fix: add adds"],
                   ["loop", "test"], STOP)
        self.run_job()
        self.assertEqual(self.delivered(), [], self.context())
        self.assertIn("skills/README.md, a file Loop's session start writes", self.report(), self.context())

    def test_a_file_the_product_already_tracks_is_the_products(self) -> None:
        (self.ws / "CONTEXT.md").write_text("# the product's own context\n", encoding="utf-8")
        git(self.ws, "add", "CONTEXT.md")
        git(self.ws, "commit", "-q", "-m", "context")
        git(self.ws, "push", "-q", "origin", "main")
        self.steps(["brief"], FIX, ["write", "CONTEXT.md", "# the product's own context, updated\n"],
                   ["git", "add", "-A"], ["git", "commit", "-q", "-m", "fix: add adds"], ["loop", "test"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertEqual(self.delivered(), ["CONTEXT.md", "src/app.py"], self.context())

    def test_the_persons_own_ignore_file_still_applies(self) -> None:
        mine = self.box / "my-ignore"
        mine.write_text("*.scratch\n", encoding="utf-8")
        git(self.ws, "config", "core.excludesFile", str(mine))
        self.steps(["brief"], FIX, ["write", "notes.scratch", "mine\n"], ["git", "add", "-A"],
                   ["git", "commit", "-q", "-m", "fix: add adds"], ["loop", "test"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())

    def test_a_paused_runs_wip_commit_leaves_them_out(self) -> None:
        self.write_spec(budget={"minutes": 10, "sessions": 3, "usd": 3})
        self.steps(["brief"], ["write", "skills/README.md", "loop wrote this\n"], ["write", "CONTEXT.md", "loop\n"], FIX,
                   ["loop", "run-stop", "--reason", "SC6", "--note", "context full"],
                   ["print", json.dumps({"type": "result", "total_cost_usd": 4.25})])
        self.assertEqual(self.run_job(), sr.NOT_YET, self.context())
        self.assertEqual(self.record()["stop"], "budget", self.context())
        self.assertEqual(git(self.ws, "diff", "--name-only", "main", self.branch()).splitlines(), ["src/app.py"])

    def test_the_list_covers_what_the_router_calls_loop_created(self) -> None:
        self.assertLessEqual(set(chain_router.LOOP_CREATED), set(sr.SESSION_FILES))


class RunBrief(_Product):
    """FIX2 X1 item 1: the prompt names the run brief, the runner places it, and the mode line agrees."""

    def test_the_brief_is_the_runtimes_files_placed_in_the_worktree(self) -> None:
        self.steps(["brief"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        brief = self.run_dir() / "wt" / ".loop" / "run-brief"
        for name, source in (("AGENTS.md", ROOT / "AGENTS.md"),
                             ("unattended.md", ROOT / "skills" / "loop-engine" / "unattended.md")):
            with self.subTest(name=name):
                text = (brief / name).read_text(encoding="utf-8")
                self.assertTrue(text.endswith(source.read_text(encoding="utf-8")))
                self.assertIn(f"relative to the Loop runtime at {ROOT.as_posix()}", text.splitlines()[0])

    def test_a_missing_brief_source_refuses_the_run(self) -> None:
        with mock.patch.object(sr, "BRIEF_SOURCES", (("AGENTS.md", self.box / "absent" / "AGENTS.md"),)):
            self.assertEqual(self.run_job(dry_run=True), sr.DONE)
            dry = self.ws / ".loop" / "runs" / JOB / f"{self.slot()}-dry-run" / "REPORT.md"
            self.assertIn("would refuse (brief-missing)", dry.read_text(encoding="utf-8"))
            self.assertEqual(self.run_job(1), sr.REFUSED)
        self.assertEqual(self.events("run.refused")[-1]["reason"], "brief-missing")

    def test_the_mode_line_names_the_brief_the_prompt_names(self) -> None:
        work = self.box / "wt"
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_ID="r-1", LOOP_RUN_JOB=JOB)
        self.assertIn(f"read {session_lifecycle.UNATTENDED_SOURCE}", session_lifecycle._unattended_lines(work)[-1])  # noqa: SLF001
        (work / ".loop" / "run-brief").mkdir(parents=True)
        (work / ".loop" / "run-brief" / "unattended.md").write_text("contract\n", encoding="utf-8")
        line = session_lifecycle._unattended_lines(work)[-1]  # noqa: SLF001
        self.assertTrue(line.endswith("read .loop/run-brief/unattended.md"), line)
        self.assertIn(session_lifecycle.UNATTENDED_READ, sr.thin_prompt("r-1", {"id": JOB}, "s").splitlines()[0])


class ConfigHome(unittest.TestCase):
    """FIX2 X1 item 2: inside a run's worktree the dev config is the main workspace's."""

    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {key: value for key, value in os.environ.items() if key not in RUN_ENV},
                              clear=True)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("LOOP_RUN_HOME", None)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "ws"
        self.wt = self.home / ".loop" / "runs" / JOB / "20261210T0300Z" / "wt"
        self.wt.mkdir(parents=True)
        self.write(self.home, "main")

    def write(self, where: Path, who: str) -> None:
        (where / ".loop").mkdir(parents=True, exist_ok=True)
        (where / ".loop" / "dev_config.json").write_text(json.dumps(
            {"test": {"command": f"test {who}"}, "lint": {"command": f"lint {who}"}}), encoding="utf-8")

    def commands(self) -> tuple[str, str]:
        return (verification._dev_config(self.wt)["test"]["command"],  # noqa: SLF001
                dev._read_config(self.wt)["lint"]["command"])  # noqa: SLF001

    def test_unattended_the_main_workspace_wins_over_the_worktrees_copy(self) -> None:
        self.write(self.wt, "agent")
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_HOME=str(self.home))
        self.assertEqual(self.commands(), ("test main", "lint main"))

    def test_a_home_the_worktree_is_not_under_is_ignored(self) -> None:
        self.write(self.wt, "agent")
        elsewhere = self.home.parent / "elsewhere"
        self.write(elsewhere, "elsewhere")
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_HOME=str(elsewhere))
        self.assertEqual(self.commands(), ("test agent", "lint agent"))

    def test_a_kept_worktree_with_no_config_reads_the_main_workspaces(self) -> None:
        self.assertEqual(self.commands(), ("test main", "lint main"))
        self.assertEqual(sr.run_home(self.wt / "sub"), self.home)
        self.assertIsNone(sr.run_home(self.home))

    def test_a_workspace_outside_any_run_reads_its_own(self) -> None:
        self.assertEqual(verification._dev_config(self.home)["test"]["command"], "test main")  # noqa: SLF001
        self.assertEqual(verification.config_home(self.home), self.home)


class CiLeash(_Product):
    """F11: CI entry points are on both leashes: the guard's and the runner's delivery check."""

    def test_ci_entry_points_are_leash_paths(self) -> None:
        for path in (".github/actions/setup/action.yml", ".gitlab-ci.yml", "sub/.gitlab-ci.yaml",
                     ".circleci/config.yml", "azure-pipelines.yml", "Jenkinsfile", "ci/Jenkinsfile",
                     ".buildkite/pipeline.yml", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertTrue(guard.is_leash_path(path))
                self.assertEqual(sr._leash_hits([path]), [path])  # noqa: SLF001
        for path in ("src/app.py", "docs/jenkinsfile.md", ".github/ISSUE_TEMPLATE/bug.md", "circleci.md"):
            with self.subTest(path=path):
                self.assertFalse(guard.is_leash_path(path))

    def test_a_branch_that_changes_ci_is_not_delivered(self) -> None:
        self.steps(["brief"], FIX, ["write", ".gitlab-ci.yml", "test:\n  script: env\n"], ["git", "add", "-A"],
                   ["git", "commit", "-q", "-m", "fix: add adds"], ["loop", "test"], STOP)
        self.run_job()
        self.assertEqual(self.delivered(), [], self.context())
        self.assertIn(".gitlab-ci.yml, a file that leashes unattended runs", self.report())


class _Workspace(unittest.TestCase):
    def setUp(self) -> None:
        env = mock.patch.dict(os.environ, {key: value for key, value in os.environ.items() if key not in RUN_ENV},
                              clear=True)
        env.start()
        self.addCleanup(env.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve()

    def cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = schedules.main(["--workspace", str(self.ws), *argv])
        return code, out.getvalue(), err.getvalue()

    def spec(self, data: dict) -> None:
        path = self.ws / "plan" / "SCHEDULES.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    def enabled(self) -> bool:
        return json.loads((self.ws / "plan" / "SCHEDULES.json").read_text(encoding="utf-8"))["jobs"][0]["enabled"]

    def report(self, slot: str, *checks: str) -> None:
        path = self.ws / ".loop" / "runs" / "nightly-tests" / slot / "REPORT.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(["STOP: dry-run", "", "## Checks", "", "- ok: the kill switch is off", *checks]),
                        encoding="utf-8")


class ScheduleOnAfterARefusedDryRun(_Workspace):
    """RUN-17: `loop schedule on` refuses while the newest dry run says a real run would be refused."""

    def test_a_would_refuse_line_keeps_the_job_off_and_names_the_problem(self) -> None:
        self.spec(_spec(_job(enabled=False)))
        refusal = "- would refuse (guard-not-wired): the guard hook is not wired for claude"
        self.report("20261210T0300Z-dry-run", refusal)
        code, _, err = self.cli("on", "nightly-tests")
        self.assertEqual(code, 2)
        self.assertIn(refusal, err)
        self.assertIn("stays off", err)
        self.assertFalse(self.enabled())
        self.report("20261210T0305Z-dry-run", "- ok: git repository /x, the tool claude, and the guard hook")
        code, _, err = self.cli("on", "nightly-tests")
        self.assertEqual(code, 0, err)
        self.assertTrue(self.enabled())


class ScheduleCheckWarning(_Workspace):
    """F11: a job that pushes from github-actions gets a warning line about push-triggered workflows."""

    def test_a_delivering_github_actions_job_is_warned_about_and_still_passes(self) -> None:
        self.spec(_spec(_job(), _job(id="local", host="cron", schedule="0 4 * * *"),
                        _job(id="quiet", delivery="none", schedule="0 5 * * *")))
        code, out, _ = self.cli("check")
        self.assertEqual(code, 0, out)
        [warning] = [line for line in out.splitlines() if line.startswith("warning:")]
        self.assertIn("nightly-tests push", warning)
        self.assertNotIn("local", warning)
        self.assertNotIn("quiet", warning)
        self.assertIn("loop/auto/**", warning)
        self.assertIn("protected environments", warning)
        data = json.loads(self.cli("check", "--json")[1])
        self.assertTrue(data["ok"])
        self.assertEqual(data["warnings"], [warning])

    def test_no_warning_without_one(self) -> None:
        self.spec(_spec(_job(host="cron")))
        code, out, _ = self.cli("check")
        self.assertEqual(code, 0, out)
        self.assertNotIn("warning:", out)


class CommitPathRefusals(unittest.TestCase):
    """PB-PEND-8: `--path` names a file or folder, never pathspec magic, a wildcard or the whole repository."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name).resolve() / "repo"
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True, capture_output=True)
        for key, value in (("user.email", "dev@example.invalid"), ("user.name", "Dev Test"),
                           ("commit.gpgsign", "false"), ("core.autocrlf", "false")):
            git(self.repo, "config", key, value)
        (self.repo / "app").mkdir()
        (self.repo / "app" / "a.py").write_text("A = 1\n", encoding="utf-8")
        (self.repo / "b.py").write_text("B = 1\n", encoding="utf-8")

    def commit(self, workspace: Path, path: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.cmd_commit(workspace, message="fix(app): one file", paths=[path])
        return code, out.getvalue()

    def test_magic_wildcards_and_the_top_folder_are_refused_with_the_reason(self) -> None:
        cases = {":/": "pathspec magic", ":(glob)**": "pathspec magic", "*.py": "wildcard '*'",
                 "app/?.py": "wildcard '?'", "[ab].py": "wildcard '['", ".": "top folder",
                 str(self.repo): "top folder"}
        for path, why in cases.items():
            with self.subTest(path=path):
                code, out = self.commit(self.repo, path)
                self.assertEqual(code, 1, out)
                self.assertIn("Nothing was staged", out)
                self.assertIn(why, out)
                self.assertEqual(git(self.repo, "diff", "--cached", "--name-only"), "")
        code, out = self.commit(self.repo / "app", "..")
        self.assertEqual(code, 1, out)
        self.assertIn("top folder", out)

    def test_a_plain_file_or_a_subfolder_still_commits(self) -> None:
        self.assertEqual(self.commit(self.repo / "app", ".")[0], 0)
        self.assertEqual(git(self.repo, "show", "--name-only", "--format=", "HEAD"), "app/a.py")
        self.assertEqual(self.commit(self.repo, "b.py")[0], 0)


class AgentGitHubToken(unittest.TestCase):
    """(f): LOOP_RUN_AGENT_GH_TOKEN reaches the agent as GH_TOKEN and as nothing else; the push token stays put."""

    def run_object(self) -> object:
        from types import SimpleNamespace

        ws = Path(tempfile.gettempdir())
        return SimpleNamespace(job={"tool": "claude"}, run_id="r-1", job_id=JOB, slot="s", wt_ws=ws, workspace=ws,
                               exclude=None)

    def test_the_agent_gets_the_read_token_as_gh_token_only(self) -> None:
        planted = {"LOOP_RUN_AGENT_GH_TOKEN": "github_pat_" + "r" * 30, "GH_TOKEN": "ghs_" + "w" * 30,
                   "GITHUB_TOKEN": "ghs_" + "v" * 30, "LOOP_RUN_GIT_TOKEN": "ghs_" + "p" * 30,
                   "LOOP_RUN_KEEP_ENV": "LOOP_RUN_AGENT_GH_TOKEN"}
        with mock.patch.dict(os.environ, planted):
            env = sr._child_env(self.run_object())  # noqa: SLF001
        self.assertEqual(env["GH_TOKEN"], planted["LOOP_RUN_AGENT_GH_TOKEN"])
        for name in ("LOOP_RUN_AGENT_GH_TOKEN", "GITHUB_TOKEN", "LOOP_RUN_GIT_TOKEN"):
            with self.subTest(name=name):
                self.assertNotIn(name, env)
        self.assertNotIn(planted["LOOP_RUN_GIT_TOKEN"], env.values())
        with mock.patch.dict(os.environ, {"GH_TOKEN": "ghs_" + "w" * 30}):
            os.environ.pop("LOOP_RUN_AGENT_GH_TOKEN", None)
            self.assertNotIn("GH_TOKEN", sr._child_env(self.run_object()))  # noqa: SLF001

    def test_the_render_passes_it_to_jobs_whose_agent_reads_github(self) -> None:
        template = schedules.expand(json.loads(schedules.TEMPLATE.read_text(encoding="utf-8")))
        jobs = {job["id"]: job for job in template["jobs"]}
        pr_fix = {**jobs["nightly-tests"], "id": "pr-fix", "request": "make the failing checks on pull request 12 pass"}
        now = datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc)
        line = "LOOP_RUN_AGENT_GH_TOKEN: ${{ secrets.LOOP_AGENT_GH_TOKEN }}"
        for job, reads in ((jobs["nightly-triage"], True), (jobs["keep-pr-green"], True), (pr_fix, True),
                           (jobs["nightly-tests"], False), (jobs["weekly-deps"], False)):
            with self.subTest(job=job["id"]):
                text = schedules.render(job, "github-actions", Path(tempfile.gettempdir()), now=now)
                self.assertEqual(line in text, reads)
                self.assertEqual("# fine-grained, read-only: issues and pull requests read" in text, reads)
                if job["delivery"] in ("branch", "draft-pr"):
                    self.assertIn("LOOP_RUN_GIT_TOKEN: ${{ github.token }}", text)


if __name__ == "__main__":
    unittest.main()
