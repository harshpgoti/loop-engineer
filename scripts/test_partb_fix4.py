"""Part B, last fixes after fix round 3.

1. A refusal never claims a step was parked when nothing was. The guard stops a call before it runs, so it says
   nothing was parked and tells the agent to park the step; `unattended.refusal` no longer says the step "is parked".
2. A run whose job has a stop_at names, in REPORT.md, the chain's stages after it: the router refuses them and
   parks nothing, so without the report a person would not know where to carry on.
3. The next-tasks template job builds in the run's worktree: only the run branch is delivered, so a worker's
   branch would stay on the machine and its merge would wait for a person.
4. The plan-loop hints in the plan template and in plan_scale.py name forms the CLI parser accepts.

Synthetic data in temporary folders only; nothing touches the network.
"""
from __future__ import annotations

import json
import shlex
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import hook_unattended_guard as guard  # noqa: E402
import loop_cli  # noqa: E402
import scheduled_run as sr  # noqa: E402
import unattended  # noqa: E402
from test_partb_fix2_x1 import FIX, START, STOP  # noqa: E402
from test_partb_fix3_y1 import COMMIT, _Run  # noqa: E402

LEFT = "## Left for a person after stop_at review"


class _Unattended(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-fix4-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / ".git").mkdir()
        (self.ws / ".loop").mkdir()
        (self.ws / ".loop" / "session.json").write_text(json.dumps(
            {"mode": unattended.MODE, "run": {"id": "job-1-20261211T0300Z", "job": "job-1", "slot": "s"}}),
            encoding="utf-8")

    def guard_says(self, command: str) -> str:
        data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "cwd": str(self.ws)}
        reason = guard.decide(data, unattended_mode=True, workspace=self.ws)[0]
        self.assertIsNotNone(reason, command)
        return reason


class RefusalsTellTheTruth(_Unattended):
    def test_the_shared_refusal_does_not_say_the_step_was_parked(self) -> None:
        text = unattended.refusal(self.ws, "loop schedule on")
        self.assertIn("loop schedule on is refused in an unattended run (run job-1-20261211T0300Z)", text)
        self.assertNotIn("are parked", text)
        self.assertIn("a person takes this step", text)

    def test_a_guard_refusal_says_nothing_was_parked_and_how_to_park(self) -> None:
        for command in ("loop worker merge-local run-0123456789ab --target main", "gh pr merge 7",
                        "git push origin HEAD:main"):
            with self.subTest(command=command):
                reason = self.guard_says(command)
                self.assertNotIn("are parked", reason)
                self.assertIn("nothing was parked", reason)
                self.assertIn("park it with `loop pending park`", reason)
                self.assertEqual(1, len(reason.strip().splitlines()))

    def test_refusing_an_approval_does_not_suggest_parking_it(self) -> None:
        reason = self.guard_says("loop pending approve act-0123456789ab")
        self.assertIn("refused in an unattended run", reason)
        self.assertNotIn("loop pending park", reason)


class LeftAfterStopAt(_Run):
    """The job (fix-bug, stop_at review) chain holds security after review: the router refuses it in the run."""

    def test_the_report_names_the_stages_after_stop_at(self) -> None:
        self.steps(["brief"], [*START, "--text", "fix the add bug"], FIX, ["loop", "test"], *COMMIT,
                   ["loop", "verify", "stage", "security"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertIn("stop_at review: a person carries on from here", self.step("verify", "stage", "security")["out"])
        report = self.report()
        self.assertIn(LEFT, report, self.context())
        [line] = [row for row in report.split(LEFT, 1)[1].splitlines() if row.startswith("- ")]
        left = line[2:].split(":", 1)[0].split(", ")
        self.assertIn("security", left)
        self.assertNotIn("review", left)
        self.assertNotIn("test", left)
        self.assertIn("parks nothing for these", line)
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())

    def test_no_section_when_the_agent_started_no_chain(self) -> None:
        self.steps(["brief"], FIX, ["loop", "test"], *COMMIT, STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertNotIn("## Left for a person", self.report())


class NextTasksBuildsInTheRun(unittest.TestCase):
    def test_the_template_job_asks_for_no_workers(self) -> None:
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        [job] = [job for job in spec["jobs"] if job["id"] == "next-tasks"]
        self.assertNotIn("worker", job["request"])
        self.assertIn("this run's worktree", job["request"])

    def test_develop_product_says_the_same(self) -> None:
        text = (ROOT / "skills" / "develop-product" / "SKILL.md").read_text(encoding="utf-8")
        self.assertNotIn("runs in its own worker worktree", text)
        self.assertIn("built in the run's worktree, one commit per task", text)


class PlanLoopHintsParse(unittest.TestCase):
    def parses(self, line: str) -> list[str]:
        argv = shlex.split(line)
        self.assertEqual(argv[:2], ["loop", "plan-loop"], line)
        return loop_cli.build_parser().parse_args(argv[1:]).tokens

    def test_the_hints_name_forms_the_parser_accepts(self) -> None:
        template = (ROOT / "templates" / "main_plan.template.md").read_text(encoding="utf-8")
        scale = (SCRIPTS / "plan_scale.py").read_text(encoding="utf-8")
        self.assertIn("`loop plan-loop scale -- --write`", template)
        self.assertIn("`loop plan-loop scale -- --set platform`", scale)
        self.assertEqual(self.parses("loop plan-loop scale -- --write"), ["scale", "--write"])
        self.assertEqual(self.parses("loop plan-loop scale -- --set platform"), ["scale", "--set", "platform"])


if __name__ == "__main__":
    unittest.main()
