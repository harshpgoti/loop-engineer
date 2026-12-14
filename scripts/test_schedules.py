"""The schedule spec fails closed, staggers jobs, and renders host setups without installing any.

`plan/SCHEDULES.json` is the leash on every unattended run, so each rule that refuses a spec
has its own test: a rule nobody pins is a rule a later edit loosens without noticing.
"""

from __future__ import annotations

import copy
import io
import json
import os
import plistlib
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router  # noqa: E402
import schedules as sch  # noqa: E402

CHAINS = chain_router.load()
NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)  # a Thursday
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE", "LOOP_AUTOMATION")


def _has_zone(name: str) -> bool:
    try:
        sch.zone(name)
    except sch.ScheduleError:
        return False
    return True


ZONES = _has_zone("America/New_York") and _has_zone("Asia/Kolkata")


def _job(**over: object) -> dict:
    job = {"id": "nightly-tests", "enabled": True, "request": "run the full test suite and chase any regression",
           "recipe": "fix-bug", "schedule": "0 3 * * *", "host": "github-actions",
           "done_when": "loop test is green for the current source", "stop_at": "review",
           "budget": {"minutes": 90, "usd": 8}, "delivery": "branch", "inputs": {}}
    job.update(over)
    return job


def _spec(*jobs: dict, **top: object) -> dict:
    spec = {"version": 1,
            "defaults": {"timezone": "UTC", "tool": "claude", "budget": {"minutes": 60, "sessions": 4, "usd": 5},
                         "delivery": "branch", "notify": "none", "breaker": {"max_failed_in_a_row": 3}},
            "jobs": list(jobs) if jobs else [_job()]}
    spec.update(top)
    return spec


def _template() -> dict:
    return json.loads(sch.TEMPLATE.read_text(encoding="utf-8"))


