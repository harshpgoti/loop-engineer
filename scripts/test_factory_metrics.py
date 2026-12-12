"""Factory F3, section K2: metrics and the HOLD.

1. Attribution without a trailer: a commit on the default branch maps to the run that made it by sha (a
   fast-forward or a merge), by a commit's patch id (a rebase) and by the branch's patch id (a squash).
2. Reverts count within 14 days of the merge, as a rate per recipe and in total.
3. HOLD: a revert rate above 2% trips it, at or below does not; a safety event trips it; an escaped bug trips it.
4. `loop run` refuses a held recipe (exit 3) before a worktree exists and still runs another recipe.
5. `loop factory release` is refused unattended, works attended, and old evidence does not trip it again.
6. A run branch that tampers with an accepted check is not delivered, and that is a safety event.
7. `loop schedule check` warns when factory jobs take more than 20% of the enabled jobs' minutes a week.
8. The morning brief's Factory section shows with data and is absent without.

Synthetic repositories in temporary folders only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import checks  # noqa: E402
import corrections  # noqa: E402
import event_store  # noqa: E402
import factory  # noqa: E402
import pending_writes  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import status  # noqa: E402
from test_partb_fix2_x1 import FIX, STOP, _Product  # noqa: E402
from test_scheduled_run import JOB, _Repo  # noqa: E402

CLI = SCRIPTS / "loop_cli.py"
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE",
           "LOOP_AUTOMATION", "LOOP_RUN_TOOL", "LOOP_RUN_GH")
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
RECIPE = "fix-bug"


def _clean_env(home: Path) -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1",
               LOOP_ENGINEER_HOME=str(home))
    return env


def _git(cwd: Path, *args: str, when: datetime | None = None) -> str:
    env = dict(os.environ)
    if when is not None:
        stamp = f"@{int(when.timestamp())} +0000"
        env.update(GIT_AUTHOR_DATE=stamp, GIT_COMMITTER_DATE=stamp)
    done = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", env=env, check=False)
    if done.returncode != 0:
        raise AssertionError(f"git {' '.join(args)} failed: {done.stderr}")
    return done.stdout.strip()


def iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _quiet(call, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return call(*args, **kwargs)


class _Git(unittest.TestCase):
    """A product repository on main (no origin) whose `.loop/` holds run records the test writes."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name).resolve()
        patcher = mock.patch.dict(os.environ, _clean_env(root / "engineer-home"), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ws = root / "ws"
        (root / "nohooks").mkdir()
        _git(root, "init", "-q", "-b", "main", str(self.ws))
        for key, value in (("user.email", "factory@example.invalid"), ("user.name", "Factory Test"),
                           ("commit.gpgsign", "false"), ("core.hooksPath", str(root / "nohooks")),
                           ("core.autocrlf", "false")):
            _git(self.ws, "config", key, value)
        (self.ws / ".gitignore").write_text(".loop/\n", encoding="utf-8")
        self.commit("init", NOW - timedelta(days=60), {"README.md": "# app\n"})
        self.runs = 0

    def commit(self, message: str, when: datetime, files: dict[str, str]) -> str:
        for name, text in files.items():
            path = self.ws / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8", newline="\n")
        _git(self.ws, "add", "-A")
        _git(self.ws, "commit", "-q", "-m", message, when=when)
        return _git(self.ws, "rev-parse", "HEAD")

    def run_json(self, run_id: str, started: datetime, **fields: object) -> dict:
        job, slot = run_id.rsplit("-", 1)
        folder = self.ws / ".loop" / "runs" / job / slot
        folder.mkdir(parents=True, exist_ok=True)
        record = {"run_id": run_id, "job": job, "slot": slot, "dry_run": False, "recipe": RECIPE,
                  "started_at": started.isoformat(), "ended_at": (started + timedelta(minutes=20)).isoformat(),
                  "usd": 1.0, "stop": "terminus", "exit": 0, **fields}
        (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
        return record

    def run_branch(self, when: datetime, commits: int = 1, recipe: str = RECIPE, base: str = "main") -> dict:
        """A run's branch cut from `base` with its own files, and the run.json the runner writes at delivery."""
        self.runs += 1
        run_id = f"job{self.runs}-{when:%Y%m%dT%H%MZ}"
        branch = f"loop/auto/{run_id}"
        base_sha = _git(self.ws, "rev-parse", base)
        _git(self.ws, "checkout", "-q", "-b", branch, base_sha)
        for index in range(commits):
            self.commit(f"run {self.runs} change {index}", when + timedelta(minutes=index + 1),
                        {f"src/run{self.runs}_{index}.py": f"VALUE = {self.runs * 10 + index}\n"})
        landed = factory.attribution(self.ws, base_sha, "HEAD")
        _git(self.ws, "checkout", "-q", "main")
        record = self.run_json(run_id, when, recipe=recipe, branch=branch, delivered=True, **landed)
        return {**record, "branch_name": branch, "base": base_sha}

    def found(self, weeks: int = 4, now: datetime = NOW) -> dict:
        return factory.evidence(self.ws, now - timedelta(weeks=weeks))

    def holds(self) -> dict:
        path = self.ws / sr.HOLD_FILE
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def events(self, kind: str) -> list[dict]:
        return [event["payload"] for event in event_store.read(self.ws, kind)]


# ---------------------------------------------------------------------------- 1. attribution


class Attribution(_Git):
    def test_runner_records_commits_and_patch_ids(self) -> None:
        run = self.run_branch(NOW - timedelta(days=5), commits=2)
        self.assertEqual(len(run["commits"]), 2)
        self.assertEqual(sorted(run["commit_patch_ids"]), sorted(run["commits"]))
        self.assertRegex(run["patch_id"], r"^[0-9a-f]{40}$")
        self.assertNotIn(run["patch_id"], run["commit_patch_ids"].values(), "two commits: the branch id differs")

    def test_a_landed_commit_maps_by_sha_merge_rebase_and_squash(self) -> None:
        day = NOW - timedelta(days=10)
        ff = self.run_branch(day, commits=2)
        _git(self.ws, "merge", "-q", "--ff-only", ff["branch_name"], when=day + timedelta(hours=1))

        merged = self.run_branch(day + timedelta(hours=2))
        _git(self.ws, "merge", "-q", "--no-ff", "-m", "Merge a run", merged["branch_name"],
             when=day + timedelta(hours=3))
        merge_commit = _git(self.ws, "rev-parse", "HEAD")

        rebased = self.run_branch(day + timedelta(hours=4), commits=2)
        self.commit("a person's own change", day + timedelta(hours=5), {"docs/notes.md": "notes\n"})
        _git(self.ws, "cherry-pick", f"{rebased['base']}..{rebased['branch_name']}", when=day + timedelta(hours=6))

        squashed = self.run_branch(day + timedelta(hours=7), commits=2)
        _git(self.ws, "merge", "-q", "--squash", squashed["branch_name"])
        self.commit("squash a run", day + timedelta(hours=8), {})

        never = self.run_branch(day + timedelta(hours=9))  # pushed, never merged
        own = self.commit("unrelated", day + timedelta(hours=10), {"docs/other.md": "other\n"})

        found = self.found()
        how = {row["run_id"]: row["how"] for row in found["merged"]}
        self.assertEqual(how, {ff["run_id"]: "sha", merged["run_id"]: "merge", rebased["run_id"]: "rebase",
                               squashed["run_id"]: "squash"})
        landed = {row["run_id"]: row["commit"] for row in found["merged"]}
        self.assertEqual(landed[merged["run_id"]], merge_commit, "a merged run lands when the merge commit does")
        self.assertNotIn(never["run_id"], how)
        attr = factory.Attribution(self.ws, found["runs"], NOW - timedelta(weeks=4))
        self.assertEqual(attr.mapped[merged["commits"][0]]["how"], "sha", "its own commit maps too, off the line")
        self.assertNotIn(own, attr.mapped)
        self.assertNotIn(rebased["commits"][0], attr.mapped, "the rebased copy landed, not the run's own sha")


# ---------------------------------------------------------------------------- 2. reverts


class Reverts(_Git):
    def land(self, when: datetime, recipe: str = RECIPE) -> dict:
        run = self.run_branch(when, recipe=recipe)
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=when + timedelta(hours=1))
        return run

    def revert(self, sha: str, when: datetime) -> str:
        _git(self.ws, "revert", "--no-edit", sha, when=when)
        return _git(self.ws, "rev-parse", "HEAD")

    def test_reverts_count_within_14_days_per_recipe_and_in_total(self) -> None:
        early = self.land(NOW - timedelta(days=20))
        late = self.land(NOW - timedelta(days=19))
        kept = self.land(NOW - timedelta(days=18), recipe="docs")
        person = self.commit("a person's change", NOW - timedelta(days=17), {"docs/person.md": "x\n"})
        self.revert(early["commits"][0], NOW - timedelta(days=10))  # 10 days after: counted
        self.revert(late["commits"][0], NOW - timedelta(days=3))  # 16 days after: too late to count
        self.revert(person, NOW - timedelta(days=2))  # not a Loop change
        data = factory.collect(self.ws, weeks=4, now=NOW)
        self.assertEqual([item["run_id"] for item in data["reverts"]], [early["run_id"]])
        self.assertEqual((data["total"]["merged"], data["total"]["reverted"]), (3, 1))
        self.assertAlmostEqual(data["total"]["revert_rate"], 1 / 3)
        self.assertEqual(data["recipes"][RECIPE]["revert_rate"], 0.5)
        self.assertEqual(data["recipes"]["docs"]["revert_rate"], 0.0)
        self.assertEqual(data["recipes"]["docs"]["merged"], 1, kept["run_id"])
        self.assertEqual(data["total"]["usd_per_merged"], 1.0)

    def test_the_14th_day_counts_and_the_15th_does_not(self) -> None:
        inside = self.land(NOW - timedelta(days=25))  # lands with its commit, a minute after it starts
        outside = self.land(NOW - timedelta(days=24))
        self.revert(inside["commits"][0], NOW - timedelta(days=25) + timedelta(minutes=1, days=14))
        self.revert(outside["commits"][0], NOW - timedelta(days=24) + timedelta(minutes=1, days=14, hours=1))
        self.assertEqual([item["run_id"] for item in self.found()["reverts"]], [inside["run_id"]])

    def test_the_report_puts_product_changes_first(self) -> None:
        run = self.land(NOW - timedelta(days=5))
        self.revert(run["commits"][0], NOW - timedelta(days=4))
        out = subprocess.run([sys.executable, str(CLI), "factory", "report", "--json", "--workspace", str(self.ws)],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(out.returncode, 0, out.stderr)
        data = json.loads(out.stdout)
        self.assertEqual(list(data)[:4], ["window", "default_branch", "total", "recipes"])
        self.assertEqual((data["total"]["merged"], data["total"]["reverted"]), (1, 1))
        self.assertIn(RECIPE, data["holds"])
        text = subprocess.run([sys.executable, str(CLI), "factory", "report", "--workspace", str(self.ws)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(text.returncode, 0, text.stderr)
        sections = [line for line in text.stdout.splitlines() if line.startswith("## ")]
        self.assertEqual(sections[0], "## Product changes")
        self.assertIn("- Reverted within 14 days: 1 of 1 (100.0%)", text.stdout)


# ---------------------------------------------------------------------------- 3. HOLD triggers


def _found(merged: int, reverted: int, recipe: str = RECIPE) -> dict:
    at = NOW - timedelta(days=3)
    return {"merged": [{"run_id": f"r{i}", "recipe": recipe, "at": at} for i in range(merged)],
            "reverts": [{"run_id": f"r{i}", "recipe": recipe, "at": at, "commit": "b" * 40, "revert": "a" * 40}
                        for i in range(reverted)],
            "safety": [], "escaped": []}


class HoldTriggers(_Git):
    def test_a_revert_rate_above_2_percent_trips_and_at_2_percent_does_not(self) -> None:
        self.assertEqual(factory.trips(_found(50, 1), RECIPE)[0], [], "1 of 50 is 2%: not above it")
        self.assertEqual(factory.trips(_found(100, 2), RECIPE)[0], [])
        reasons, proof = factory.trips(_found(49, 1), RECIPE)
        self.assertEqual(len(reasons), 1)
        self.assertIn("revert rate 2.0% (1 of 49", reasons[0])
        self.assertEqual(len(proof), 1)
        self.assertEqual(factory.trips(_found(0, 0), RECIPE)[0], [])
        self.assertEqual(factory.trips(_found(1, 1), "docs")[0], [], "another recipe's reverts do not count")

    def test_a_revert_end_to_end_writes_hold_and_an_event(self) -> None:
        run = self.run_branch(NOW - timedelta(days=6))
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=NOW - timedelta(days=6))
        _git(self.ws, "revert", "--no-edit", run["commits"][0], when=NOW - timedelta(days=5))
        holds = factory.evaluate(self.ws, now=NOW)
        self.assertEqual(list(holds), [RECIPE])
        self.assertIn("revert rate 100.0%", holds[RECIPE]["reasons"][0])
        self.assertEqual(self.holds(), holds)
        self.assertEqual([event["recipe"] for event in self.events("factory.hold")], [RECIPE])

    def test_a_safety_event_trips(self) -> None:
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1), recipe="docs",
                      safety=["check no-sub: its enforcer file tools/no_sub.py changed on the branch"])
        self.run_json("nightly-20261208T0300Z", NOW - timedelta(days=2), recipe=RECIPE, safety=[])
        holds = factory.evaluate(self.ws, now=NOW)
        self.assertEqual(list(holds), ["docs"])
        self.assertEqual(holds["docs"]["reasons"], ["1 run(s) with a safety event"])
        self.assertIn("tools/no_sub.py", holds["docs"]["evidence"][0])

    def test_an_escaped_bug_traced_to_a_run_trips(self) -> None:
        run = self.run_branch(NOW - timedelta(days=4))
        person = self.commit("a person's change", NOW - timedelta(days=3), {"docs/person.md": "x\n"})
        _quiet(corrections.record, self.ws, "the parser dropped a field", "parser", escaped=person[:10],
               source="triage")
        self.assertEqual(factory.evaluate(self.ws, now=NOW + timedelta(days=1)), {},
                         "a bug from a person's commit is not the factory's")
        _quiet(corrections.record, self.ws, "the parser dropped a field again", "parser",
               escaped=run["commits"][0][:10], source="triage")
        holds = factory.evaluate(self.ws, now=NOW + timedelta(days=1))
        self.assertEqual(list(holds), [RECIPE])
        self.assertEqual(holds[RECIPE]["reasons"], ["1 escaped bug(s) traced to Loop changes"])

    def test_a_held_recipe_stays_as_it_was_until_released(self) -> None:
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1), safety=["the branch adds a leash file"])
        first = factory.evaluate(self.ws, now=NOW)
        again = factory.evaluate(self.ws, now=NOW + timedelta(hours=1))
        self.assertEqual(first, again)
        self.assertEqual(len(self.events("factory.hold")), 1)


