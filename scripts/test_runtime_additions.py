"""Round 3 runtime additions outside the runner loop: the allow check and the template's allow list,
ref names, `loop pending park`, deploy supersede, the unattended refusals, the Overnight status
section, `/commit --path`, `loop schedule init` and .gitignore, the optional worker approval, the
shared pid check and the template's required files.

Synthetic data in temporary folders only; nothing is installed and nothing touches the network.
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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import dev  # noqa: E402
import execution_runtime  # noqa: E402
import execution_supervisor  # noqa: E402
import loop_cli  # noqa: E402
import pending_writes  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import status  # noqa: E402
import validate_template  # noqa: E402

RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE", "LOOP_RUN_HOME")
TEMPLATE = ROOT / "templates" / "SCHEDULES.example.json"
REFUSED_RULES = ("Bash", "Bash(*)", "Bash(:*)", "PowerShell", "PowerShell(*)", "Bash(git push:*)", "Bash(git:*)",
                 "Bash(git p*)", "Bash(gh pr:*)", "Bash(gh pr merge 7)", "Bash(npm:*)", "Bash(loop pending:*)",
                 "Bash(loop pending approve act-1)", "Bash(loop schedule on:*)", "Bash(terraform:*)",
                 "Bash(sudo git push origin)", "Bash(env:*)", "Bash(env CI=1:*)", "Bash(python -c:*)",
                 "Bash(git -C repo:*)", "Bash(loop --workspace x:*)", "Bash(echo ok; git push:*)",
                 "Bash(make && npm publish)", "Bash(a,b)", "Bash(x(y))", "", 42, None)
ALLOWED_RULES = ("Bash(git status:*)", "Bash(git commit:*)", "Bash(loop pending park:*)", "Bash(npm test:*)",
                 "Bash(python -m pytest:*)", "Bash(npx vitest run:*)", "Bash(gh pr view:*)", "Read", "Edit(src/**)")


def _clean_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1")
    return env


def _git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=True,
                          encoding="utf-8", errors="replace").stdout.strip()


class _Temp(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "ws"
        self.ws.mkdir()

    def template(self) -> dict:
        return json.loads(TEMPLATE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------- allow


class AllowCheck(_Temp):
    def test_rules_that_open_the_shell_or_a_deny_family_are_refused(self) -> None:
        for rule in REFUSED_RULES:
            with self.subTest(rule=rule):
                self.assertTrue(sr.allow_rule_problem(rule))
                for where in ("defaults", "job"):
                    spec = self.template()
                    target = spec["defaults"] if where == "defaults" else spec["jobs"][0]
                    target["allow"] = [rule]
                    problems = schedules.check(spec)
                    self.assertTrue(any("allow" in problem for problem in problems), (where, problems))

    def test_narrow_rules_pass(self) -> None:
        for rule in ALLOWED_RULES:
            with self.subTest(rule=rule):
                self.assertEqual(sr.allow_rule_problem(rule), "")
        spec = self.template()
        spec["jobs"][0]["allow"] = list(ALLOWED_RULES)
        self.assertEqual(schedules.check(spec), [])

    def test_allow_must_be_a_list(self) -> None:
        spec = self.template()
        spec["defaults"]["allow"] = "Bash(git status:*)"
        self.assertTrue(any("allow must be a list" in problem for problem in schedules.check(spec)))

    def test_a_jobs_allow_adds_to_the_defaults(self) -> None:
        job = schedules.merge_job({"allow": ["Read", "Bash(git status:*)"]}, {"id": "x", "allow": ["Read", "Grep"]})
        self.assertEqual(job["allow"], ["Read", "Bash(git status:*)", "Grep"])
        self.assertEqual(schedules.merge_job({}, {"id": "x"})["allow"], [])

    def test_the_templates_defaults_are_read_only_git_commit_and_local_loop_commands(self) -> None:
        spec = self.template()
        self.assertEqual(schedules.check(spec), [], "the template passes `loop schedule check`")
        allow = spec["defaults"]["allow"]
        git_reads = {f"Bash(git {name}:*)" for name in ("status", "diff", "log", "show", "rev-parse", "ls-files")}
        loops = {f"Bash(loop {name}:*)" for name in ("status", "verify", "test", "record", "pending list",
                                                     "pending park", "doubts")}
        self.assertTrue(git_reads | {"Bash(git add:*)", "Bash(git commit:*)"} | loops <= set(allow), allow)
        network = ("push", "fetch", "pull", "clone", "remote", "ls-remote", "submodule", "gh ", "curl", "wget",
                   "npm", "pip", "WebFetch", "WebSearch", "mcp__", "approve", "merge", "deploy")
        for rule in allow:
            self.assertEqual(sr.allow_rule_problem(rule), "", rule)
            self.assertFalse([word for word in network if word in rule], rule)
        self.assertTrue(all(job.get("enabled") is False for job in spec["jobs"]))

    def test_the_key_is_documented_in_the_help(self) -> None:
        self.assertIn("allow", schedules.KEYS_HELP)
        self.assertIn("--allowedTools", schedules.KEYS_HELP)
        self.assertIn("branch_from", schedules.KEYS_HELP)
        self.assertIn("pr_base", schedules.KEYS_HELP)
        self.assertIn("allow", schedules.__doc__)


class RefNames(_Temp):
    def test_branch_from_and_pr_base_must_be_ref_names(self) -> None:
        for key in ("branch_from", "pr_base"):
            for bad in ("-x", "a..b", "HEAD~1", "main^", "a b", "@", "x:y", "", "a/", "/a", "a.lock", "@{u}", 5):
                with self.subTest(key=key, bad=bad):
                    spec = self.template()
                    spec["jobs"][0][key] = bad
                    self.assertTrue(any(key in problem for problem in schedules.check(spec)))
            for good in ("HEAD", "main", "origin/main", "release/2026.12"):
                spec = self.template()
                spec["jobs"][0][key] = good
                self.assertEqual(schedules.check(spec), [], (key, good))

    def test_they_are_job_keys_not_defaults(self) -> None:
        spec = self.template()
        spec["defaults"]["branch_from"] = "main"
        self.assertTrue(schedules.check(spec))


# ---------------------------------------------------------------------------- pending


class Park(_Temp):
    def loop(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = loop_cli.main(["--workspace", str(self.ws), *argv])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def test_park_stages_and_prints_the_id_and_the_approve_line(self) -> None:
        command = "gh issue close 12 --comment fixed"
        code, out, err = self.loop("pending", "park", "--action", "ticket-close", "--subject", "issue 12",
                                   "--command", command, "--reason", "the fix landed", "--evidence", "V-3", "R-1")
        self.assertEqual(code, 0, err)
        [record] = pending_writes.list_actions(self.ws)
        self.assertEqual(out.splitlines(), [f"parked {record['id']} (ticket-close issue 12); nothing ran",
                                            f"  approve: loop pending approve {record['id']}"])
        self.assertEqual((record["status"], record["command"], record["evidence"], record["run_id"]),
                         ("proposed", command, ["V-3", "R-1"], ""))
        self.assertEqual(record["binding"], pending_writes.action_binding("ticket-close", "issue 12", command))
        again = self.loop("pending", "park", "--action", "ticket-close", "--subject", "issue 12",
                          "--command", command, "--reason", "retry")
        self.assertIn(record["id"], again[1], "the same step parked twice is one record")
        self.assertEqual(len(pending_writes.list_actions(self.ws)), 1)

    def test_park_is_allowed_unattended_and_runs_nothing(self) -> None:
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_ID="job-20261210T0300Z", LOOP_RUN_JOB="job")
        with mock.patch("subprocess.run", side_effect=AssertionError("park ran something")), \
                mock.patch("subprocess.Popen", side_effect=AssertionError("park ran something")):
            code, out, err = self.loop("pending", "park", "--action", "push", "--subject", "main",
                                       "--command", "git push origin main", "--reason", "only a person pushes main")
        self.assertEqual(code, 0, err)
        [record] = pending_writes.list_actions(self.ws)
        self.assertEqual(record["run_id"], "job-20261210T0300Z")
        self.assertIn(f'loop --workspace "{self.ws}" pending approve {record["id"]}', out,
                      "outside a run folder the record stays where it was parked, and the line says where")

    def test_park_refuses_unknown_actions_and_empty_fields(self) -> None:
        self.assertEqual(self.loop("pending", "park", "--action", "deploy", "--subject", "prod", "--command", "x",
                                   "--reason", "y")[0], 2, "deploy and worker-merge park through their own commands")
        code, _out, err = self.loop("pending", "park", "--action", "comment", "--subject", "PR 1", "--command", " ",
                                    "--reason", "y")
        self.assertEqual(code, 1)
        self.assertIn("--command", err)
        self.assertEqual(pending_writes.list_actions(self.ws), [])

    def test_action_names_cover_the_park_actions(self) -> None:
        self.assertTrue(set(loop_cli.PARK_ACTIONS) <= set(pending_writes.ACTION_NAMES))
        for name in ("comment", "pr-ready", "ticket-create", "ticket-close", "push", "other", "deploy", "worker-merge"):
            self.assertIn(name, pending_writes.ACTION_NAMES)


class Supersede(_Temp):
    def stage(self, action: str, subject: str, source: str) -> dict:
        return pending_writes.stage_action(self.ws, action=action, subject=subject,
                                           binding=pending_writes.action_binding(action, subject, source),
                                           command=f"loop deploy {subject}", reason="ship it")

    def test_a_new_deploy_supersedes_older_proposals_for_the_same_subject(self) -> None:
        first = self.stage("deploy", "prod", "sha-1")
        other_env = self.stage("deploy", "staging", "sha-1")
        comment = self.stage("comment", "prod", "sha-1")
        second = self.stage("deploy", "prod", "sha-2")
        records = {record["id"]: record for record in pending_writes.list_actions(self.ws)}
        old = records[first["id"]]
        self.assertEqual((old["status"], old["reason"], old["superseded_by"], old["parked_reason"]),
                         ("rejected", f"superseded by {second['id']}", second["id"], "ship it"))
        for kept in (other_env, comment, second):
            self.assertEqual(records[kept["id"]]["status"], "proposed")
        self.assertEqual(self.stage("deploy", "prod", "sha-2")["id"], second["id"], "the same binding dedupes")
        with self.assertRaises(pending_writes.PendingError):
            pending_writes.approve_action(self.ws, first["id"])

    def test_an_approved_deploy_is_not_superseded(self) -> None:
        first = self.stage("deploy", "prod", "sha-1")
        pending_writes.approve_action(self.ws, first["id"])
        self.stage("deploy", "prod", "sha-2")
        records = {record["id"]: record for record in pending_writes.list_actions(self.ws)}
        self.assertEqual(records[first["id"]]["status"], "approved")


class UnattendedRefusals(_Temp):
    def setUp(self) -> None:
        super().setUp()
        self.record = pending_writes.stage_action(self.ws, action="comment", subject="PR 1", binding="b1",
                                                  command="gh pr comment 1", reason="r")
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_ID="job-1")

    def test_the_library_refuses_approve_and_reject(self) -> None:
        for call in (pending_writes.approve_action, pending_writes.reject_action):
            with self.subTest(call=call.__name__), self.assertRaises(pending_writes.PendingError):
                call(self.ws, self.record["id"])
        for call, kwargs in ((pending_writes.approve_pending, {"approve_all": True}),
                             (pending_writes.reject_pending, {"reject_all": True})):
            with self.subTest(call=call.__name__), self.assertRaises(pending_writes.PendingError):
                call(self.ws, **kwargs)
        self.assertEqual(pending_writes.list_actions(self.ws)[0]["status"], "proposed")

    def test_the_cli_refuses_approve_and_reject(self) -> None:
        for verb in ("approve", "reject"):
            with self.subTest(verb=verb):
                err = io.StringIO()
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                    code = loop_cli.main(["--workspace", str(self.ws), "pending", verb, self.record["id"]])
                self.assertEqual(code, 2)
                self.assertIn(f"loop pending {verb} is refused in an unattended run (run job-1)", err.getvalue())
        self.assertEqual(pending_writes.list_actions(self.ws)[0]["status"], "proposed")


class StagedFromARun(_Temp):
    def test_a_run_worktree_parks_in_the_main_workspace_and_emits_run_parked(self) -> None:
        import event_store

        wt = self.ws / ".loop" / "runs" / "job" / "20261210T0300Z" / "wt"
        wt.mkdir(parents=True)
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_ID="job-20261210T0300Z", LOOP_RUN_JOB="job",
                          LOOP_RUN_SLOT="20261210T0300Z", LOOP_RUN_HOME=str(self.ws))
        record = pending_writes.stage_action(wt, action="pr-ready", subject="PR 9", binding="b9",
                                             command="gh pr ready 9", reason="tests are green")
        self.assertTrue((self.ws / ".loop" / "pending" / "actions" / f"{record['id']}.json").is_file())
        self.assertFalse((wt / ".loop" / "pending").exists())
        [event] = [e["payload"] for e in event_store.read(self.ws, "run.parked")]
        self.assertEqual(event, {"run_id": "job-20261210T0300Z", "job": "job", "slot": "20261210T0300Z", "count": 1,
                                 "ids": [record["id"]], "action": "pr-ready"})
        self.assertEqual([r["id"] for r in pending_writes.list_actions(wt)], [record["id"]])

    def test_no_run_id_no_event(self) -> None:
        import event_store

        pending_writes.stage_action(self.ws, action="other", subject="s", binding="b", command="c", reason="r")
        self.assertEqual(event_store.read(self.ws, "run.parked"), [])


# ---------------------------------------------------------------------------- status


class Overnight(_Temp):
    NOW = datetime(2026, 12, 10, 8, 0, tzinfo=timezone.utc)

    def run_json(self, job: str, slot: str, started: datetime, **fields: object) -> str:
        run_id = f"{job}-{slot}"
        folder = self.ws / ".loop" / "runs" / job / slot
        folder.mkdir(parents=True)
        record = {"run_id": run_id, "job": job, "slot": slot, "dry_run": False, "started_at": started.isoformat(),
                  "ended_at": (started + timedelta(minutes=20)).isoformat(), "usd": 0.0, "parked": [], **fields}
        (folder / "run.json").write_text(json.dumps(record), encoding="utf-8")
        return run_id

    def night(self) -> dict[str, str]:
        at = self.NOW.replace
        ids = {
            "brief": self.run_json("morning-brief", "20261209T0700Z", at(day=9, hour=7), stop="terminus", exit=0),
            "old": self.run_json("fix", "20261208T0300Z", at(day=8, hour=3), stop="terminus", exit=0, usd=9.0),
            "done": self.run_json("fix", "20261210T0300Z", at(hour=3), stop="terminus", exit=0, usd=1.5),
            "failed": self.run_json("lint", "20261210T0300Z", at(hour=3), stop="budget", exit=1, usd=2.0),
            "dry": self.run_json("lint", "20261210T0400Z-dry-run", at(hour=4), stop="dry-run", exit=0, dry_run=True),
        }
        action = pending_writes.stage_action(self.ws, action="comment", subject="PR 7", binding="b7",
                                             command="gh pr comment 7", reason="ask", run_id="triage-20261210T0300Z")
        ids["action"] = action["id"]
        parked = [{"kind": "action", "id": action["id"], "status": "proposed", "line": "x"},
                  {"kind": "doubt", "id": "DQ-1", "status": "open", "line": "doubt DQ-1 opened by the run: answer it"}]
        ids["parked"] = self.run_json("triage", "20261210T0300Z", at(hour=3), stop="terminus", exit=2, parked=parked)
        lock = self.ws / ".loop" / "runs" / "triage" / "20261210T0100Z.lock"
        lock.write_text(json.dumps({"run_id": "triage-20261210T0100Z", "started_at": at(hour=1).isoformat(),
                                    "budget_minutes": 10}), encoding="utf-8")
        ids["lost"] = "triage-20261210T0100Z"
        (self.ws / ".loop" / "runs" / "triage" / "state.json").write_text(json.dumps({"failed_in_a_row": 3}),
                                                                          encoding="utf-8")
        return ids

    def test_the_section_counts_the_night(self) -> None:
        ids = self.night()
        lines = status.overnight_lines(self.ws, now=self.NOW)
        self.assertEqual(lines[:4], ["## Overnight", "", "Scheduled runs since the last brief (2026-12-09 07:00Z): 4.", ""])
        body = "\n".join(lines)
        self.assertIn(f"- Done: 1 (`{ids['done']}`)", body)
        self.assertIn(f"- Waiting on you: 2 (`{ids['parked']}`)", body)
        self.assertIn("  - doubt DQ-1 opened by the run: answer it", body)
        self.assertIn(f"  - action {ids['action']} comment PR 7: `loop pending approve {ids['action']}`", body)
        self.assertIn(f"- Failed: 1 (`{ids['failed']}`)", body)
        self.assertIn(f"- Lost (started, never reported): 1 (`{ids['lost']}`)", body)
        self.assertIn("- Breaker tripped: triage", body)
        self.assertEqual(lines[-1], "- Cost: 3.50 USD")
        self.assertNotIn(ids["old"], body)
        self.assertNotIn(ids["brief"], body)
        self.assertNotIn("dry-run", body)

    def test_an_approved_action_no_longer_waits(self) -> None:
        ids = self.night()
        pending_writes.approve_action(self.ws, ids["action"])
        body = "\n".join(status.overnight_lines(self.ws, now=self.NOW))
        self.assertIn("- Waiting on you: 1", body)
        self.assertNotIn(f"loop pending approve {ids['action']}", body)

    def test_without_a_brief_the_window_is_24_hours(self) -> None:
        self.run_json("fix", "20261209T0700Z", self.NOW - timedelta(hours=25), stop="terminus", exit=0)
        recent = self.run_json("fix", "20261210T0300Z", self.NOW - timedelta(hours=5), stop="terminus", exit=0)
        lines = status.overnight_lines(self.ws, now=self.NOW)
        self.assertEqual(lines[2], "Scheduled runs since the last 24 hours: 1.")
        self.assertIn(f"- Done: 1 (`{recent}`)", lines)

    def test_inside_a_run_the_brief_reads_the_main_workspace(self) -> None:
        ids = self.night()
        wt = self.ws / ".loop" / "runs" / "morning-brief" / "20261210T0700Z" / "wt"
        wt.mkdir(parents=True)
        self.assertEqual(status.overnight_lines(wt, now=self.NOW), [], "attended, the worktree has no runs")
        os.environ.update(LOOP_UNATTENDED="1", LOOP_RUN_HOME=str(self.ws), LOOP_RUN_ID=ids["done"])
        lines = status.overnight_lines(wt, now=self.NOW)
        self.assertEqual(lines[2], "Scheduled runs since the last brief (2026-12-09 07:00Z): 3.",
                         "the run asking is left out")

    def test_the_section_goes_before_human_blockers(self) -> None:
        text = "# Status\n\n## Human Blockers\n\n- none\n"
        with mock.patch.object(status, "overnight_lines", return_value=["## Overnight", "", "- Done: 0"]):
            merged = status._with_overnight(text, self.ws)
        self.assertEqual(merged, "# Status\n\n## Overnight\n\n- Done: 0\n\n## Human Blockers\n\n- none\n")

    def test_no_runs_means_no_section_and_the_same_bytes(self) -> None:
        self.assertEqual(status.overnight_lines(self.ws, now=self.NOW), [])
        with_section = status.summarize(self.ws)
        with mock.patch.object(status, "_with_overnight", side_effect=lambda text, ws: text):
            without = status.summarize(self.ws)
        self.assertEqual(with_section.encode("utf-8"), without.encode("utf-8"))
        self.assertNotIn("Overnight", with_section)

    def test_a_broken_runs_folder_degrades_to_the_plain_snapshot(self) -> None:
        text = "## Human Blockers\n"
        with mock.patch.object(status, "overnight_lines", side_effect=OSError("disk gone")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(status._with_overnight(text, self.ws), text)


# ---------------------------------------------------------------------------- dev, schedule init


class CommitNamedPaths(_Temp):
    def setUp(self) -> None:
        super().setUp()
        _git(self.ws, "init", "-q", "-b", "main")
        for key, value in (("user.email", "t@example.invalid"), ("user.name", "T"), ("commit.gpgsign", "false"),
                           ("core.autocrlf", "false")):
            _git(self.ws, "config", key, value)
        for name in ("notes.md", "other.md"):
            (self.ws / name).write_text("one\n", encoding="utf-8")
        _git(self.ws, "add", "-A")
        _git(self.ws, "commit", "-q", "-m", "init")
        (self.ws / "notes.md").write_text("two\n", encoding="utf-8")
        (self.ws / "other.md").write_text("two\n", encoding="utf-8")

    def commit(self, **kwargs: object) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.cmd_commit(self.ws, message="docs(notes): second line", **kwargs)
        return code, out.getvalue()

    def test_no_path_refuses_and_stages_nothing(self) -> None:
        code, out = self.commit()
        self.assertEqual(code, 1)
        self.assertIn("Nothing was staged: name each file or folder to commit with --path", out)
        self.assertEqual(_git(self.ws, "diff", "--cached", "--name-only"), "")
        self.assertEqual(_git(self.ws, "log", "--format=%s"), "init")

    def test_only_the_named_paths_are_committed(self) -> None:
        _git(self.ws, "add", "other.md")  # staged earlier, and still left out of this commit
        code, out = self.commit(paths=["notes.md"])
        self.assertEqual(code, 0, out)
        self.assertIn("$ git add -- notes.md", out)
        self.assertNotIn("git add -A", out)
        self.assertEqual(_git(self.ws, "show", "--name-only", "--format=", "HEAD"), "notes.md")
        self.assertEqual(_git(self.ws, "diff", "--cached", "--name-only"), "other.md")

    def test_the_cli_takes_repeated_paths(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = dev.main(["--workspace", str(self.ws), "commit", "--message", "docs(notes): both",
                             "--path", "notes.md", "--path", "other.md"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(sorted(_git(self.ws, "show", "--name-only", "--format=", "HEAD").splitlines()),
                         ["notes.md", "other.md"])


class ScheduleInitIgnoresLoopState(_Temp):
    def init(self) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = schedules.main(["--workspace", str(self.ws), "init"])
        return code, out.getvalue()

    def test_a_missing_gitignore_gets_the_line_and_says_so(self) -> None:
        code, out = self.init()
        self.assertEqual(code, 0)
        # all of .loop/ but the dev config, which a hosted run needs for its test command
        self.assertEqual((self.ws / ".gitignore").read_text(encoding="utf-8"), ".loop/*\n!.loop/dev_config.json\n")
        self.assertIn("added .loop/* to .gitignore", out)
        spec = json.loads((self.ws / "plan" / "SCHEDULES.json").read_text(encoding="utf-8"))
        self.assertTrue(all(job["enabled"] is False for job in spec["jobs"]))

    def test_an_existing_file_keeps_its_line_endings(self) -> None:
        (self.ws / ".gitignore").write_bytes(b"node_modules/\r\ndist/")
        code, out = self.init()
        self.assertEqual(code, 0)
        self.assertEqual((self.ws / ".gitignore").read_bytes(),
                         b"node_modules/\r\ndist/\r\n.loop/*\r\n!.loop/dev_config.json\r\n")
        self.assertIn("added .loop/", out)

    def test_an_ignored_loop_folder_is_left_alone(self) -> None:
        for line in (".loop/", "/.loop", ".loop"):
            with self.subTest(line=line):
                (self.ws / "plan" / "SCHEDULES.json").unlink(missing_ok=True)
                (self.ws / ".gitignore").write_text(f"# local\n{line}\n", encoding="utf-8")
                code, out = self.init()
                self.assertEqual(code, 0)
                self.assertEqual((self.ws / ".gitignore").read_text(encoding="utf-8"), f"# local\n{line}\n")
                self.assertNotIn(".gitignore", out)


# ---------------------------------------------------------------------------- worker, pid, template


class OptionalApproval(_Temp):
    def worker(self, *argv: str) -> list[str]:
        seen: list[list[str]] = []
        args = loop_cli.build_parser().parse_args(["worker", *argv])
        with mock.patch.object(loop_cli, "run_script", side_effect=lambda script, extra: seen.append(extra) or 0):
            self.assertEqual(loop_cli.cmd_worker(args), 0)
        return seen[0]

    def test_merge_without_approval_passes_no_flag(self) -> None:
        self.assertNotIn("--approval", self.worker("merge-local", "run-1", "--target", "main"))
        self.assertNotIn("--approval", self.worker("merge-github", "run-1", "--pr", "7"))

    def test_an_approval_id_is_passed_through(self) -> None:
        extra = self.worker("merge-local", "run-1", "--target", "main", "--approval", "act-0123456789ab")
        self.assertEqual(extra[extra.index("--approval") + 1], "act-0123456789ab")

    def test_execution_cli_no_longer_requires_it(self) -> None:
        for argv in (["merge-local", "run-1", "--target", "main"], ["merge-github", "run-1", "--pr", "7"]):
            with self.subTest(argv=argv[0]):
                done = subprocess.run([sys.executable, str(SCRIPTS / "execution_cli.py"), "--workspace", str(self.ws),
                                       *argv], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                      env=dict(os.environ), timeout=120)
                self.assertNotIn("the following arguments are required", done.stderr)
                self.assertNotIn("--approval", done.stderr)


class SharedPidCheck(unittest.TestCase):
    def test_runtime_and_supervisor_use_the_runners_check(self) -> None:
        gone = subprocess.Popen([sys.executable, "-c", "pass"])
        gone.wait()
        with mock.patch.object(sr, "pid_alive", wraps=sr.pid_alive) as shared:
            self.assertTrue(execution_runtime.ExecutionRuntime._pid_alive(os.getpid()))
            self.assertFalse(execution_supervisor.SupervisorController._alive(gone.pid))
        self.assertEqual(shared.call_count, 2)

    @unittest.skipUnless(os.name == "nt", "signal 0 is CTRL_C_EVENT only on Windows")
    def test_no_os_kill_on_windows(self) -> None:
        with mock.patch.object(os, "kill", side_effect=AssertionError("os.kill on Windows")):
            self.assertTrue(execution_runtime.ExecutionRuntime._pid_alive(os.getpid()))
            self.assertFalse(execution_runtime.ExecutionRuntime._pid_alive(0))

    def test_no_import_cycle(self) -> None:
        code = ("import sys; import scheduled_run; assert 'execution_runtime' not in sys.modules; "
                "import execution_supervisor, execution_runtime; print('ok')")
        done = subprocess.run([sys.executable, "-c", code], cwd=SCRIPTS, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=120,
                              env={**_clean_env(), "PYTHONPATH": str(SCRIPTS)})
        self.assertEqual(done.stdout.strip(), "ok", done.stderr)


class RequiredFiles(unittest.TestCase):
    def test_unattended_is_a_required_file(self) -> None:
        self.assertIn("scripts/unattended.py", validate_template.REQUIRED_PATHS)
        self.assertTrue((ROOT / "scripts" / "unattended.py").is_file())


if __name__ == "__main__":
    unittest.main()