def _tree(root: Path) -> dict[str, tuple[int, int]]:
    if not root.exists():
        return {}
    return {p.relative_to(root).as_posix(): (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}


class FailClosed(unittest.TestCase):
    """One test per rule in `check`: a spec that breaks it is refused, with a reason that names it."""

    def rejects(self, spec: dict, needle: str) -> list[str]:
        problems = sch.check(spec, CHAINS, now=NOW)
        self.assertTrue(any(needle in problem for problem in problems), f"no {needle!r} in {problems}")
        return problems

    def test_valid_spec_passes(self) -> None:
        self.assertEqual(sch.check(_spec(), CHAINS, now=NOW), [])

    def test_unknown_top_level_key(self) -> None:
        self.rejects(_spec(owner="me"), "spec: unknown key 'owner'")

    def test_unknown_defaults_key(self) -> None:
        spec = _spec()
        spec["defaults"]["quiet_hours"] = "23:00-07:00"
        self.rejects(spec, "defaults: unknown key 'quiet_hours'")

    def test_unknown_job_key(self) -> None:
        self.rejects(_spec(_job(may=["deploy"])), "job nightly-tests: unknown key 'may'")

    def test_unknown_budget_and_breaker_keys(self) -> None:
        self.rejects(_spec(_job(budget={"minutes": 30, "turns": 9})), "budget: unknown key 'turns'")
        self.rejects(_spec(_job(breaker={"max_failed_in_a_row": 3, "cooldown": 1})), "breaker: unknown key 'cooldown'")

    def test_version_must_be_one(self) -> None:
        for version in (0, 2, "1", True, None):
            with self.subTest(version=version):
                self.rejects(_spec(version=version), "version must be 1")

    def test_job_id_format(self) -> None:
        for job_id in ("Nightly", "1nightly", "n", "a" * 41, "nightly_tests", "../x", 7):
            with self.subTest(job_id=job_id):
                self.rejects(_spec(_job(id=job_id)), "id must match")

    def test_job_id_duplicated(self) -> None:
        self.rejects(_spec(_job(), _job(schedule="0 4 * * *")), "id nightly-tests is used by two jobs")

    def test_job_id_reserved(self) -> None:
        for job_id in ("stop", "status", "list"):
            with self.subTest(job_id=job_id):
                self.rejects(_spec(_job(id=job_id)), "is reserved")

    def test_enabled_must_be_a_bool_and_present(self) -> None:
        for value in ("yes", 1, None):
            with self.subTest(value=value):
                self.rejects(_spec(_job(enabled=value)), "enabled must be true or false")
        job = _job()
        del job["enabled"]
        self.rejects(_spec(job), "enabled is required")

    def test_request_must_not_be_empty(self) -> None:
        for request in ("", "   ", None):
            with self.subTest(request=request):
                self.rejects(_spec(_job(request=request)), "request must be a non-empty sentence")

    def test_done_when_must_not_be_empty(self) -> None:
        self.rejects(_spec(_job(done_when="")), "done_when must be a non-empty sentence")

    def test_done_when_is_not_a_duration(self) -> None:
        for text in ("90 minutes", "after 2h", "for 1 hour."):
            with self.subTest(text=text):
                self.rejects(_spec(_job(done_when=text)), "a duration is not a finish condition")

    def test_recipe_must_be_a_chains_recipe(self) -> None:
        self.rejects(_spec(_job(recipe="nightly-magic")), "recipe 'nightly-magic' is not a recipe")
        self.rejects(_spec(_job(recipe="run-tests")), "is not a recipe")  # a direct entry, not a recipe

    def test_schedule_must_be_a_five_field_cron(self) -> None:
        for expr in ("0 3 * *", "0 3 * * * *", "60 3 * * *", "0 24 * * *", "0 3 0 * *", "0 3 * 13 *",
                     "0 3 * * 8", "*/0 * * * *", "5/10 * * * *", "0 3 * * fri-mon", "0 3 * mon *",
                     "@daily", "0 3 L * *", 300):
            with self.subTest(expr=expr):
                self.rejects(_spec(_job(schedule=expr)), "schedule is not a valid 5-field cron")

    def test_schedule_that_never_fires(self) -> None:
        self.rejects(_spec(_job(schedule="0 3 31 2 *")), "never fires")

    def test_host_must_be_known(self) -> None:
        for host in ("os", "jenkins", ""):
            with self.subTest(host=host):
                self.rejects(_spec(_job(host=host)), "host")

    def test_tool_must_be_known(self) -> None:
        self.rejects(_spec(_job(tool="gemini")), "tool 'gemini' is not one of claude, codex, cursor")

    def test_delivery_merge_has_its_own_message(self) -> None:
        self.rejects(_spec(_job(delivery="merge")), "delivery merge is never allowed")

    def test_delivery_must_be_none_branch_or_draft_pr(self) -> None:
        for delivery in ("push", "pr", "", None):
            with self.subTest(delivery=delivery):
                self.rejects(_spec(_job(delivery=delivery)), "is not one of none, branch, draft-pr")

    def test_notify_must_be_none(self) -> None:
        self.rejects(_spec(_job(notify="issue-comment")), "notify must be none")

    def test_stop_at_must_be_a_stage_of_the_recipe(self) -> None:
        self.rejects(_spec(_job(stop_at="implement")), "stop_at 'implement' is not a stage of recipe fix-bug")

    def test_stop_at_deploy_is_never_legal(self) -> None:
        self.rejects(_spec(_job(stop_at="deploy")), "a scheduled run never deploys")
        self.rejects(_spec(_job(recipe="deploy", stop_at="deploy")), "a scheduled run never deploys")

    def test_stop_at_a_stage_that_always_asks_is_refused(self) -> None:
        chains = copy.deepcopy(CHAINS)
        chains["stages"]["review"]["approval"] = True
        problems = sch.check(_spec(), chains, now=NOW)
        self.assertTrue(any("always asks a person's approval" in p for p in problems), problems)

    def test_stop_at_a_deploy_like_stage_is_refused_whatever_its_approval_says(self) -> None:
        chains = copy.deepcopy(CHAINS)
        chains["stages"]["deploy"]["approval"] = False
        problems = sch.check(_spec(_job(stop_at="deploy")), chains, now=NOW)
        self.assertTrue(any("never deploys" in p for p in problems), problems)

    def test_stop_at_may_be_a_consent_stage_the_run_parks(self) -> None:
        """review and security are approval 'consent': unattended, the stage still runs and only
        its consent skills (spend, paid models) are left out, since nobody is there to consent - so
        it may be the last stage. Approval true is different: it always asks, and is parked."""
        self.assertEqual(sch.check(_spec(_job(stop_at="review")), CHAINS, now=NOW), [])
        self.assertEqual(sch.check(_spec(_job(recipe="security-review", stop_at="security")), CHAINS, now=NOW), [])

    def test_budget_ranges(self) -> None:
        bad = [{"minutes": 0}, {"minutes": 721}, {"minutes": "60"}, {"minutes": True}, {"minutes": 1.5},
               {"sessions": 0}, {"sessions": 21}, {"usd": -1}, {"usd": 101}, {"usd": True}]
        for budget in bad:
            with self.subTest(budget=budget):
                self.rejects(_spec(_job(budget=budget)), f"budget {next(iter(budget))} must be a number")
        self.assertEqual(sch.check(_spec(_job(budget={"minutes": 720, "sessions": 20, "usd": 0.5})), CHAINS, now=NOW), [])

    def test_budget_and_breaker_must_be_objects(self) -> None:
        self.rejects(_spec(_job(budget=60)), "budget must be an object")
        self.rejects(_spec(_job(breaker={"max_failed_in_a_row": 0})), "max_failed_in_a_row must be a whole number")

    def test_inputs_values(self) -> None:
        for value in (1.5, {"a": 1}, [1], ["a", None], None):
            with self.subTest(value=value):
                self.rejects(_spec(_job(inputs={"x": value})), "inputs x must be")
        self.rejects(_spec(_job(inputs=["loop-auto"])), "inputs must be an object")
        fine = {"labels": ["loop-auto"], "max_items": 5, "dry": True, "note": "text"}
        self.assertEqual(sch.check(_spec(_job(inputs=fine)), CHAINS, now=NOW), [])

    def test_timezone_must_load(self) -> None:
        for name in ("Mars/Olympus_Mons", "", 5, "../../etc/passwd"):
            with self.subTest(name=name):
                self.rejects(_spec(_job(timezone=name)), "timezone")

    def test_two_enabled_jobs_in_one_slot_collide(self) -> None:
        """The contract's own example: 03:00 daily and 03:00 Sunday share a slot on Sundays."""
        spec = _spec(_job(), _job(id="security-sweep", recipe="security-review", stop_at="security",
                                  schedule="0 3 * * 0", delivery="none"))
        self.rejects(spec, "jobs nightly-tests and security-sweep both fire in the 5-minute slot Sun 03:00 UTC")

    def test_stagger_is_by_five_minute_slot(self) -> None:
        self.rejects(_spec(_job(), _job(id="other", schedule="4 3 * * *")), "both fire in the 5-minute slot")
        self.assertEqual(sch.check(_spec(_job(), _job(id="other", schedule="5 3 * * *")), CHAINS, now=NOW), [])

    def test_stagger_ignores_disabled_jobs(self) -> None:
        self.assertEqual(sch.check(_spec(_job(), _job(id="other", enabled=False)), CHAINS, now=NOW), [])

    @unittest.skipUnless(ZONES, "no tz database for zoneinfo on this machine")
    def test_stagger_compares_fire_times_in_utc(self) -> None:
        spec = _spec(_job(), _job(id="berlin", schedule="0 4 * * *", timezone="Europe/Berlin"))
        self.rejects(spec, "both fire in the 5-minute slot")  # 04:00 Berlin is 03:00 UTC in winter

    def test_spec_shapes(self) -> None:
        self.assertEqual(sch.check([], CHAINS, now=NOW), ["the spec must be a JSON object"])
        self.rejects(_spec(jobs={}), "jobs must be a list")
        self.rejects(_spec(jobs=["nightly"]), "job #1: must be an object")
        self.rejects(_spec(defaults=[]), "defaults must be an object")

    def test_a_job_without_a_schedule_or_host_is_refused(self) -> None:
        for key in ("schedule", "host", "recipe", "stop_at", "done_when", "request", "id"):
            job = _job()
            del job[key]
            with self.subTest(key=key):
                self.rejects(_spec(job), f"{key} is required")


class Template(unittest.TestCase):
    def test_template_passes_check(self) -> None:
        self.assertEqual(sch.check(_template(), CHAINS, now=NOW), [])

    def test_template_passes_with_every_job_enabled(self) -> None:
        """Staggered, so turning any set of them on never trips the slot rule (explore-staging once a person names
        its inputs.url: Explore pins that it fails without one)."""
        spec = _template()
        for job in spec["jobs"]:
            job["enabled"] = True
            if job["id"] == "explore-staging":
                job["inputs"]["url"] = "https://staging.example.test"
        self.assertEqual(sch.check(spec, CHAINS, now=NOW), [])

    def test_template_ships_the_ten_jobs_all_off(self) -> None:
        jobs = {job["id"]: job for job in _template()["jobs"]}
        self.assertEqual(set(jobs), {"morning-brief", "nightly-tests", "nightly-triage", "weekly-deps", "keep-pr-green",
                                     "next-tasks", "drift-sweep", "until-target", "security-sweep", "explore-staging"})
        self.assertTrue(all(job["enabled"] is False for job in jobs.values()))
        self.assertEqual((jobs["morning-brief"]["schedule"], jobs["morning-brief"]["recipe"],
                          jobs["morning-brief"]["stop_at"], jobs["morning-brief"]["delivery"]),
                         ("30 7 * * 1-5", "workspace-admin", "admin", "none"))
        self.assertEqual(jobs["security-sweep"]["delivery"], "none")
        self.assertEqual(jobs["next-tasks"]["stop_at"], "review")
        self.assertIn("--once", jobs["until-target"]["inputs"]["one_shot"])


class Times(unittest.TestCase):
    def fire(self, schedule: str, after: datetime, tz: str = "UTC") -> datetime:
        return sch.next_fire({"schedule": schedule, "timezone": tz}, after)

    def test_next_fire_daily(self) -> None:
        self.assertEqual(self.fire("0 3 * * *", NOW), datetime(2026, 12, 11, 3, 0, tzinfo=timezone.utc))

    def test_next_fire_is_strictly_after(self) -> None:
        at = datetime(2026, 12, 11, 3, 0, tzinfo=timezone.utc)
        self.assertEqual(self.fire("0 3 * * *", at), datetime(2026, 12, 12, 3, 0, tzinfo=timezone.utc))

    def test_next_fire_weekday_range_and_names(self) -> None:
        friday_evening = datetime(2026, 12, 11, 20, 0, tzinfo=timezone.utc)
        monday = datetime(2026, 12, 14, 7, 30, tzinfo=timezone.utc)
        self.assertEqual(self.fire("30 7 * * 1-5", friday_evening), monday)
        self.assertEqual(self.fire("30 7 * * mon-fri", friday_evening), monday)
        self.assertEqual(self.fire("0 9 * jan mon", NOW), datetime(2027, 1, 4, 9, 0, tzinfo=timezone.utc))

    def test_next_fire_steps(self) -> None:
        self.assertEqual(self.fire("*/30 9-18 * * 1-5", NOW), datetime(2026, 12, 10, 12, 30, tzinfo=timezone.utc))
        late = datetime(2026, 12, 10, 18, 31, tzinfo=timezone.utc)
        self.assertEqual(self.fire("*/30 9-18 * * 1-5", late), datetime(2026, 12, 11, 9, 0, tzinfo=timezone.utc))

    def test_day_of_month_or_day_of_week(self) -> None:
        """Two restricted day fields fire when either matches, as cron does."""
        self.assertEqual(self.fire("0 0 13 * 5", NOW), datetime(2026, 12, 11, 0, 0, tzinfo=timezone.utc))
        self.assertEqual(self.fire("0 0 13 * *", NOW), datetime(2026, 12, 13, 0, 0, tzinfo=timezone.utc))

    def test_sunday_is_zero_or_seven(self) -> None:
        self.assertEqual(self.fire("0 3 * * 7", NOW), self.fire("0 3 * * 0", NOW))

    def test_naive_after_is_utc(self) -> None:
        self.assertEqual(self.fire("0 3 * * *", datetime(2026, 12, 10, 12, 0)), self.fire("0 3 * * *", NOW))

    def test_leap_day_fires_years_ahead(self) -> None:
        self.assertEqual(self.fire("0 0 29 2 *", NOW), datetime(2028, 2, 29, 0, 0, tzinfo=timezone.utc))

    @unittest.skipUnless(ZONES, "no tz database for zoneinfo on this machine")
    def test_next_fire_reads_the_cron_in_its_timezone(self) -> None:
        self.assertEqual(self.fire("30 2 * * *", NOW, "America/New_York"),
                         datetime(2026, 12, 11, 7, 30, tzinfo=timezone.utc))
        july = datetime(2026, 7, 1, 12, 0, tzinfo=timezone.utc)
        self.assertEqual(self.fire("30 2 * * *", july, "America/New_York"),
                         datetime(2026, 7, 2, 6, 30, tzinfo=timezone.utc))

    def test_slot_of_floors_to_five_minutes_in_utc(self) -> None:
        self.assertEqual(sch.slot_of(datetime(2026, 1, 2, 3, 4, 59, tzinfo=timezone.utc)), "20260102T0300Z")
        self.assertEqual(sch.slot_of(datetime(2026, 1, 2, 3, 5, tzinfo=timezone.utc)), "20260102T0305Z")
        self.assertEqual(sch.slot_of(datetime(2026, 1, 2, 3, 59)), "20260102T0355Z")
        from datetime import timedelta

        plus_two = timezone(timedelta(hours=2))
        self.assertEqual(sch.slot_of(datetime(2026, 1, 2, 1, 7, tzinfo=plus_two)), "20260101T2305Z")


class Render(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-sched-render-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)

    def render(self, host: str, **over: object) -> str:
        job = sch.merge_job(_spec()["defaults"], _job(**over))
        return sch.render(job, host, self.ws, now=NOW)

    def test_render_never_writes_a_file(self) -> None:
        """Printing is the whole job: installing a schedule is a person's call."""
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "SCHEDULES.json").write_text(json.dumps(_spec()), encoding="utf-8")
        watched = [self.ws, sch.ROOT / ".github", sch.ROOT / "plan", sch.ROOT / "templates"]
        before = [_tree(path) for path in watched]
        out = io.StringIO()
        with mock.patch.dict(os.environ, {}, clear=False):
            for key in RUN_ENV:
                os.environ.pop(key, None)
            for host in sch.HOSTS:
                with self.subTest(host=host), redirect_stdout(out), redirect_stderr(io.StringIO()):
                    code = sch.main(["--workspace", str(self.ws), "render", "--host", host, "nightly-tests"])
                    self.assertEqual(code, 0)
        self.assertEqual([_tree(path) for path in watched], before)
        self.assertIn("-Argument 'run nightly-tests --host windows'", out.getvalue())

    def test_github_actions_workflow(self) -> None:
        text = self.render("github-actions")
        for line in ('    - cron: "0 3 * * *"', "  workflow_dispatch: {}", "  group: loop-nightly-tests",
                     "  cancel-in-progress: false", "  contents: write", "    timeout-minutes: 100",
                     "      # install the pinned loop runtime (see docs/DISTRIBUTION.md)",
                     "        run: loop run nightly-tests --host github-actions", "        if: always()",
                     "          path: .loop/runs/", "          ANTHROPIC_API_KEY: ${{ secrets.ANTHROPIC_API_KEY }}"):
            self.assertIn(line + "\n", text)

    def test_github_branch_delivery_has_no_environment_and_no_pull_request_write(self) -> None:
        text = self.render("github-actions", delivery="branch")
        self.assertNotIn("environment:", text)
        self.assertNotIn("pull-requests: write", text)
        self.assertNotIn("GH_TOKEN", text)

    def test_github_draft_pr_may_write_pull_requests_only(self) -> None:
        text = self.render("github-actions", delivery="draft-pr")
        self.assertIn("  pull-requests: write\n", text)
        self.assertIn("GH_TOKEN: ${{ github.token }}", text)
        self.assertNotIn("environment:", text)

    def test_github_no_delivery_reads_contents_only(self) -> None:
        text = self.render("github-actions", delivery="none")
        self.assertIn("  contents: read\n", text)
        self.assertNotIn("write", text.split("jobs:")[0])

    def test_github_uses_the_tools_secret(self) -> None:
        self.assertIn("OPENAI_API_KEY: ${{ secrets.OPENAI_API_KEY }}", self.render("github-actions", tool="codex"))

    def test_cron_line(self) -> None:
        lines = [line for line in self.render("cron").splitlines() if not line.startswith("#")]
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("0 3 * * * cd "), lines[0])
        self.assertIn(" run nightly-tests --host cron >> .loop/runs/nightly-tests/cron.log 2>&1", lines[0])

    def test_systemd_units(self) -> None:
        text = self.render("systemd")
        for line in ("[Timer]", "OnCalendar=*-*-* 03:00:00 UTC", "Persistent=true", "Type=oneshot",
                     "TimeoutStartSec=100min", "WantedBy=timers.target"):
            self.assertIn(line + "\n", text)
        self.assertIn(" run nightly-tests --host systemd\n", text)

    def test_systemd_keeps_either_day_field(self) -> None:
        text = self.render("systemd", schedule="0 0 13 * 5")
        self.assertIn("OnCalendar=*-*-13 00:00:00 UTC\n", text)
        self.assertIn("OnCalendar=Fri *-*-* 00:00:00 UTC\n", text)

    def test_launchd_plist(self) -> None:
        plist = plistlib.loads(self.render("launchd").encode("utf-8"))
        self.assertEqual(plist["Label"], "loop.nightly-tests")
        self.assertEqual(plist["StartCalendarInterval"], [{"Minute": 0, "Hour": 3}])
        self.assertEqual(plist["ProgramArguments"][1:], ["run", "nightly-tests", "--host", "launchd"])
        weekdays = plistlib.loads(self.render("launchd", schedule="30 7 * * 1-5").encode("utf-8"))
        self.assertEqual([entry["Weekday"] for entry in weekdays["StartCalendarInterval"]], [1, 2, 3, 4, 5])

    def test_windows_task(self) -> None:
        text = self.render("windows")
        for needle in ("Register-ScheduledTask", "-StartWhenAvailable", "-MultipleInstances IgnoreNew",
                       "-ExecutionTimeLimit (New-TimeSpan -Minutes 100)", "(New-ScheduledTaskTrigger -Daily -At '03:00')",
                       "'run nightly-tests --host windows'"):
            self.assertIn(needle, text)
        weekly = self.render("windows", schedule="30 7 * * 1-5")
        self.assertIn("-Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At '07:30'", weekly)

    def test_windows_refuses_what_it_cannot_express(self) -> None:
        with self.assertRaises(sch.ScheduleError):
            self.render("windows", schedule="0 3 1 * *")
        with self.assertRaises(sch.ScheduleError):
            self.render("windows", schedule="*/5 * * * *")  # 288 triggers

    def test_claude_loop_text(self) -> None:
        self.assertIn("/loop 24h Run `loop run nightly-tests --host claude-loop`", self.render("claude-loop"))
        self.assertIn("/loop 30m ", self.render("claude-loop", schedule="*/30 9-18 * * 1-5"))

    def test_cloud_and_codex_are_marked_unverified(self) -> None:
        for host in ("claude-cloud", "codex"):
            with self.subTest(host=host):
                text = self.render(host)
                self.assertIn("manual setup, unverified", text)
                self.assertIn(f"loop run nightly-tests --host {host}", text)
                self.assertIn("0 3 * * *", text)

    def test_unknown_host_is_refused(self) -> None:
        with self.assertRaises(sch.ScheduleError):
            self.render("jenkins")

    def test_a_disabled_job_says_so(self) -> None:
        self.assertIn("nightly-tests is disabled", self.render("github-actions", enabled=False))
        plistlib.loads(self.render("launchd", enabled=False).encode("utf-8"))  # the note stays inside a comment

    @unittest.skipUnless(ZONES, "no tz database for zoneinfo on this machine")
    def test_cron_is_converted_to_utc_with_a_daylight_saving_warning(self) -> None:
        text = self.render("github-actions", schedule="30 2 * * *", timezone="America/New_York")
        self.assertIn('    - cron: "30 7 * * *"\n', text)
        self.assertIn("converted from America/New_York at UTC-05:00", text)
        self.assertIn("observes daylight saving", text)
        cron = self.render("cron", schedule="0 1 * * 1", timezone="Asia/Kolkata")
        self.assertIn("\n30 19 * * 0 cd ", cron)  # Monday 01:00 in India is Sunday 19:30 UTC
        self.assertIn("no daylight saving", cron)

    @unittest.skipUnless(ZONES, "no tz database for zoneinfo on this machine")
    def test_inexact_conversion_is_refused(self) -> None:
        with self.assertRaises(sch.ScheduleError):
            self.render("cron", schedule="0 1 1 * *", timezone="Asia/Kolkata")