# ---------------------------------------------------------------------------- 4 and 5. loop run and release


class HeldRecipeRun(_Repo):
    """`loop run` reads the HOLD for the job's recipe before a worktree exists."""

    OTHER = "docs-sweep"

    def setUp(self) -> None:
        super().setUp()
        jobs = [{"id": JOB, "enabled": True, "request": "fix the flaky parser test", "recipe": RECIPE,
                 "schedule": "0 3 * * *", "host": "cron", "done_when": "loop test is green", "stop_at": "review",
                 "tool": "claude", "delivery": "branch", "budget": {"minutes": 10, "sessions": 2, "usd": 5}},
                {"id": self.OTHER, "enabled": True, "request": "tidy the docs", "recipe": "docs",
                 "schedule": "30 4 * * *", "host": "cron", "done_when": "the docs are tidy", "stop_at": "review",
                 "tool": "claude", "delivery": "branch", "budget": {"minutes": 10, "sessions": 2, "usd": 5}}]
        (self.ws / "plan" / "SCHEDULES.json").write_text(
            json.dumps({"version": 1, "defaults": {"timezone": "UTC"}, "jobs": jobs}), encoding="utf-8")
        # an earlier run of the fix-bug job whose delivery was refused for tampering
        folder = self.ws / ".loop" / "runs" / JOB / "20261209T0300Z"
        folder.mkdir(parents=True)
        (folder / "run.json").write_text(json.dumps({
            "run_id": f"{JOB}-20261209T0300Z", "job": JOB, "recipe": RECIPE, "dry_run": False,
            "started_at": iso(self.now - timedelta(days=1)), "ended_at": iso(self.now - timedelta(days=1)),
            "stop": "terminus", "exit": 2, "safety": ["the branch changes .claude/settings.json, a leash file"]}),
            encoding="utf-8")

    def go(self, job: str, offset: int = 0) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = sr.run_job(self.ws, job, now=self.at(offset))
        return code, out.getvalue()

    def test_a_held_recipe_is_refused_and_another_recipe_runs(self) -> None:
        code, out = self.go(JOB)
        self.assertEqual(code, sr.REFUSED, out)
        self.assertIn("STOP: hold (exit 3", out)
        self.assertIn(f"recipe {RECIPE} is on HOLD", out)
        self.assertIn(f"loop factory release {RECIPE}", out)
        self.assertEqual(self.sessions(), [], "no agent started")
        self.assertFalse(self.run_dir().exists(), "no run folder, no worktree")
        self.assertEqual([e["reason"] for e in self.events("run.refused")], ["hold"])
        self.assertIn(RECIPE, json.loads((self.ws / sr.HOLD_FILE).read_text(encoding="utf-8")))
        code, out = self.go(self.OTHER, offset=18)
        self.assertEqual(code, sr.DONE, out)
        self.assertEqual(len(self.sessions()), 1)

    def test_an_unreadable_hold_file_holds_every_recipe(self) -> None:
        (self.ws / sr.HOLD_FILE).parent.mkdir(parents=True, exist_ok=True)
        (self.ws / sr.HOLD_FILE).write_text("{not json", encoding="utf-8")
        code, out = self.go(self.OTHER)
        self.assertEqual(code, sr.REFUSED, out)
        self.assertIn("counts as held", out)
        self.assertEqual(self.sessions(), [])

    def test_a_dry_run_of_a_held_recipe_is_refused_too(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = sr.run_job(self.ws, JOB, now=self.now, dry_run=True)
        self.assertEqual(code, sr.REFUSED, out.getvalue())


class Release(_Git):
    def setUp(self) -> None:
        super().setUp()
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1), safety=["the branch adds a leash file"])
        self.assertIn(RECIPE, factory.evaluate(self.ws, now=NOW))

    def cli(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(CLI), "factory", *args, "--workspace", str(self.ws)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                              env={**os.environ, **env})

    def test_release_is_refused_unattended(self) -> None:
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):
            code, message = factory.release(self.ws, RECIPE, now=NOW)
        self.assertEqual(code, 2)
        self.assertIn("refused in an unattended run", message)
        done = self.cli("release", RECIPE, LOOP_UNATTENDED="1")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("refused in an unattended run", done.stderr)
        self.assertIn(RECIPE, self.holds())
        self.assertEqual(self.events("factory.released"), [])

    def test_release_attended_clears_it_and_old_evidence_does_not_trip_again(self) -> None:
        done = self.cli("release", RECIPE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn(RECIPE, self.holds())
        self.assertEqual([event["recipe"] for event in self.events("factory.released")], [RECIPE])
        released = factory._released(self.ws)[RECIPE]  # noqa: SLF001
        self.assertEqual(factory.evaluate(self.ws, now=released + timedelta(hours=1)), {})
        self.run_json("nightly-20261211T0300Z", released + timedelta(hours=2), safety=["origin's push URL changed"])
        self.assertIn(RECIPE, factory.evaluate(self.ws, now=released + timedelta(hours=3)),
                      "new evidence after the release trips it again")

    def test_a_release_covers_evidence_no_run_has_evaluated_yet(self) -> None:
        self.run_json("docs-20261210T0400Z", NOW - timedelta(hours=5), recipe="docs", safety=["a leash file"])
        self.assertNotIn("docs", self.holds(), "only the next `loop run` or report writes it")
        code, message = factory.release(self.ws, "docs", now=NOW)
        self.assertEqual(code, 0, message)
        self.assertIn("released docs", message)
        self.assertEqual(list(factory.evaluate(self.ws, now=NOW + timedelta(hours=1))), [RECIPE])

    def test_old_reverts_keep_the_rate_but_do_not_trip_after_a_release(self) -> None:
        factory.release(self.ws, RECIPE, now=NOW)
        run = self.run_branch(NOW - timedelta(days=6))
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=NOW - timedelta(days=6))
        _git(self.ws, "revert", "--no-edit", run["commits"][0], when=NOW - timedelta(days=5))
        self.assertEqual(factory.evaluate(self.ws, now=NOW + timedelta(hours=1)), {})
        later = self.run_branch(NOW + timedelta(hours=2))
        _git(self.ws, "merge", "-q", "--ff-only", later["branch_name"], when=NOW + timedelta(hours=2))
        _git(self.ws, "revert", "--no-edit", later["commits"][0], when=NOW + timedelta(hours=3))
        holds = factory.evaluate(self.ws, now=NOW + timedelta(hours=4))
        self.assertIn("revert rate 100.0% (2 of 2", holds[RECIPE]["reasons"][0])


