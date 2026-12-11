"""Where two parts of the unattended floor must agree, built separately in the same round.

- The schedule check and the unattended router agree on which stages need a person. A job whose
  `stop_at` the router skips while unattended would pass the check and then do nothing every
  night: the automation recipe's one stage (`automate`, exit `schedule-ready`) showed it.
- The guard hook lets an unattended agent park a step (`loop pending park`) however `loop` is
  spelled. `python .../loop_cli.py` is `loop`; the parked command's text is data, never run, so a
  `git push` inside `--command` must not be read as a push. The mapped `loop` call is still judged.
Temp folders and synthetic commands only.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import chain_router  # noqa: E402
import schedules as sch  # noqa: E402

CHAINS = chain_router.load()
HOOK = SCRIPTS / "hook_unattended_guard.py"
SCRUB = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE", "LOOP_RUN_HOME",
         "CLAUDE_PROJECT_DIR")

PARK = [
    'loop pending park --action push --subject loop/auto/x --command "git push origin loop/auto/x" --reason r',
    'python scripts/loop_cli.py pending park --action push --subject b --command "git push origin b" --reason r',
    'py -3 scripts/loop_cli.py pending park --action pr-ready --subject 12 --command "gh pr ready 12" --reason r',
    'python -m loop_cli pending park --action other --subject prod --command "vercel deploy --prod" --reason r',
    './scripts/loop_cli.py pending park --action comment --subject 7 --command "gh pr comment 7 --body hi" --reason r',
    'python scripts/scheduled_run.py run-stop --reason SC1 --note "git push was refused"',
]
STILL_REFUSED = [
    "python scripts/loop_cli.py pending approve act-1", "python scripts/loop_cli.py pending reject act-1",
    "python scripts/loop_cli.py run nightly", "python -m loop_cli run nightly", "python scripts/schedules.py on nightly",
    'python scripts/loop_cli.py pending park --action push --subject b --command "x" --reason r; git push',
    'python scripts/loop_cli.py pending park --action push --subject b --command "$(git push)" --reason r',
    "python -c \"import os; os.system('git push')\" scripts/loop_cli.py",
    'python scripts/other.py "git push origin main"', 'python $X pending park --command "git push"',
]


def _spec(**job: object) -> dict:
    base = {"id": "setup-nightly", "enabled": False, "request": "set up the nightly test job",
            "recipe": "fix-bug", "schedule": "0 3 * * *", "host": "github-actions",
            "done_when": "loop schedule check is green", "stop_at": "review", "delivery": "none", "inputs": {}}
    base.update(job)
    return {"version": 1,
            "defaults": {"timezone": "UTC", "tool": "claude", "budget": {"minutes": 60, "sessions": 4, "usd": 5},
                         "delivery": "branch", "notify": "none", "breaker": {"max_failed_in_a_row": 3}},
            "jobs": [base]}


class ScheduleRouterAgreement(unittest.TestCase):
    def test_a_job_cannot_stop_at_the_automate_stage(self) -> None:
        problems = sch.check(_spec(recipe="automation", stop_at="automate"), CHAINS)
        self.assertTrue(any("stop_at automate is not allowed" in p and "sets up a schedule" in p for p in problems),
                        problems)

    def test_every_recipe_stage_is_judged_the_same_by_both(self) -> None:
        named = CHAINS.get("named_chain", {}).get("stage", "named")
        seen = 0
        for recipe in CHAINS["recipes"]:
            for entry in recipe["stages"]:
                if entry["stage"] == named:
                    continue
                seen += 1
                with self.subTest(recipe=recipe["intent"], stage=entry["stage"]):
                    router = chain_router._needs_person(chain_router.resolve_stage(CHAINS, entry))
                    self.assertEqual(bool(sch._needs_person(CHAINS, entry)), router)
        self.assertGreater(seen, 0)


class GuardLetsARunParkSteps(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-park-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / ".git").mkdir()

    def hook(self, command: str) -> subprocess.CompletedProcess:
        env = {k: v for k, v in os.environ.items() if k not in SCRUB}
        env.update(PYTHONIOENCODING="utf-8", LOOP_UNATTENDED="1", LOOP_WORKSPACE=str(self.ws))
        payload = {"tool_name": "Bash", "cwd": str(self.ws), "tool_input": {"command": command}}
        return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(payload), capture_output=True,
                              text=True, encoding="utf-8", env=env, cwd=str(self.ws), timeout=60)

    def test_parking_is_allowed_whichever_way_loop_is_spelled(self) -> None:
        for command in PARK:
            with self.subTest(command=command):
                result = self.hook(command)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_the_mapped_loop_call_and_real_runs_are_still_refused(self) -> None:
        for command in STILL_REFUSED:
            with self.subTest(command=command):
                result = self.hook(command)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertIn("Loop guard", result.stderr)


if __name__ == "__main__":
    unittest.main()