class Cli(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-sched-cli-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for key in RUN_ENV:
            os.environ.pop(key, None)

    def run_cli(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = sch.main(["--workspace", str(self.ws), *argv])
        return code, out.getvalue(), err.getvalue()

    def write_spec(self, spec: dict) -> None:
        path = self.ws / "plan" / "SCHEDULES.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(spec, indent=2), encoding="utf-8")

    def spec_on_disk(self) -> dict:
        return json.loads((self.ws / "plan" / "SCHEDULES.json").read_text(encoding="utf-8"))

    def report(self, job: str, first_line: str, slot: str = "20261210T0300Z") -> None:
        path = self.ws / ".loop" / "runs" / job / slot / "REPORT.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{first_line}\n\nrequest: x\n", encoding="utf-8")

    def test_check_exit_codes(self) -> None:
        code, _, _ = self.run_cli("check")
        self.assertEqual(code, 2, "no spec is a refusal, not a pass")
        self.write_spec(_spec())
        self.assertEqual(self.run_cli("check")[0], 0)
        self.write_spec(_spec(_job(delivery="merge")))
        code, out, _ = self.run_cli("check")
        self.assertEqual(code, 2)
        self.assertIn("delivery merge is never allowed", out)

    def test_check_json(self) -> None:
        self.write_spec(_spec(_job(stop_at="deploy")))
        code, out, _ = self.run_cli("check", "--json")
        data = json.loads(out)
        self.assertEqual((code, data["ok"], data["spec"]), (2, False, "plan/SCHEDULES.json"))
        self.assertTrue(any("never deploys" in p for p in data["problems"]))

    def test_workspace_option_after_the_subcommand(self) -> None:
        self.write_spec(_spec())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(sch.main(["check", "--workspace", str(self.ws)]), 0)

    def test_load_merges_defaults_into_each_job(self) -> None:
        job = _job(budget={"minutes": 90})
        del job["delivery"]
        self.write_spec({"version": 1, "defaults": {"budget": {"minutes": 60, "sessions": 4, "usd": 5}}, "jobs": [job]})
        job = sch.load(self.ws)["jobs"][0]
        self.assertEqual(job["budget"], {"minutes": 90, "sessions": 4, "usd": 5})
        self.assertEqual((job["delivery"], job["tool"], job["timezone"]), ("none", "claude", "UTC"))
        self.assertEqual(sch.check(sch.load(self.ws), CHAINS, now=NOW), [], "check takes the loaded spec too")

    def test_load_raises_on_a_missing_or_broken_spec(self) -> None:
        with self.assertRaises(sch.ScheduleError):
            sch.load(self.ws)
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "SCHEDULES.json").write_text("{not json", encoding="utf-8")
        with self.assertRaises(sch.ScheduleError):
            sch.load(self.ws)

    def test_init_writes_every_job_off_and_never_overwrites(self) -> None:
        code, out, _ = self.run_cli("init")
        self.assertEqual(code, 0, out)
        spec = self.spec_on_disk()
        self.assertEqual(len(spec["jobs"]), 10)
        self.assertTrue(all(job["enabled"] is False for job in spec["jobs"]))
        self.assertEqual(self.run_cli("check")[0], 0)
        self.write_spec(_spec())
        self.assertEqual(self.run_cli("init")[0], 2)
        self.assertEqual(self.spec_on_disk(), _spec())

    def test_list_shows_jobs_next_fire_and_breaker(self) -> None:
        self.write_spec(_spec(_job(), _job(id="weekly", schedule="0 4 * * 1", enabled=False)))
        state = self.ws / ".loop" / "runs" / "nightly-tests" / "state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"failed_in_a_row": 3, "last": {"exit": 1}}), encoding="utf-8")
        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("next fire (UTC)", out)
        nightly = next(line for line in out.splitlines() if line.startswith("nightly-tests"))
        self.assertIn("tripped 3/3", nightly)
        self.assertRegex(nightly, r"\d{4}-\d{2}-\d{2} 03:00Z")
        weekly = next(line for line in out.splitlines() if line.startswith("weekly"))
        self.assertIn("off", weekly)
        self.assertIn("ok 0/3", weekly)
        rows = json.loads(self.run_cli("list", "--json")[1])["jobs"]
        self.assertEqual([row["id"] for row in rows], ["nightly-tests", "weekly"])

    def test_on_job_is_refused_without_a_dry_run_report(self) -> None:
        self.write_spec(_spec(_job(enabled=False)))
        code, _, err = self.run_cli("on", "nightly-tests")
        self.assertEqual(code, 2)
        self.assertIn("loop run nightly-tests --dry-run", err)
        self.assertFalse(self.spec_on_disk()["jobs"][0]["enabled"])
        self.report("nightly-tests", "STOP: terminus")  # a real run is not a dry run
        self.assertEqual(self.run_cli("on", "nightly-tests")[0], 2)
        self.assertFalse(self.spec_on_disk()["jobs"][0]["enabled"])

    def test_on_job_after_a_dry_run_enables_it_and_points_at_render(self) -> None:
        self.write_spec(_spec(_job(enabled=False)))
        self.report("nightly-tests", "STOP: dry-run")
        code, out, err = self.run_cli("on", "nightly-tests")
        self.assertEqual(code, 0, err)
        self.assertTrue(self.spec_on_disk()["jobs"][0]["enabled"])
        self.assertIn("loop schedule render --host github-actions nightly-tests", out)

    def test_on_job_is_refused_when_the_spec_would_fail_check(self) -> None:
        self.write_spec(_spec(_job(), _job(id="sunday", recipe="security-review", stop_at="security",
                                           schedule="0 3 * * 0", enabled=False)))
        self.report("sunday", "STOP: dry-run")
        code, _, err = self.run_cli("on", "sunday")
        self.assertEqual(code, 2)
        self.assertIn("5-minute slot", err)
        self.assertFalse(self.spec_on_disk()["jobs"][1]["enabled"])

    def test_on_job_is_refused_unattended_even_after_a_dry_run(self) -> None:
        self.write_spec(_spec(_job(enabled=False)))
        self.report("nightly-tests", "STOP: dry-run")
        os.environ["LOOP_UNATTENDED"] = "1"
        code, _, err = self.run_cli("on", "nightly-tests")
        self.assertEqual(code, 2)
        self.assertIn("unattended", err)
        self.assertFalse(self.spec_on_disk()["jobs"][0]["enabled"])

    def test_session_json_alone_marks_the_workspace_unattended(self) -> None:
        self.write_spec(_spec())
        (self.ws / ".loop").mkdir()
        (self.ws / ".loop" / "session.json").write_text(json.dumps({"mode": "unattended"}), encoding="utf-8")
        self.assertEqual(self.run_cli("off", "nightly-tests")[0], 2)
        self.assertTrue(self.spec_on_disk()["jobs"][0]["enabled"])

    def test_off_job_disables_it(self) -> None:
        self.write_spec(_spec())
        self.assertEqual(self.run_cli("off", "nightly-tests")[0], 0)
        self.assertFalse(self.spec_on_disk()["jobs"][0]["enabled"])
        self.assertEqual(self.run_cli("off", "no-such-job")[0], 2)

    def test_kill_switch_off_and_on(self) -> None:
        switch = self.ws / ".loop" / "AUTOMATION_OFF"
        self.assertEqual(self.run_cli("off")[0], 0)
        self.assertTrue(switch.is_file())
        self.write_spec(_spec())
        self.assertIn("automation is OFF", self.run_cli("list")[1])
        self.assertEqual(self.run_cli("on")[0], 0)
        self.assertFalse(switch.exists())
        self.assertEqual(self.run_cli("on")[0], 0, "clearing a clear switch is not an error")

    def test_kill_switch_and_init_are_refused_unattended(self) -> None:
        os.environ["LOOP_UNATTENDED"] = "1"
        self.assertEqual(self.run_cli("off")[0], 2)
        self.assertFalse((self.ws / ".loop" / "AUTOMATION_OFF").exists())
        self.assertEqual(self.run_cli("init")[0], 2)
        self.assertFalse((self.ws / "plan" / "SCHEDULES.json").exists())
        (self.ws / ".loop").mkdir()
        (self.ws / ".loop" / "AUTOMATION_OFF").write_text("off\n", encoding="utf-8")
        self.assertEqual(self.run_cli("on")[0], 2)
        self.assertTrue((self.ws / ".loop" / "AUTOMATION_OFF").exists())

    def test_reset_zeroes_the_breaker_and_keeps_the_last_run(self) -> None:
        state = self.ws / ".loop" / "runs" / "nightly-tests" / "state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"failed_in_a_row": 4, "last": {"exit": 1}}), encoding="utf-8")
        os.environ["LOOP_UNATTENDED"] = "1"
        self.assertEqual(self.run_cli("reset", "nightly-tests")[0], 2)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8"))["failed_in_a_row"], 4)
        del os.environ["LOOP_UNATTENDED"]
        self.assertEqual(self.run_cli("reset", "nightly-tests")[0], 0)
        self.assertEqual(json.loads(state.read_text(encoding="utf-8")), {"failed_in_a_row": 0, "last": {"exit": 1}})

    def test_reset_refuses_a_path_for_a_job(self) -> None:
        self.assertEqual(self.run_cli("reset", "../escape")[0], 2)
        self.assertFalse((self.ws / ".loop").exists())

    def test_check_render_and_list_stay_allowed_unattended(self) -> None:
        self.write_spec(_spec())
        os.environ["LOOP_UNATTENDED"] = "1"
        self.assertEqual(self.run_cli("check")[0], 0)
        self.assertEqual(self.run_cli("list")[0], 0)
        self.assertEqual(self.run_cli("render", "nightly-tests")[0], 0)

    def test_render_refuses_a_spec_that_fails_check(self) -> None:
        self.write_spec(_spec(_job(delivery="merge")))
        code, out, err = self.run_cli("render", "--host", "cron", "nightly-tests")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("delivery merge", err)
        self.write_spec(_spec())
        self.assertEqual(self.run_cli("render", "missing-job")[0], 2)


if __name__ == "__main__":
    unittest.main()
