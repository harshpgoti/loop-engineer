"""F6, post-release exploration: `loop explore` walks the feature map against a URL a person names, through the
project's own harness, and files each failure as a parked issue draft plus a queued bug.

Every test builds its own temporary workspace with a synthetic feature map and a fake harness (a Python script run
with this interpreter). Nothing is installed, no browser is driven and nothing touches the network.
Run from scripts/: python -m unittest test_factory_explore
"""
from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as rules  # noqa: E402
import chain_router as cr  # noqa: E402
import explore  # noqa: E402
import intake  # noqa: E402
import loop_cli  # noqa: E402
import pending_writes  # noqa: E402
import runtime_storage  # noqa: E402
import schedules  # noqa: E402

CLI = SCRIPTS / "loop_cli.py"
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")
TOKEN = "ghp_" + "Ab1" * 12
URL = "https://staging.example.test/app"
MAP = (
    "# Feature map\n\n"
    "| id | Feature | Reached by | Paths | Journey | UI |\n"
    "|---|---|---|---|---|---|\n"
    "| checkout | Checkout | /checkout | src/ui/** | buy-one | yes |\n"
    "| search | Search | /search | src/search/** | find-one | yes |\n"
    "| profile | Profile | /me | src/me/** | edit-profile | yes |\n"
    "| orders-api | Orders API | GET /api/orders | src/api/** |  | no |\n"
)
HARNESS = r'''
import json, pathlib, sys, time
here = pathlib.Path(__file__).resolve().parent
args = sys.argv[1:]
with open(here / "calls.jsonl", "a", encoding="utf-8") as log:
    log.write(json.dumps(args) + "\n")
feature, url, evidence = args[0], args[1], args[2]
pathlib.Path(evidence, "shot.png").write_bytes(b"\x89PNG")
rules = json.loads((here / "rules.json").read_text(encoding="utf-8")) if (here / "rules.json").exists() else {}
print(f"driving {feature} at {url}")
if feature in rules.get("sleep", []):
    time.sleep(60)
code = rules.get("fail", {}).get(feature, 0)
if code:
    for i in range(60):
        print(f"noise line {i}")
    print("Authorization: token " + rules.get("token", ""))
    print(f"FAILED {feature}")
sys.exit(code)
'''
# A harness that starts a process holding its output (a dev server or browser it forgets to stop), then exits:
# checkout fails with 3, anything else passes.
LEAVES_A_PROCESS = r'''
import pathlib, subprocess, sys
here = pathlib.Path(__file__).resolve().parent
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], stdout=sys.stdout, close_fds=False)
with open(here / "pids.txt", "a", encoding="utf-8") as pids:
    pids.write(f"{child.pid}\n")
print(f"driving {sys.argv[1]}", flush=True)
sys.exit(3 if sys.argv[1] == "checkout" else 0)
'''
# A harness that starts a child which beats into a file, waits until it beats, then outlives any timeout.
STARTS_A_CHILD = r'''
import pathlib, subprocess, sys, time
here = pathlib.Path(__file__).resolve().parent
beat = here / "heartbeat.txt"
child = subprocess.Popen([sys.executable, "-c", (
    "import pathlib, sys, time\n"
    "beat = pathlib.Path(sys.argv[1])\n"
    "for _ in range(200):\n"
    "    with beat.open('a') as out: out.write('.')\n"
    "    time.sleep(0.1)\n"), str(beat)])
with open(here / "pids.txt", "a", encoding="utf-8") as pids:
    pids.write(f"{child.pid}\n")
while not beat.exists():
    time.sleep(0.05)
time.sleep(60)
'''


def _clean_env(**extra: str) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1", **extra)
    return env