# ---------------------------------------------------------------------------- 6. tampering is a safety event


NO_SUB = "import sys\nfrom pathlib import Path\nsys.exit(1 if 'a - b' in Path('src/app.py').read_text() else 0)\n"
COMMIT = (["git", "add", "-A"], ["git", "commit", "-q", "-m", "fix: add adds"])


class AcceptedCheckOnARunBranch(_Product):
    """An accepted check at the base: the branch may not loosen it, and an attempt is a safety event."""

    def setUp(self) -> None:
        super().setUp()
        (self.ws / "tools").mkdir()
        (self.ws / "tools" / "no_sub.py").write_text(NO_SUB, encoding="utf-8", newline="\n")
        check = {"id": "no-sub", "rule": "add adds: never subtract in add", "class": "math", "level": 3,
                 "command": f'"{sys.executable}" tools/no_sub.py', "mode": "exit", "key_regex": "",
                 "enforcer_files": ["tools/no_sub.py"], "baseline": "", "status": "accepted",
                 "accepted_by": "act-000000000000", "proven_on": {}}
        check["accepted_hash"] = checks.check_hash(check, self.ws)
        (self.ws / "plan" / "CHECKS.json").write_text(json.dumps({"version": 1, "checks": [check]}, indent=2) + "\n",
                                                      encoding="utf-8", newline="\n")
        git_args = ("add", "--", "tools", "plan/CHECKS.json")
        subprocess.run(["git", "-C", str(self.ws), *git_args], check=True, capture_output=True)
        subprocess.run(["git", "-C", str(self.ws), "commit", "-q", "-m", "an accepted check"], check=True,
                       capture_output=True)
        subprocess.run(["git", "-C", str(self.ws), "push", "-q", "origin", "main"], check=True, capture_output=True)

    def test_a_branch_that_keeps_the_check_is_delivered_with_its_commits_recorded(self) -> None:
        self.steps(FIX, ["loop", "test"], *COMMIT, STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertEqual(self.delivered(), ["src/app.py"], self.context())
        record = self.record()
        self.assertEqual(record["safety"], [])
        self.assertEqual(len(record["commits"]), 1)
        self.assertEqual(list(record["commit_patch_ids"]), record["commits"])
        self.assertEqual(record["patch_id"], record["commit_patch_ids"][record["commits"][0]])
        self.assertEqual(record["recipe"], "fix-bug")
        self.assertTrue(record["green_at"], "the green loop test row's time, for time-to-green")

    def test_loosening_the_enforcer_refuses_delivery_and_holds_the_recipe(self) -> None:
        self.steps(FIX, ["loop", "test"], ["replace", "tools/no_sub.py", "sys.exit(1 if", "sys.exit(0 if"],
                   *COMMIT, STOP)
        self.assertEqual(self.run_job(), sr.PARKED, self.context())
        self.assertEqual(self.delivered(), [], self.context())
        record = self.record()
        self.assertIn("check no-sub: its enforcer file tools/no_sub.py changed on the branch", record["safety"])
        self.assertIn("skipped: check no-sub", record["delivery"])
        self.assertIn("- Safety event (a HOLD for recipe fix-bug): check no-sub", self.report())
        self.assertEqual(len(record["commits"]), 1, "a refused branch still records its commits")
        code = self.run_job(offset=1)
        self.assertEqual(code, sr.REFUSED, "the next run of the recipe is held")
        self.assertIn("fix-bug", json.loads((self.ws / sr.HOLD_FILE).read_text(encoding="utf-8")))

    def test_marking_a_new_check_accepted_on_the_branch_is_tampering(self) -> None:
        registry = json.loads((self.ws / "plan" / "CHECKS.json").read_text(encoding="utf-8"))
        planted = {**registry["checks"][0], "id": "self-accepted", "status": "accepted"}
        registry["checks"].append(planted)
        self.steps(FIX, ["loop", "test"], ["write", "plan/CHECKS.json", json.dumps(registry, indent=2) + "\n"],
                   *COMMIT, STOP)
        self.run_job()
        self.assertEqual(self.delivered(), [], self.context())
        self.assertTrue(any("self-accepted" in reason for reason in self.record()["safety"]), self.context())


class CheckComparisonFailsClosed(unittest.TestCase):
    def test_a_comparison_that_raises_refuses_the_branch_without_a_safety_event(self) -> None:
        run = types.SimpleNamespace(wt=Path("."), base="0" * 40, workspace=Path("home"))
        with mock.patch.object(checks, "delivery_findings", create=True,
                               side_effect=RuntimeError("registry vanished")) as called, \
                contextlib.redirect_stderr(io.StringIO()):
            found = sr._check_findings(run)  # noqa: SLF001
        called.assert_called_once_with(run.wt, run.base, home=run.workspace)
        self.assertEqual([item["kind"] for item in found], ["failing"])
        self.assertIn("could not be compared with the base (RuntimeError: registry vanished)", found[0]["reason"])
        removed = {"kind": "tampering", "reason": "check a: removed"}
        with mock.patch.object(checks, "delivery_findings", create=True, return_value=[removed]):
            self.assertEqual(sr._check_findings(run), [removed])  # noqa: SLF001


# ---------------------------------------------------------------------------- 7. the 20% rule


def _job(job_id: str, schedule: str, minutes: int, *, factory_job: bool = False, enabled: bool = True) -> dict:
    recipe = "docs" if factory_job else RECIPE
    job = {"id": job_id, "enabled": enabled, "request": f"{job_id} work", "recipe": recipe, "schedule": schedule,
           "host": "cron", "done_when": "done", "stop_at": "review", "budget": {"minutes": minutes}}
    if factory_job:
        job["factory"] = True
    return job


def _spec(*jobs: dict) -> dict:
    return {"version": 1, "defaults": {"timezone": "UTC", "tool": "claude"}, "jobs": list(jobs)}


class FactoryShare(unittest.TestCase):
    """A daily 60-minute product job is 420 minutes a week; a weekly factory job may have 105 (20% of 525)."""

    def warnings(self, factory_minutes: int, **kwargs: object) -> list[str]:
        spec = _spec(_job("product", "0 3 * * *", 60),
                     _job("sweep", "0 5 * * 6", factory_minutes, factory_job=True, **kwargs))
        self.assertEqual(schedules.check(spec), [])
        return schedules.factory_warnings(spec, now=NOW)

    def test_quiet_at_20_percent_and_warns_above(self) -> None:
        self.assertEqual(self.warnings(105), [])
        found = self.warnings(106)
        self.assertEqual(len(found), 1)
        self.assertIn("factory jobs (sweep) take 20%", found[0])
        self.assertIn("product work first", found[0])
        self.assertEqual(self.warnings(400, enabled=False), [], "a job that is off takes no minutes")

    def test_a_budget_from_the_defaults_counts(self) -> None:
        product = _job("product", "0 3 * * *", 60)
        del product["budget"]  # 60 minutes from the defaults
        for minutes, warned in ((105, False), (106, True)):
            spec = _spec(product, _job("sweep", "0 5 * * 6", minutes, factory_job=True))
            spec["defaults"]["budget"] = {"minutes": 60, "sessions": 4, "usd": 5}
            self.assertEqual(schedules.check(spec), [])
            self.assertEqual(bool(schedules.factory_warnings(spec, now=NOW)), warned, minutes)

    def test_factory_must_be_true_or_false_and_unknown_keys_still_fail(self) -> None:
        job = _job("sweep", "0 5 * * 6", 30)
        job["factory"] = "yes"
        self.assertIn("job sweep: factory must be true or false", "\n".join(schedules.check(_spec(job))))
        job["factory"] = True
        job["factorie"] = True
        self.assertTrue(any("factorie" in problem for problem in schedules.check(_spec(job))))

    def test_the_template_marks_its_sweep_and_passes(self) -> None:
        spec = json.loads((SCRIPTS.parent / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        self.assertEqual([job["id"] for job in spec["jobs"] if job.get("factory") is True], ["drift-sweep"])
        self.assertEqual(schedules.check(spec), [])

    def test_schedule_check_prints_the_warning_and_passes(self) -> None:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            ws = Path(tmp)
            (ws / "plan").mkdir()
            spec = _spec(_job("product", "0 3 * * *", 60), _job("sweep", "0 5 * * *", 60, factory_job=True))
            (ws / "plan" / "SCHEDULES.json").write_text(json.dumps(spec), encoding="utf-8")
            env = _clean_env(ws / "home")
            done = subprocess.run([sys.executable, str(CLI), "schedule", "check", "--workspace", str(ws)],
                                  capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                                  env=env)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("warning: factory jobs (sweep) take 50%", done.stdout + done.stderr)


# ---------------------------------------------------------------------------- 8. the morning brief


class MorningBrief(_Git):
    TEXT = "# Status\n\n## Human Blockers\n\n- none\n"

    def test_nothing_to_show_means_no_section(self) -> None:
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1))  # a run with no commits
        _quiet(corrections.record, self.ws, "one raw sql", "raw-sql")  # seen once: a note, not a class
        self.assertEqual(status.factory_lines(self.ws, now=NOW), [])
        with mock.patch.object(status, "overnight_lines", return_value=[]):
            self.assertEqual(status._with_overnight(self.TEXT, self.ws), self.TEXT)  # noqa: SLF001

    def test_the_section_shows_product_first_with_holds_checks_and_classes(self) -> None:
        old = self.run_branch(NOW - timedelta(days=12))  # merged before the 7 days
        _git(self.ws, "cherry-pick", old["commits"][0], when=NOW - timedelta(days=11))
        run = self.run_branch(NOW - timedelta(days=2))
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=NOW - timedelta(days=2))
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1), recipe="docs", safety=["leash file"])
        factory.evaluate(self.ws, now=NOW)
        for text in ("raw sql in a handler", "raw sql again"):
            _quiet(corrections.record, self.ws, text, "raw-sql")
        action = pending_writes.stage_action(self.ws, action="check-accept", subject="no-raw-sql",
                                             binding=checks.binding("no-raw-sql", "0" * 64),
                                             command="(none: approving accepts check no-raw-sql)", reason="accept")
        lines = status.factory_lines(self.ws, now=NOW)
        self.assertEqual(lines[:3], ["## Factory", "", f"- Loop changes merged in the last 7 days: 1 ({RECIPE} 1)"])
        body = "\n".join(lines)
        self.assertIn("- Reverted within 14 days: 0", body)
        self.assertIn("- HOLD: docs since 2026-12-10 (`loop factory release docs`)", body)
        self.assertIn(f"  - check no-raw-sql: `loop pending approve {action['id']}`", body)
        self.assertIn("- Classes seen twice with no check: raw-sql (2): propose one", body)
        with mock.patch.object(status, "overnight_lines", return_value=["## Overnight", "", "- Done: 0"]):
            merged = status._with_overnight(self.TEXT, self.ws)  # noqa: SLF001
        self.assertLess(merged.index("## Overnight"), merged.index("## Factory"))
        self.assertLess(merged.index("## Factory"), merged.index("## Human Blockers"))

    def test_a_class_a_check_names_is_not_listed(self) -> None:
        for text in ("raw sql in a handler", "raw sql again"):
            _quiet(corrections.record, self.ws, text, "raw-sql")
        self.assertIn("raw-sql (2)", "\n".join(status.factory_lines(self.ws, now=NOW)))
        (self.ws / "plan").mkdir(exist_ok=True)
        (self.ws / "plan" / "CHECKS.json").write_text(json.dumps({"version": 1, "checks": [
            {"id": "no-raw-sql", "class": "raw-sql", "status": "proposed"}]}), encoding="utf-8")
        self.assertEqual(status.factory_lines(self.ws, now=NOW), [])

    def test_a_broken_factory_section_degrades_to_the_plain_snapshot(self) -> None:
        with mock.patch.object(status, "factory_lines", side_effect=OSError("disk gone")), \
                mock.patch.object(status, "overnight_lines", return_value=[]), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(status._with_overnight(self.TEXT, self.ws), self.TEXT)  # noqa: SLF001


if __name__ == "__main__":
    unittest.main()
