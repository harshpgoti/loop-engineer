"""Part B fix round 3, section Y3: the docs say what Y1 and Y2 built, and the commands they name exist.

Each test reads the doc lines Y3 changed and checks them against the code they describe: worker state kept
out of a run's git view, the clean check before a spawn writes anything, the parked worker-merge note,
stop_at enforced by the router, the no-test-command message, the nested-agent allow refusal, the routing
changes (recurrence wins beside a Loop object, the plan's next tasks, the change-impact triggers, the ship
note printed once), and the pre-Part B command drift. Synthetic data only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import inspect
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as rules  # noqa: E402
import chain_router  # noqa: E402
import command_audit  # noqa: E402
import execution_runtime  # noqa: E402
import loop_cli  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402

SCHEDULE = "docs/LOOP_SCHEDULE.md"
UNATTENDED = "skills/loop-engine/unattended.md"
CHAIN = "skills/loop-engine/chain.md"
LOOP_SKILL = "skills/continuous-agent-loop/SKILL.md"
DEPLOY_APPROVAL = "skills/deploy/approval-and-secrets.md"
FAN_OUT = "skills/parallel-execution-optimizer/fan-out.md"
DEVELOP = "skills/develop-product/SKILL.md"
TRIAGE = "skills/issue-triage/SKILL.md"
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def flat(rel: str) -> str:
    """The doc with its whitespace collapsed, so a phrase may wrap across lines."""
    return " ".join(read(rel).split())


def between(text: str, start: str, end: str) -> str:
    """The span of `text` from `start` up to and including `end`."""
    at = text.index(start)
    return text[at:text.index(end, at) + len(end)]


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=cwd, check=True, capture_output=True,
                          text=True).stdout


def parse_loop(command: str):
    """(the parsed args or None, argparse's last error line) for a `loop ...` command a doc names."""
    argv = shlex.split(command, comments=True)[1:]
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            return loop_cli.build_parser().parse_args(argv), ""
    except SystemExit:
        return None, (err.getvalue().strip().splitlines() or [""])[-1]


@contextlib.contextmanager
def attended_env():
    """No run variables from the shell that runs the tests: each test sets the mode through the meta."""
    with mock.patch.dict(os.environ, {}):
        for name in RUN_ENV:
            os.environ.pop(name, None)
        yield


class WorkerStateOutOfTheRun(unittest.TestCase):
    """Y1 item 1: the run's exclude file hides the execution runtime's own files, and only those."""

    def paragraph(self) -> str:
        return between(flat(SCHEDULE), "The same exclude file hides what `loop worker`", "leaves nothing behind.")

    def test_every_runtime_pattern_is_named_in_the_schedule_doc(self) -> None:
        text = self.paragraph()
        self.assertEqual(execution_runtime.RUN_ID_GLOB.count("[0-9a-f]"), 12)
        self.assertIn("(`<id>` is 12 hex digits)", text)
        for pattern in execution_runtime.STATE_PATTERNS:
            shown = pattern.replace(execution_runtime.RUN_ID_GLOB, "run-<id>")
            with self.subTest(pattern=pattern):
                if f"`{shown}`" in text:
                    continue
                name = pattern.rsplit("/", 1)[-1]
                self.assertTrue(pattern.startswith("workers/") and re.match(r"(action|dispatch|supervisor)", name),
                                f"{pattern} is not named in {SCHEDULE}")
                self.assertIn("the action, dispatch and supervisor files under `workers/`", text)
        unattended = flat(UNATTENDED)
        for shown in ("`workers/registry.json`", "`workers/run-<id>/`", "`locks/task-*.lock`"):
            self.assertIn(shown, unattended)
        self.assertIn("never a product's own `workers/` or `locks/` files", unattended)

    def test_the_exclude_file_hides_runtime_files_and_keeps_product_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo, run_dir = Path(tmp) / "repo", Path(tmp) / "run"
            repo.mkdir()
            git(repo, "init", "-q")
            runtime = ["workers/registry.json", "workers/run-0123456789ab/meta.json",
                       "workers/worktrees/run-0123456789ab/src/app.py", "workers/dispatch.json",
                       "workers/supervisor-heartbeat.json", "locks/task-task-001.lock", "locks/delivery.lock"]
            product = ["workers/handler.py", "workers/run-book.md", "workers/run-0123/notes.md", "locks/README.md",
                       "locks/task-001.txt", "sub/workers/registry.json"]
            for rel in runtime + product:
                (repo / rel).parent.mkdir(parents=True, exist_ok=True)
                (repo / rel).write_text("x\n", encoding="utf-8")
            exclude = sr._write_exclude(SimpleNamespace(rel=".", repo=None, run_dir=run_dir))  # noqa: SLF001
            seen = git(repo, "-c", f"core.excludesFile={exclude.as_posix()}", "status", "--porcelain",
                       "--untracked-files=all")
        visible = sorted(line[3:] for line in seen.splitlines())
        self.assertEqual(visible, sorted(product))
        self.assertIn("a product's own `workers/` or `locks/` files stay its work", self.paragraph())

    def test_a_refused_spawn_leaves_nothing_behind(self) -> None:
        self.assertIn("checks that the checkout is clean before it writes its registry or a lease", self.paragraph())
        with tempfile.TemporaryDirectory() as tmp, attended_env():
            repo = Path(tmp)
            git(repo, "init", "-q")
            (repo / "app.py").write_text("x = 1\n", encoding="utf-8")
            git(repo, "add", "app.py")
            git(repo, "-c", "user.email=t@example.com", "-c", "user.name=t", "commit", "-qm", "init")
            (repo / "dirty.txt").write_text("not committed\n", encoding="utf-8")
            runtime = execution_runtime.ExecutionRuntime(repo)
            with self.assertRaisesRegex(execution_runtime.ExecutionError, "primary checkout is dirty"):
                runtime.prepare("TASK-001", "delivery", repo, "t", ["a"], delivery_mode="local-only")
            self.assertFalse((repo / "workers").exists())
            self.assertFalse((repo / "locks").exists())


class ParkedMergeNote(unittest.TestCase):
    """Y1 item 2: a merge refused in a run leaves an `other` note that approves nothing."""

    def test_the_note_is_the_one_the_docs_describe(self) -> None:
        code = inspect.getsource(execution_runtime.ExecutionRuntime._park_merge_note)  # noqa: SLF001
        self.assertIn('action="other"', code)
        self.assertIn('"approves nothing"', code)
        self.assertIn("asks for the merge approval", code)
        subject = re.search(r'subject=f"([^"]+)"', code).group(1)
        shown = subject.replace("{run_id}", "<run>").replace("{target}", "<target>")
        self.assertEqual(shown, "merge worker <run> into <target>")
        refusal = inspect.getsource(execution_runtime.ExecutionRuntime._refuse_unattended)  # noqa: SLF001
        self.assertIn("_park_merge_note", refusal)
        for rel in (SCHEDULE, UNATTENDED):
            with self.subTest(doc=rel):
                text = flat(rel)
                self.assertIn(f"`{shown}`", text)
                self.assertIn("worker-merge approval", text)
                self.assertIn("finds the same note", text)
        self.assertIn("approves nothing", between(flat(SCHEDULE), "A run never merges a worker.", "another."))
        self.assertIn("approves nothing", flat(FAN_OUT))

    def test_the_guard_refuses_worker_merges_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for command in ("loop worker merge-local run-0123456789ab --target main",
                            "loop worker merge-github run-0123456789ab --pr 3"):
                with self.subTest(command=command):
                    verdict, _ = rules.decide({"tool_name": "Bash", "tool_input": {"command": command}, "cwd": tmp},
                                              unattended_mode=True, workspace=Path(tmp))
                    self.assertTrue(verdict)
        self.assertIn("The guard refuses `loop worker merge-local` and `merge-github`", flat(SCHEDULE))
        self.assertIn("Loop's own approvals, worker merges and schedule switches", flat(UNATTENDED))


class StopAtEnforced(unittest.TestCase):
    """Y1 item 3 and Y2 item 1: the runner writes stop_at into the run meta, and the router ends the run there."""

    def workspace(self, tmp: str, meta: dict | None) -> Path:
        ws = Path(tmp)
        (ws / "src").mkdir()
        (ws / "src" / "app.py").write_text("def add(a, b):\n    return a - b\n", encoding="utf-8")
        if meta is not None:
            (ws / ".loop").mkdir()
            (ws / ".loop" / "session.json").write_text(json.dumps(meta), encoding="utf-8")
        return ws

    def chain(self, ws: Path) -> dict:
        chain = chain_router.plan_chain(ws, chain_router.route("fix the add bug and ship it to staging", ws))
        self.assertEqual(chain["intent"], "fix-bug")
        return chain

    def test_the_documented_reason_is_the_routers(self) -> None:
        reason = chain_router.STOP_AT_SKIP.format(stage="<stage>")
        self.assertEqual(reason, "stop_at <stage>: a person carries on from here")
        for rel in (SCHEDULE, UNATTENDED, CHAIN):
            with self.subTest(doc=rel):
                self.assertIn(reason, flat(rel))

    def test_the_runner_writes_stop_at_into_the_meta_and_run_json(self) -> None:
        self.assertEqual(sr._stop_at(SimpleNamespace(job={"stop_at": " review "})), {"stop_at": "review"})  # noqa: SLF001
        self.assertEqual(sr._stop_at(SimpleNamespace(job={})), {})  # noqa: SLF001
        self.assertIn("**_stop_at(run)", inspect.getsource(sr._prepare_worktree))  # noqa: SLF001
        self.assertIn("**_stop_at(run)", inspect.getsource(sr._record))  # noqa: SLF001
        self.assertIn("next to the run's job, and into `run.json`", flat(SCHEDULE))
        self.assertIn("with the run's id, job, slot and the job's `stop_at`", flat(UNATTENDED))

    def test_unattended_the_stages_after_stop_at_close_nothing_and_park_nothing(self) -> None:
        meta = {"mode": "unattended", "run": {"id": "j-1", "job": "j", "slot": "s", "stop_at": "review"}}
        with tempfile.TemporaryDirectory() as tmp, attended_env():
            ws = self.workspace(tmp, meta)
            chain = self.chain(ws)
            reason = chain_router.STOP_AT_SKIP.format(stage="review")
            states = {item["stage"]: item for item in chain_router.status(ws, chain)["stages"]}
            for stage in ("security", "deploy-prep", "deploy"):
                self.assertEqual((states[stage]["state"], states[stage]["reason"]), ("skipped", reason))
            self.assertNotEqual(states["review"]["state"], "skipped")
            before = sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*"))
            for stage, env in (("security", ""), ("deploy-prep", ""), ("deploy", "staging")):
                with self.subTest(stage=stage):
                    result = chain_router.verify_stage(ws, stage, env=env, chain=chain)
                    self.assertEqual((result["ok"], result["blocked"], result["reason"]), (False, False, reason))
            self.assertEqual(sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*")), before)
            block = "\n".join(chain_router.manifest_block(ws, chain))
            self.assertIn(f"| skipped - {reason} |", block)
        self.assertIn("answers not yet (exit 1), recording and parking nothing", flat(SCHEDULE))
        self.assertIn("recording and parking nothing", flat(UNATTENDED))
        self.assertIn("verifying one answers not yet and parks nothing", flat(CHAIN))

    def test_attended_and_a_stop_at_the_chain_lacks_end_nothing(self) -> None:
        for meta in ({"run": {"id": "j-1", "job": "j", "slot": "s", "stop_at": "review"}},
                     {"mode": "unattended", "run": {"id": "j-1", "job": "j", "slot": "s", "stop_at": "triage"}}):
            with self.subTest(meta=meta), tempfile.TemporaryDirectory() as tmp, attended_env():
                ws = self.workspace(tmp, meta)
                chain = self.chain(ws)
                reasons = [item["reason"] for item in chain_router.status(ws, chain)["stages"]]
                self.assertFalse([r for r in reasons if str(r).startswith("stop_at ")])
        self.assertIn("A `stop_at` that is not a stage of the chain ends nothing.", flat(SCHEDULE))

    def test_deploy_always_comes_after_a_jobs_stop_at(self) -> None:
        chains = json.loads((ROOT / "manifests" / "chains.json").read_text(encoding="utf-8"))
        for recipe in chains["recipes"]:
            stages = [entry["stage"] for entry in recipe.get("stages", [])]
            if "deploy" not in stages:
                continue
            with self.subTest(recipe=recipe["intent"]):
                self.assertEqual(stages[-1], "deploy")
                self.assertTrue(schedules._check_recipe({"recipe": recipe["intent"], "stop_at": "deploy"},  # noqa: SLF001
                                                        chains, "job"))
        for rel in (SCHEDULE, UNATTENDED, CHAIN, DEPLOY_APPROVAL):
            with self.subTest(doc=rel):
                text = flat(rel)
                self.assertRegex(text, r"(?:[Dd]eploy|it) (?:always )?comes after (?:the job's )?`stop_at`")
                self.assertIn("parks nothing" if rel != UNATTENDED else "parking nothing", text)
        self.assertNotIn("ship words become a parked deploy action", flat(DEVELOP))
        self.assertIn("no stage after the job's `stop_at` closes", flat(DEVELOP))


class RunChecks(unittest.TestCase):
    """Y1 items 4 and 5: the no-test-command message and the nested-agent allow refusal."""

    def test_the_no_test_command_message_names_the_dev_config(self) -> None:
        code = " ".join(inspect.getsource(sr._preflight).split())  # noqa: SLF001
        self.assertIn("names no test.command: set", code)
        self.assertIn("or set delivery to none", code)
        self.assertNotIn("loop dev", code)
        doc = flat(SCHEDULE)
        self.assertIn("(`no-test-command`), naming that file: set `test.command` there, or set the job's "
                      "`delivery` to `none`", doc)
        self.assertNotIn("`loop dev`", doc)

    def test_the_documented_agent_rules_are_refused(self) -> None:
        bullet = between(flat(SCHEDULE), "So does a rule that could start another coding agent", "passes.")
        refused = re.findall(r"`(Bash\([^`]*\))`", bullet.split("the guard refuses", 1)[0])
        self.assertGreaterEqual(len(refused), 3)
        for rule in refused:
            with self.subTest(rule=rule):
                self.assertIn("another coding agent", sr.allow_rule_problem(rule))
        allowed = re.search(r"An exact `(Bash\([^`]*\))` passes", bullet).group(1)
        self.assertEqual(sr.allow_rule_problem(allowed), "")
        self.assertIn("could start another coding agent fails the check", flat(LOOP_SKILL))


class Routing(unittest.TestCase):
    """Y2 items 2-4, as README and chain.md describe them."""

    def test_the_readme_examples_route_as_it_says(self) -> None:
        readme = flat("README.md")
        cases = {
            "every night review the code": "automation",
            "don't schedule it, just review the code every night": "code-review",
            "overnight, build the next three tasks": "automation",
            "while I sleep, refactor the parser": "refactor",
            "what could this change break": "code-review",
            "what could this break?": "research",
        }
        for text, label in cases.items():
            with self.subTest(text=text):
                self.assertIn(f'"{text}"', readme)
                self.assertEqual(chain_router.route(text)["label"], label)
        self.assertIn("the plan's next tasks", readme)
        self.assertIn("reviews it with blast-radius loaded", readme)
        with tempfile.TemporaryDirectory() as tmp, attended_env():
            ws = Path(tmp)
            (ws / "src").mkdir()
            (ws / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
            chain = chain_router.plan_chain(ws, chain_router.route("what could this change break", ws))
            review = next(line for line in chain_router.manifest_block(ws, chain) if line.startswith("| 1 | review |"))
        self.assertIn("blast-radius", review)

    def test_the_ship_note_prints_once_on_the_request_line(self) -> None:
        span = re.search(r"`(ship asked - <chain> has no deploy stage, run /deploy after)`", read(CHAIN)).group(1)
        documented = re.escape(span).replace(re.escape("<chain>"), r"\S+")
        with tempfile.TemporaryDirectory() as tmp, attended_env():
            ws = Path(tmp)
            (ws / "src").mkdir()
            (ws / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
            routed = chain_router.route("triage and fix the open bugs, then ship it to prod", ws)
            block = chain_router.manifest_block(ws, chain_router.plan_chain(ws, routed))
        self.assertEqual(routed["label"], "issue-triage")
        self.assertTrue(any("run /deploy after" in note for note in routed["modifiers"]["ignored"]))
        noted = [line for line in block if "run /deploy after" in line]
        self.assertEqual(len(noted), 1, block)
        self.assertTrue(noted[0].startswith("- Request:"))
        self.assertRegex(noted[0], documented)
        self.assertIn("shows once, on the `- Request:` line", flat(CHAIN))
        self.assertIn("`- Request:` line says `ship asked`", flat(TRIAGE))


class CommandDrift(unittest.TestCase):
    """Item 2: the commands that predated Part B now parse, and AGENTS.md stays under its ceiling."""

    def test_the_fixed_commands_parse(self) -> None:
        fixed = {
            "AGENTS.md": ["loop plan-loop scale -- --write"],
            "docs/ADAPTERS.md": ["loop skills list"],
            "skills/setup-loop-engine/SKILL.md": ["loop --workspace H:/POC/QEAutoAI setup --memory-mode local --name qeautoai",
                                                  "loop --workspace H:/POC/QEAutoAI setup --memory-mode local"],
            "docs/ULTRAPLAN.md": ['loop plan-loop scale -- --write --text "..."'],
            "skills/ultraplan-loop/SKILL.md": ["loop plan-loop scale -- --write",
                                               'loop plan-loop modules -- "Agent A" "Portal B" --types agent product'],
        }
        for rel, commands in fixed.items():
            for command in commands:
                with self.subTest(doc=rel, command=command):
                    self.assertIn(command, read(rel))
                    args, error = parse_loop(command)
                    self.assertIsNotNone(args, error)
        args, _ = parse_loop("loop plan-loop scale -- --write")
        self.assertEqual(args.tokens, ["scale", "--write"])  # what cmd_plan hands plan_scale.py as --write
        args, _ = parse_loop("loop --workspace H:/POC/QEAutoAI setup --memory-mode local --name qeautoai")
        self.assertEqual(loop_cli._workspace_args(args), ["--workspace", "H:/POC/QEAutoAI"])  # noqa: SLF001

    def test_the_stale_forms_are_gone(self) -> None:
        stale = {
            "AGENTS.md": ["loop plan-loop scale --write"],
            "docs/ADAPTERS.md": ["loop skill-list"],
            "docs/CONTEXT_FILE_STANDARD.md": ["loop skill-audit"],
            "skills/setup-loop-engine/SKILL.md": ["loop setup --memory-mode local --workspace H:/POC/QEAutoAI --name qeautoai",
                                                  "loop setup --memory-mode local --workspace H:/POC/QEAutoAI"],
            "docs/ULTRAPLAN.md": ['loop plan-loop scale --write --text "..."'],
            "skills/ultraplan-loop/SKILL.md": ["loop plan-loop scale --write",
                                               'loop plan-loop modules "Agent A" "Portal B" --types agent product'],
        }
        for rel, commands in stale.items():
            for command in commands:
                with self.subTest(doc=rel, command=command):
                    self.assertNotIn(command, read(rel))
                    self.assertIsNone(parse_loop(command)[0])  # the form the doc used to name never parsed
        standard = read("docs/CONTEXT_FILE_STANDARD.md")
        for script in ("skill_audit.py", "command_audit.py"):
            self.assertIn(f"`python scripts/{script}`", " ".join(standard.split()))
            self.assertTrue((SCRIPTS / script).is_file())

    def test_agents_md_stays_within_its_ceiling(self) -> None:
        words = len((ROOT / "AGENTS.md").read_text(encoding="utf-8").split())
        self.assertLessEqual(words, command_audit.ALWAYS_ON_CEILINGS["AGENTS.md"])


if __name__ == "__main__":
    unittest.main()