class _Explore(unittest.TestCase):
    """A workspace (with a space in its path) holding a feature map, a fake harness and its explore.command."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = Path(tempfile.mkdtemp(prefix="explore-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.environ["LOOP_ENGINEER_HOME"] = str(self.tmp / "home")
        self.ws = self.tmp / "my product"
        (self.ws / ".loop").mkdir(parents=True)
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "FEATURE_MAP.md").write_text(MAP, encoding="utf-8")
        self.tools = self.tmp / "harness dir"
        self.tools.mkdir()
        self.harness = self.tools / "drive.py"
        self.harness.write_text(HARNESS, encoding="utf-8")
        self.config(f'"{sys.executable}" "{self.harness}" {{feature}} {{base_url}} {{evidence_dir}} '
                    "--journey={journey}")

    def config(self, command: str | None, timeout: object = 30) -> None:
        data = {} if command is None else {"explore": {"command": command, "timeout_s": timeout}}
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps(data), encoding="utf-8")

    def rules(self, **data) -> None:
        (self.tools / "rules.json").write_text(json.dumps({"token": TOKEN, **data}), encoding="utf-8")

    def calls(self) -> list[list[str]]:
        path = self.tools / "calls.jsonl"
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def run_explore(self, **kwargs) -> dict:
        kwargs.setdefault("url", URL)
        kwargs.setdefault("walks", 3)
        kwargs.setdefault("steps", 4)
        kwargs.setdefault("seed", 7)
        return explore.run(self.ws, **kwargs)

    def refused(self, needle: str, **kwargs) -> None:
        with self.assertRaises(explore.ExploreError) as caught:
            self.run_explore(**kwargs)
        self.assertIn(needle, str(caught.exception))
        self.assertEqual(self.calls(), [], "nothing runs before every input is checked")
        self.assertFalse((self.ws / explore.EXPLORE).exists())

    def loop(self, *argv: str, path: str | None = None) -> tuple[int, str, str]:
        env = _clean_env(LOOP_ENGINEER_HOME=str(self.tmp / "home"))
        if path:
            env["PATH"] = path + os.pathsep + env.get("PATH", "")
        done = subprocess.run([sys.executable, str(CLI), "--workspace", str(self.ws), *argv], text=True,
                              capture_output=True, check=False, encoding="utf-8", errors="replace", env=env)
        return done.returncode, done.stdout, done.stderr

    def stop_leftovers(self) -> None:
        """Stop what a harness left running (pids.txt), so the temp folder can go."""
        from scheduled_run import pid_alive

        path = self.tools / "pids.txt"
        pids = [int(line) for line in path.read_text(encoding="utf-8").split()] if path.exists() else []
        for pid in pids:
            with contextlib.suppress(OSError):
                os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))  # Windows: SIGTERM is TerminateProcess
        for _ in range(50):
            if not any(pid_alive(pid) for pid in pids):
                return
            time.sleep(0.1)

    def unattended(self, job: str = "explore-staging", url: str = URL):
        spec = {"version": 1, "jobs": [{
            "id": job, "enabled": True, "request": "explore the staging app with loop explore against inputs.url",
            "recipe": "issue-triage", "schedule": "45 3 * * *", "host": "cron", "done_when": "walked",
            "stop_at": "review", "delivery": "none", "inputs": {"url": url}}]}
        (self.ws / "plan" / "SCHEDULES.json").write_text(json.dumps(spec), encoding="utf-8")
        return mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": f"{job}-20261213T0345Z",
                                            "LOOP_RUN_JOB": job})


# ---------------------------------------------------------------------------- what must be there first


class Missing(_Explore):
    def test_without_explore_command_it_exits_2_naming_it(self) -> None:
        self.config(None)
        code, out, err = self.loop("explore", "--url", URL)
        self.assertEqual(code, 2, out + err)
        self.assertIn(".loop/dev_config.json has no explore.command", err)
        self.assertFalse((self.ws / explore.EXPLORE).exists())
        self.config("   ")
        self.refused("has no explore.command")

    def test_without_a_feature_map_or_a_journey_it_exits_2_naming_it(self) -> None:
        (self.ws / "plan" / "FEATURE_MAP.md").unlink()
        self.refused("plan/FEATURE_MAP.md")
        (self.ws / "plan" / "FEATURE_MAP.md").write_text(MAP.replace("buy-one", "").replace("find-one", "")
                                                         .replace("edit-profile", ""), encoding="utf-8")
        self.refused("Journey")
        code, _, err = self.loop("explore", "--url", URL)
        self.assertEqual(code, 2)
        self.assertIn("Journey", err)

    def test_without_a_url_it_exits_2(self) -> None:
        self.refused("name the app to explore", url=None)

    def test_the_bounds_are_walks_1_to_20_and_steps_1_to_12(self) -> None:
        for kwargs in ({"walks": 0}, {"walks": 21}, {"steps": 0}, {"steps": 13}, {"walks": True}):
            with self.subTest(**kwargs):
                self.refused("must be a whole number", **kwargs)
        code, _, err = self.loop("explore", "--url", URL, "--walks", "21")
        self.assertEqual(code, 2)
        self.assertIn("--walks", err)
        done = self.run_explore(walks=20, steps=1)
        self.assertEqual(len(done["results"]), 20)

    def test_a_broken_command_is_refused_before_any_step(self) -> None:
        cases = {f'"{sys.executable}" "{self.harness}" {{feature}} {{secret}}': "{secret}",
                 f'"{sys.executable}" "{self.harness}" {{base_url}}': "{feature} or {journey}",
                 "{feature} --url {base_url}": "program",
                 "no-such-harness-f6 {feature}": "not found"}
        for command, needle in cases.items():
            with self.subTest(command=command):
                self.config(command)
                self.refused(needle)
        for timeout in (0, 3601, "120", True):
            with self.subTest(timeout=timeout):
                self.config(f'"{sys.executable}" "{self.harness}" {{feature}}', timeout)
                self.refused("timeout_s")

    @unittest.skipUnless(os.name == "nt", "Windows batch files")
    def test_a_windows_batch_file_is_refused_as_a_shell(self) -> None:
        shim = self.tools / "drive.cmd"
        shim.write_text("@echo off\r\nexit /b 0\r\n", encoding="utf-8")
        self.config(f'"{shim}" {{feature}} {{base_url}}')
        self.refused("batch file")

    def test_a_harness_this_machine_cannot_start_is_refused_not_filed_as_app_bugs(self) -> None:
        # drive.py itself: on Windows not an .exe, elsewhere not executable (written without the exec bit).
        self.config(f'"{self.harness}" {{feature}} {{base_url}} {{evidence_dir}}')
        self.refused("name its interpreter first")
        code, out, err = self.loop("explore", "--url", URL, "--walks", "3", "--steps", "2", "--seed", "5")
        self.assertEqual(code, 2, out + err)
        self.assertIn(str(self.harness), err)
        self.assertEqual(pending_writes.list_actions(self.ws), [])
        self.assertEqual(intake.items(self.ws), {})

    def test_a_program_that_still_does_not_start_stops_the_walks_and_files_nothing(self) -> None:
        gone = str(self.tmp / ("gone.exe" if os.name == "nt" else "gone"))
        with mock.patch.object(explore, "program", return_value=gone):
            done = self.run_explore(walks=3, steps=2)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = explore.cli(self.ws, argparse.Namespace(url=URL, env="", walks=3, steps=2, seed=7))
        self.assertEqual(len(done["results"]), 1, "the same program would not start for the other walks")
        step = done["results"][0]["steps"][0]
        self.assertEqual((step["status"], step["exit_code"]), (explore.NOT_STARTED, explore.MISSING_EXIT))
        self.assertIsNone(done["results"][0]["failed_at"])
        self.assertTrue(done["stopped"].startswith("w1 step 1 "), done["stopped"])
        self.assertEqual(done["failures"], [], "the app never ran: nothing to file")
        self.assertEqual(pending_writes.list_actions(self.ws), [])
        self.assertEqual(intake.items(self.ws), {})
        self.assertTrue((done["folder"] / "walks.json").is_file())
        self.assertEqual(code, 2, out.getvalue() + err.getvalue())
        self.assertIn("the harness did not start", out.getvalue() + err.getvalue())

    def test_a_program_path_is_read_from_the_code_root_in_every_form(self) -> None:
        name = "drive-tool.exe" if os.name == "nt" else "drive-tool"
        tool = self.ws / name
        tool.write_bytes(b"")
        tool.chmod(0o755)
        self.assertNotEqual(Path.cwd().resolve(), self.ws)
        forms = [f"./{name}", f"sub/../{name}" if os.name == "nt" else f"./././{name}"]
        forms += [f".\\{name}"] if os.name == "nt" else []
        for form in forms:
            with self.subTest(form=form):
                self.assertEqual(Path(explore.program(form, self.ws)).resolve(), tool.resolve())

    def test_the_module_runs_on_its_own(self) -> None:
        env = _clean_env(LOOP_ENGINEER_HOME=str(self.tmp / "home"))
        for argv, code, needle in ((["--help"], 0, "--url"),
                                   (["--workspace", str(self.ws), "--url", "file:///etc/passwd"], 2,
                                    "not http or https")):
            with self.subTest(argv=argv):
                done = subprocess.run([sys.executable, str(SCRIPTS / "explore.py"), *argv], text=True,
                                      capture_output=True, check=False, encoding="utf-8", env=env)
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                self.assertIn(needle, done.stdout + done.stderr)


# ---------------------------------------------------------------------------- the URL


class Url(_Explore):
    def test_only_http_and_https_with_a_host_and_no_credentials(self) -> None:
        for bad in ("file:///etc/passwd", "ftp://staging.example.test", "javascript:alert(1)", "http://",
                    "https://user:pw@staging.example.test", "https://staging.example.test/a b",
                    "https://staging.example.test/'x", "https://staging.example.test:99999", "", 5):
            with self.subTest(url=bad):
                self.assertTrue(explore.url_problem(bad))
        for good in ("http://localhost:3000", "https://staging.example.test/app?x=1&y=2#top"):
            with self.subTest(url=good):
                self.assertEqual(explore.url_problem(good), "")
        self.refused("is not http or https", url="file:///etc/passwd")
        code, _, err = self.loop("explore", "--url", "file:///etc/passwd")
        self.assertEqual(code, 2)
        self.assertIn("not http or https", err)

    def test_production_is_never_explored(self) -> None:
        for env in ("prod", "production", "prod-eu"):
            with self.subTest(env=env):
                self.refused("never drives production", url=None, env=env)

    def test_env_takes_the_one_url_the_inventory_records(self) -> None:
        def inventory(*rows: str) -> None:
            (self.ws / "plan" / "CLOUD_INVENTORY.md").write_text(
                "# Cloud Inventory\n\n| ID | Env | Provider | Service | Resource | Purpose | Scope | Region | Created "
                "| Status | Teardown |\n|---|---|---|---|---|---|---|---|---|---|---|\n" + "".join(rows),
                encoding="utf-8")

        self.refused("no URL recorded for staging", url=None, env="staging")
        inventory("| r1 | staging | fly | app | https://shop-staging.example.test | web app | - | ams | 2026-12-01 | "
                  "active | fly apps destroy |\n",
                  "| r2 | staging | fly | app | https://old-staging.example.test | old app | - | ams | 2026-11-01 | "
                  "deleted | - |\n",
                  "| r3 | dev | fly | app | https://dev.example.test | dev app | - | ams | 2026-12-01 | active | - |\n")
        self.assertEqual(explore.resolve_url(self.ws, None, "staging"),
                         ("https://shop-staging.example.test", "plan/CLOUD_INVENTORY.md for staging"))
        self.assertEqual(explore.resolve_url(self.ws, None, "stage")[0], "https://shop-staging.example.test")
        inventory("| r1 | staging | fly | app | https://a.example.test | web | - | ams | 2026-12-01 | active | - |\n",
                  "| r2 | staging | fly | api | api | serves https://b.example.test. | - | ams | 2026-12-01 | active "
                  "| - |\n")
        self.refused("pick one with --url", url=None, env="staging")
        self.assertEqual(explore.resolve_url(self.ws, URL, "staging"), (URL, "--url"))

    def test_an_unattended_run_explores_only_its_job_s_inputs_url(self) -> None:
        with self.unattended(url=""):
            self.refused("not set for job explore-staging", url=URL)
        with self.unattended(), mock.patch.dict(os.environ, {"LOOP_RUN_JOB": "other-job"}):
            self.refused("not set for job other-job", url=URL)
        with self.unattended():
            self.assertEqual(explore.resolve_url(self.ws, None), (URL, "the job's inputs.url"))
            self.assertEqual(explore.resolve_url(self.ws, URL)[0], URL)
            self.refused("refused in an unattended run", url="https://elsewhere.example.test")
            done = self.run_explore(url=None, walks=1, steps=1)
        self.assertEqual((done["url"], done["run_id"]), (URL, "explore-staging-20261213T0345Z"))

    def test_an_unattended_run_never_takes_the_inventory_s_url_its_job_does_not_name(self) -> None:
        (self.ws / "plan" / "CLOUD_INVENTORY.md").write_text(
            "# Cloud Inventory\n\n| ID | Env | Provider | Service | Resource | Purpose | Scope | Region | Created | "
            "Status | Teardown |\n|---|---|---|---|---|---|---|---|---|---|---|\n| r1 | staging | fly | app | "
            "https://inventory-staging.example.test | web | - | ams | 2026-12-01 | active | - |\n", encoding="utf-8")
        self.assertEqual(explore.resolve_url(self.ws, None, "staging")[0], "https://inventory-staging.example.test",
                         "attended, --env takes the inventory's URL")
        with self.unattended(url=""):
            self.refused("not set for job explore-staging", url=None, env="staging")
        with self.unattended(), mock.patch.dict(os.environ, {"LOOP_RUN_JOB": "nightly-triage"}):
            self.refused("not set for job nightly-triage", url=None, env="staging")
        with self.unattended():
            self.assertEqual(explore.resolve_url(self.ws, None, "staging"), (URL, "the job's inputs.url"))

    def test_a_url_carrying_a_credential_is_refused_and_never_shown(self) -> None:
        secret = "s3cr3tValue123456"
        url = f"https://staging.example.test/app?token={secret}&x=1"
        self.assertIn("carries a credential", explore.url_problem(url))
        self.refused("carries a credential", url=url)
        code, out, err = self.loop("explore", "--url", url)
        self.assertEqual(code, 2, out + err)
        self.assertIn("carries a credential", err)
        self.assertNotIn(secret, out + err)
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        job = next(job for job in spec["jobs"] if job["id"] == "explore-staging")
        job["inputs"]["url"] = url
        problems = " ".join(schedules.check(spec))
        self.assertIn("carries a credential", problems)
        self.assertNotIn(secret, problems)


# ---------------------------------------------------------------------------- the walks


class Walks(_Explore):
    def test_the_harness_gets_one_feature_per_call_as_argv_never_through_a_shell(self) -> None:
        url = "https://staging.example.test/?a=1&b=$(whoami);c|d"
        self.run_explore(url=url, walks=1, steps=2)
        calls = self.calls()
        self.assertEqual(len(calls), 2)
        journeys = {"checkout": "buy-one", "search": "find-one", "profile": "edit-profile"}
        for args in calls:
            feature, base_url, evidence, journey = args
            self.assertIn(feature, journeys, "only features with a Journey are walked")
            self.assertEqual(base_url, url)
            self.assertTrue(Path(evidence).is_dir(), evidence)
            self.assertIn("my product", evidence)
            self.assertEqual(journey, f"--journey={journeys[feature]}")

    def test_the_same_seed_replays_the_same_walks(self) -> None:
        first = self.run_explore(seed=42, walks=5, steps=6)
        calls = [args[0] for args in self.calls()]
        (self.tools / "calls.jsonl").unlink()
        second = self.run_explore(seed=42, walks=5, steps=6)
        self.assertEqual([w["sequence"] for w in first["results"]], [w["sequence"] for w in second["results"]])
        self.assertEqual(calls, [args[0] for args in self.calls()])
        self.assertEqual(explore.plan_walks(["a", "b", "c"], 5, 6, 42), explore.plan_walks(["a", "b", "c"], 5, 6, 42))
        self.assertNotEqual(explore.plan_walks(["a", "b", "c"], 5, 6, 42), explore.plan_walks(["a", "b", "c"], 5, 6, 43))
        data = json.loads((first["folder"] / "walks.json").read_text(encoding="utf-8"))
        self.assertEqual((data["seed"], data["walks"], data["steps"], data["url"]), (42, 5, 6, URL))
        self.assertIn("--seed 42", data["replay"])
        self.assertEqual([row["id"] for row in data["features"]], ["checkout", "search", "profile"])

    def test_without_a_seed_one_is_drawn_and_recorded_so_it_replays(self) -> None:
        first = self.run_explore(seed=None)
        self.assertIsInstance(first["seed"], int)
        self.assertIn(f"--seed {first['seed']}", first["replay"])
        again = self.run_explore(seed=first["seed"])
        self.assertEqual([w["sequence"] for w in first["results"]], [w["sequence"] for w in again["results"]])

    def test_a_walk_stops_at_its_first_failed_step(self) -> None:
        self.rules(fail={"checkout": 3})
        done = self.run_explore(seed=11, walks=6, steps=8)
        ran = 0
        for walk in done["results"]:
            with self.subTest(walk=walk["walk"]):
                self.assertEqual(len(walk["sequence"]), 8)
                if "checkout" in walk["sequence"]:
                    first = walk["sequence"].index("checkout") + 1
                    self.assertEqual(walk["failed_at"], first)
                    self.assertEqual(len(walk["steps"]), first)
                    self.assertEqual(walk["steps"][-1]["status"], "fail")
                else:
                    self.assertIsNone(walk["failed_at"])
                ran += len(walk["steps"])
        self.assertEqual(ran, len(self.calls()))
        self.assertTrue(any(walk["failed_at"] for walk in done["results"]))

    def test_a_step_past_its_timeout_fails_and_is_stopped(self) -> None:
        self.rules(sleep=["search"])
        self.config(f'"{sys.executable}" "{self.harness}" {{feature}} {{base_url}} {{evidence_dir}} x', 1)
        (self.ws / "plan" / "FEATURE_MAP.md").write_text(MAP.replace("buy-one", "").replace("edit-profile", ""),
                                                         encoding="utf-8")
        done = self.run_explore(walks=1, steps=2)
        step = done["results"][0]["steps"][0]
        self.assertEqual((step["feature"], step["exit_code"], step["status"]), ("search", 124, "timeout"))
        self.assertLess(step["duration_s"], 30)
        self.assertEqual(len(done["results"][0]["steps"]), 1)

    def test_a_timeout_stops_what_the_harness_started_too(self) -> None:
        harness = self.tools / "starts.py"
        harness.write_text(STARTS_A_CHILD, encoding="utf-8")
        self.addCleanup(self.stop_leftovers)
        self.config(f'"{sys.executable}" "{harness}" {{feature}} {{base_url}}', 4)
        done = self.run_explore(walks=1, steps=1)
        self.assertEqual(done["results"][0]["steps"][0]["status"], "timeout")
        beat = self.tools / "heartbeat.txt"
        self.assertTrue(beat.exists(), "the child ran before the timeout")
        before = beat.stat().st_size
        time.sleep(1.5)
        self.assertEqual(beat.stat().st_size, before, "the harness's child still runs after the timeout")

    def test_a_process_the_harness_leaves_running_never_loses_the_walks(self) -> None:
        harness = self.tools / "leaves.py"
        harness.write_text(LEAVES_A_PROCESS, encoding="utf-8")
        self.addCleanup(self.stop_leftovers)
        self.config(f'"{sys.executable}" "{harness}" {{feature}} {{evidence_dir}}')
        temp = self.tmp / "os temp"
        temp.mkdir()
        with mock.patch.object(tempfile, "tempdir", str(temp)):
            done = self.run_explore(walks=3, steps=2, seed=3)
        self.assertTrue((done["folder"] / "walks.json").is_file())
        self.assertTrue(done["failures"], [walk["sequence"] for walk in done["results"]])
        self.assertTrue(all(failure.get("action") and failure.get("queue") for failure in done["failures"]))
        if os.name == "nt":  # elsewhere an open file can be removed, so nothing is left behind
            self.assertTrue(any("still running" in note for note in done["notes"]), done["notes"])


# ---------------------------------------------------------------------------- what a failure leaves


class Failures(_Explore):
    def failing_run(self, **kwargs) -> dict:
        self.rules(fail={"checkout": 3})
        kwargs.setdefault("seed", 11)
        kwargs.setdefault("walks", 6)
        kwargs.setdefault("steps", 8)
        return self.run_explore(**kwargs)

    def test_each_failed_walk_has_a_repro_with_everything_and_no_secret(self) -> None:
        self.config(f'"{sys.executable}" "{self.harness}" {{feature}} {{base_url}} {{evidence_dir}} x --auth={TOKEN}')
        done = self.failing_run()
        self.assertNotIn(TOKEN, (done["folder"] / "walks.json").read_text(encoding="utf-8"))
        walk = next(walk for walk in done["results"] if walk["failed_at"])
        repro = done["folder"] / f"{walk['walk']}.md"
        self.assertEqual(walk["repro"], repro.relative_to(self.ws).as_posix())
        text = repro.read_text(encoding="utf-8")
        step = walk["steps"][-1]
        for needle in (URL, f"Seed: {done['seed']}", " -> ".join(f"`{f}`" for f in walk["sequence"][:step["step"]]),
                       f"Failing step: {step['step']}, `checkout`", "Exit code: 3", "FAILED checkout",
                       "noise line 59", f"{step['evidence_dir']}/shot.png", f"{step['evidence_dir']}/",
                       f"loop explore --url {URL} --walks 6 --steps 8 --seed {done['seed']}"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        self.assertNotIn("noise line 20\n", text, "only the last 40 lines")
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(TOKEN, (self.ws / step["evidence_dir"] / explore.OUTPUT).read_text(encoding="utf-8"))
        lines = text.split("```text\n", 1)[1].split("\n```", 1)[0].splitlines()
        self.assertEqual(len(lines), explore.TAIL_LINES)
        passed = [walk for walk in done["results"] if not walk["failed_at"]]
        self.assertTrue(all(not (done["folder"] / f"{walk['walk']}.md").exists() for walk in passed))

    def test_each_failure_parks_one_issue_draft_that_approving_only_prints(self) -> None:
        done = self.failing_run()
        keys = {f"checkout:{walk['failed_at']}:3" for walk in done["results"] if walk["failed_at"]}
        drafts = [a for a in pending_writes.list_actions(self.ws) if a["action"] == "issue-draft"]
        self.assertEqual({a["subject"] for a in drafts}, {f"explore {key}" for key in keys})
        self.assertEqual(len(drafts), len(keys), "one per failing feature, step and exit code")
        failing_walks = sum(1 for walk in done["results"] if walk["failed_at"])
        self.assertGreater(failing_walks, len(keys), "the seed gives two walks failing alike: deduped")
        draft = drafts[0]
        repro = (self.ws / draft["evidence"][0]).resolve().as_posix()
        self.assertRegex(draft["command"], r'^gh issue create --title "explore: checkout fails at step \d+ \(exit 3\)" '
                                           r'--body-file "' + re.escape(repro) + '"$')
        self.assertEqual(draft["status"], "proposed")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        marker = self.tmp / "gh-ran"
        if os.name == "nt":
            (bin_dir / "gh.cmd").write_text(f'@echo off\r\necho ran> "{marker}"\r\n', encoding="utf-8")
        else:
            (bin_dir / "gh").write_text(f'#!/bin/sh\necho ran > "{marker}"\n', encoding="utf-8")
            (bin_dir / "gh").chmod(0o755)
        code, out, err = self.loop("pending", "approve", draft["id"], path=str(bin_dir))
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"now run: {draft['command']}", out)
        self.assertFalse(marker.exists(), "approving an issue draft runs nothing")
        status = {a["id"]: a["status"] for a in pending_writes.list_actions(self.ws)}
        self.assertEqual(status[draft["id"]], "approved")

    def test_each_failure_queues_one_agent_lane_bug_for_a_fix_job(self) -> None:
        done = self.failing_run()
        queued = [item for item in intake.items(self.ws).values() if item["source"] == "explore"]
        self.assertEqual({item["ref"] for item in queued}, {f["key"] for f in done["failures"]})
        for item in queued:
            with self.subTest(ref=item["ref"]):
                self.assertEqual((item["kind"], item["customer"], item["lane"], item["state"]),
                                 ("bug", False, "agent", "open"))
                self.assertRegex(item["ref"], r"^checkout:\d+:3$")
        again = self.failing_run()
        self.assertTrue(all(f["queued"] is False for f in again["failures"]))
        self.assertEqual(len([i for i in intake.items(self.ws).values() if i["source"] == "explore"]), len(queued))
        drafts = [a for a in pending_writes.list_actions(self.ws) if a["action"] == "issue-draft"]
        self.assertEqual(len(drafts), len(queued), "an open draft is not parked twice")

    def test_an_unattended_run_files_its_failures_under_its_run(self) -> None:
        with self.unattended():
            done = self.failing_run(url=None)
        self.assertTrue(done["failures"])
        drafts = [a for a in pending_writes.list_actions(self.ws) if a["action"] == "issue-draft"]
        self.assertTrue(all("explore-staging-20261213T0345Z" in pending_writes.run_ids(a) for a in drafts))
        items = [i for i in intake.items(self.ws).values() if i["source"] == "explore"]
        self.assertTrue(all(item["added_by"] == "explore-staging-20261213T0345Z" for item in items))

    def test_the_cli_says_0_for_a_clean_run_and_1_when_it_filed(self) -> None:
        code, out, err = self.loop("explore", "--url", URL, "--walks", "2", "--steps", "2", "--seed", "3")
        self.assertEqual(code, 0, out + err)
        self.assertIn("w1: pass", out)
        self.rules(fail={"checkout": 3, "search": 3, "profile": 3})
        code, out, err = self.loop("explore", "--url", URL, "--walks", "2", "--steps", "2", "--seed", "3")
        self.assertEqual(code, 1, out + err)
        self.assertIn("issue-draft; approve: loop pending approve act-", out)
        self.assertIn("queued Q-", out)
        self.assertNotIn(TOKEN, out + err)

    def test_an_approved_draft_is_not_offered_for_approval_again(self) -> None:
        self.rules(fail={"checkout": 3, "search": 3, "profile": 3})
        argv = ("explore", "--url", URL, "--walks", "2", "--steps", "2", "--seed", "3")
        code, out, err = self.loop(*argv)
        self.assertEqual(code, 1, out + err)
        draft = next(a for a in pending_writes.list_actions(self.ws) if a["action"] == "issue-draft")
        code, out, err = self.loop("pending", "approve", draft["id"])
        self.assertEqual(code, 0, out + err)
        code, out, err = self.loop(*argv)
        self.assertEqual(code, 1, out + err)
        self.assertNotIn(f"loop pending approve {draft['id']}", out)
        self.assertIn(f"issue draft {draft['id']} is already approved", out)

    def test_a_rejected_draft_stays_rejected(self) -> None:
        first = self.failing_run()
        key = first["failures"][0]["key"]
        draft = next(a for a in pending_writes.list_actions(self.ws) if a["subject"] == f"explore {key}")
        pending_writes.reject_action(self.ws, draft["id"])
        item = next(i for i in intake.items(self.ws).values() if i["ref"] == key)
        intake.close(self.ws, item["id"], why="a person looked: not a bug")  # a closed ref would be queued anew
        code, out, err = self.loop("explore", "--url", URL, "--walks", "6", "--steps", "8", "--seed", "11")
        self.assertEqual(code, 1, out + err)
        lines = [line for line in out.splitlines() if draft["id"] in line]
        self.assertEqual(len(lines), 1, out)
        self.assertIn("was rejected by a person, so it is not parked or queued again", lines[0])
        same = [a for a in pending_writes.list_actions(self.ws) if a["subject"] == f"explore {key}"]
        self.assertEqual([(a["id"], a["status"]) for a in same], [(draft["id"], "rejected")])
        self.assertEqual([i["state"] for i in intake.items(self.ws).values() if i["ref"] == key], ["closed"])
        walks = json.loads(Path(self.ws, out.split("walks: ", 1)[1].splitlines()[0]).read_text(encoding="utf-8"))
        failure = next(f for f in walks["failures"] if f["key"] == key)
        self.assertEqual(failure["rejected"], draft["id"])
        self.assertTrue((self.ws / failure["repro"]).is_file(), "the walk's repro is still written")
        others = [f for f in walks["failures"] if f["key"] != key]
        self.assertTrue(all(f.get("action") and f.get("queue") for f in others), "other failures are still filed")

    def test_inside_a_run_s_worktree_the_printed_paths_and_the_queued_repro_resolve(self) -> None:
        worktree = self.ws / ".loop" / "runs" / "explore-staging" / "s1" / "wt"
        worktree.mkdir(parents=True)
        self.rules(fail={"checkout": 3})
        args = argparse.Namespace(url=None, env="", walks=6, steps=8, seed=11)
        out = io.StringIO()
        with self.unattended(), mock.patch.dict(os.environ, {"LOOP_RUN_HOME": str(self.ws)}), \
                contextlib.redirect_stdout(out):
            code = explore.cli(worktree, args)
        self.assertEqual(code, 1, out.getvalue())
        printed = [line.split(" - repro ", 1)[1] for line in out.getvalue().splitlines() if " - repro " in line]
        printed += [line.split("walks: ", 1)[1] for line in out.getvalue().splitlines() if line.startswith("walks: ")]
        self.assertGreater(len(printed), 1, out.getvalue())
        for path in printed:
            with self.subTest(path=path):
                self.assertTrue((worktree / path).is_file(), "the path resolves from the run's worktree")
        items = [i for i in intake.items(self.ws).values() if i["source"] == "explore"]
        self.assertTrue(items)
        for item in items:
            with self.subTest(item=item["id"]):
                repro = item["detail"].split("repro ", 1)[1].split("; replay: ", 1)[0]
                self.assertTrue((worktree / repro).is_file(), "a fix job's worktree opens the queued repro")

    def test_issue_draft_is_an_action_name_a_person_cannot_park_by_hand(self) -> None:
        self.assertIn("issue-draft", pending_writes.ACTION_NAMES)
        self.assertNotIn("issue-draft", pending_writes.SELF_APPLYING)
        self.assertNotIn("issue-draft", loop_cli.PARK_ACTIONS)
        self.assertIn("explore", intake.SOURCES)


# ---------------------------------------------------------------------------- the rest of the factory


class Wiring(unittest.TestCase):
    def template(self) -> dict:
        return json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))

    def test_the_template_job_is_off_names_no_url_and_runs_explore(self) -> None:
        spec = self.template()
        job = next(job for job in spec["jobs"] if job["id"] == "explore-staging")
        self.assertEqual((job["enabled"], job["recipe"], job["stop_at"], job["inputs"]),
                         (False, "issue-triage", "review", {"url": ""}))
        self.assertEqual(job["request"],
                         "explore the staging app with loop explore against inputs.url and file what fails")
        self.assertIn("Bash(loop explore:*)", job["allow"])
        self.assertNotIn(job["host"], schedules.AWAY_HOSTS, "the walks, drafts and queue live on this machine")
        self.assertFalse(job.get("factory"))
        self.assertEqual(schedules.check(spec), [])

    def test_schedule_check_fails_an_enabled_explore_job_without_a_url(self) -> None:
        spec = self.template()
        job = next(job for job in spec["jobs"] if job["id"] == "explore-staging")
        job["enabled"] = True
        problems = schedules.check(spec)
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("job explore-staging: runs loop explore with an empty inputs.url", problems[0])
        job["inputs"]["url"] = URL
        self.assertEqual(schedules.check(spec), [])
        job["inputs"]["url"] = "file:///etc/passwd"
        job["enabled"] = False
        self.assertIn("not http or https", " ".join(schedules.check(spec)))
        brief = next(job for job in spec["jobs"] if job["id"] == "morning-brief")
        brief["enabled"], brief["allow"] = True, ["Bash(loop explore:*)"]
        job["inputs"]["url"] = URL
        self.assertIn("job morning-brief: runs loop explore with an empty inputs.url", " ".join(schedules.check(spec)))
        self.assertFalse(explore.job_runs_explore({"request": "loop explore-later", "allow": ["Bash(loop status:*)"]}))

    def test_schedule_check_keeps_an_explore_job_on_this_machine(self) -> None:
        spec = self.template()
        job = next(job for job in spec["jobs"] if job["id"] == "explore-staging")
        job.update(enabled=True, inputs={"url": URL})
        self.assertEqual(schedules.check(spec), [])
        for host in schedules.AWAY_HOSTS:
            for enabled in (True, False):
                with self.subTest(host=host, enabled=enabled):
                    job.update(host=host, enabled=enabled)
                    problems = schedules.check(spec)
                    self.assertEqual(len(problems), 1, problems)
                    self.assertIn("job explore-staging: runs loop explore", problems[0])
                    self.assertIn(f"a {host} run starts from a fresh checkout", problems[0])

    def test_a_closed_deploy_suggests_exploring_it_but_never_production(self) -> None:
        def printed(stage: str, env: str, ok: bool = True, as_json: bool = False) -> str:
            args = argparse.Namespace(stage=stage, env=env, evidence="", waiver=None, override_red=False,
                                      json=as_json)
            result = {"ok": ok, "blocked": False, "evidence_id": "V-1" if ok else "", "reason": "synthetic"}
            out = io.StringIO()
            with mock.patch.object(cr, "verify_stage", return_value=result), contextlib.redirect_stdout(out):
                cr._verify(Path("."), args)
            return out.getvalue()

        lines = printed("deploy", "staging").splitlines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[1].startswith("next: loop explore --env staging"), lines)
        for stage, env, ok, as_json in (("deploy", "prod", True, False), ("deploy", "production", True, False),
                                        ("deploy", "staging", False, False), ("test", "staging", True, False),
                                        ("deploy", "", True, False), ("deploy", "staging", True, True)):
            with self.subTest(stage=stage, env=env, ok=ok, json=as_json):
                self.assertNotIn("loop explore", printed(stage, env, ok, as_json))

    def test_the_explore_folder_is_registered_runtime_storage(self) -> None:
        self.assertIn("explore", runtime_storage.FOLDERS)
        with tempfile.TemporaryDirectory() as name:
            ws = Path(name).resolve()
            (ws / ".loop" / "explore" / "20261213T034500Z-abc123").mkdir(parents=True)
            self.assertNotIn(".loop/explore", runtime_storage._entries(ws).values())
        self.assertIsNone(runtime_storage.write_block("Write", {"file_path": ".loop/explore/x/walks.json"}))

    def test_loop_explore_is_allowed_unattended_and_its_config_stays_on_the_leash(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            ws = Path(name).resolve()
            (ws / ".git").mkdir()
            (ws / "plan").mkdir()
            (ws / "plan" / "main_plan.md").write_text("# plan\n", encoding="utf-8")
            data = {"hook_event_name": "PreToolUse", "tool_name": "Bash", "cwd": str(ws),
                    "tool_input": {"command": f"loop explore --url {URL} --walks 3 --seed 7"}}
            self.assertIsNone(rules.decide(data, unattended_mode=True, workspace=ws)[0])
        self.assertTrue(rules.is_leash_path(".loop/dev_config.json"))
        self.assertTrue(rules.is_leash_path("plan/SCHEDULES.json"))

    def test_the_app_driver_skill_carries_the_explore_contract_within_its_cap(self) -> None:
        text = (ROOT / "skills" / "app-driver" / "SKILL.md").read_text(encoding="utf-8")
        for needle in ("`loop explore`", "{feature}", "{base_url}", "{evidence_dir}", "timeout_s", "never runs through "
                       "a shell", "exits 0 for a pass", "one harness\ncall a feature", "never production"):
            with self.subTest(needle=needle):
                self.assertIn(needle, text)
        body = re.sub(r"^---\n.*?\n---\n", "", text, flags=re.S)
        self.assertLessEqual(len(body.split()), 1000)
        description = re.search(r"^description:\s*\"?(.*?)\"?$", text, re.M).group(1)
        self.assertLessEqual(len(description.split()), 25)
        import validate_template

        self.assertIn("explore", validate_template.loop_subcommands())
        errors: list[str] = []
        validate_template.check_command_reachability(errors)
        self.assertFalse([error for error in errors if "explore" in error], errors)
        contract = " ".join((ROOT / "skills" / "loop-engine" / "unattended.md").read_text(encoding="utf-8").split())
        self.assertIn("`loop explore` walks only the URL in its job's `inputs.url`", contract)
        self.assertIn("a person files the issue", contract)


if __name__ == "__main__":
    unittest.main()
