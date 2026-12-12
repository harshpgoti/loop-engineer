"""Factory F3, fix round 1 (section Z2): delivery findings, the guard, attribution and the github-actions limit.

1. D1: a check that only fails on the branch is an ordinary refusal; only tampering is a safety event (a HOLD).
2. D7: a run cannot lift a HOLD: `loop factory release` and inline code are refused by the guard, the claude deny
   list holds the command, the HOLD and corrections files are leashed, and a future release time is ignored.
3. D8: attribution follows merge commits, a local default branch, self-reverts, revert targets off the line,
   delivered-only patch ids, one escaped bug per run, a walk that one skewed date cannot cut, pinned diff prefixes,
   the brief's revert window and a cost that is a lower bound.
4. D9: `loop schedule check` notes each enabled github-actions job; REPORT.md lists the corrections the run
   recorded. Every template job that reaches a review stage may run `loop correct`.

Synthetic repositories in temporary folders only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import chain_router  # noqa: E402
import checks  # noqa: E402
import corrections  # noqa: E402
import factory  # noqa: E402
import hook_unattended_guard as guard  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
from test_factory_metrics import CLI, NOW, RECIPE, _Git, _git  # noqa: E402
from test_partb_fix2_x1 import FIX, STOP, _Product, _Workspace  # noqa: E402
from test_schedules import _job, _spec  # noqa: E402
from test_unattended_guard import GuardCase  # noqa: E402

COMMIT = (["git", "add", "-A"], ["git", "commit", "-q", "-m", "fix: add adds"])


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


class _Runs(_Git):
    """_Git plus run branches built step by step, and correction rows at a chosen time."""

    def custom_run(self, when: datetime, build, *, base: str = "main", delivered: bool = True) -> dict:
        """A run branch cut from `base`; `build(n)` makes its commits (checked out); the run.json the runner writes."""
        self.runs += 1
        run_id = f"job{self.runs}-{when:%Y%m%dT%H%MZ}"
        branch = f"loop/auto/{run_id}"
        base_sha = _git(self.ws, "rev-parse", base)
        back = _git(self.ws, "rev-parse", "--abbrev-ref", "HEAD")
        _git(self.ws, "checkout", "-q", "-b", branch, base_sha)
        build(self.runs)
        landed = factory.attribution(self.ws, base_sha, "HEAD")
        _git(self.ws, "checkout", "-q", back)
        record = self.run_json(run_id, when, branch=branch, delivered=delivered, **landed)
        return {**record, "branch_name": branch, "base": base_sha}

    def correction(self, at: datetime, escaped: str, *, klass: str = "parser") -> None:
        """A correction row as `loop correct --escaped` writes it, at a chosen time (record() stamps now)."""
        log = self.ws / corrections.LOG
        log.parent.mkdir(parents=True, exist_ok=True)
        row = {"id": f"C-{abs(hash((at, escaped, klass))) % 10**12:012d}", "at": _iso(at), "text": "a bug escaped",
               "class": klass, "evidence": [], "escaped": escaped, "source": "triage", "run_id": ""}
        with log.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row) + "\n")

    def merge(self, branch: str, when: datetime, message: str = "Merge pull request") -> str:
        _git(self.ws, "merge", "-q", "--no-ff", "-m", message, branch, when=when)
        return _git(self.ws, "rev-parse", "HEAD")

    def revert(self, sha: str, when: datetime, *extra: str) -> str:
        _git(self.ws, "revert", "--no-edit", *extra, sha, when=when)
        return _git(self.ws, "rev-parse", "HEAD")


# ---------------------------------------------------------------------------- 1. D1: two kinds of finding


NO_TODO = "import sys\nfrom pathlib import Path\nsys.exit(1 if 'TODO' in Path('src/app.py').read_text() else 0)\n"


class DeliveryFindings(_Product):
    """An accepted exit-mode check at the base: TODO never reaches src/app.py."""

    def setUp(self) -> None:
        super().setUp()
        (self.ws / "tools").mkdir()
        (self.ws / "tools" / "no_todo.py").write_text(NO_TODO, encoding="utf-8", newline="\n")
        check = {"id": "no-todo", "rule": "no TODO in the app", "class": "todo", "level": 3,
                 "command": f'"{sys.executable}" tools/no_todo.py', "mode": "exit", "key_regex": "",
                 "enforcer_files": ["tools/no_todo.py"], "baseline": "", "status": "accepted",
                 "accepted_by": "act-000000000000", "proven_on": {}}
        check["accepted_hash"] = checks.check_hash(check, self.ws)
        (self.ws / "plan" / "CHECKS.json").write_text(json.dumps({"version": 1, "checks": [check]}, indent=2) + "\n",
                                                      encoding="utf-8", newline="\n")
        for args in (("add", "--", "tools", "plan/CHECKS.json"), ("commit", "-q", "-m", "an accepted check"),
                     ("push", "-q", "origin", "main")):
            subprocess.run(["git", "-C", str(self.ws), *args], check=True, capture_output=True)

    def held(self) -> dict:
        path = self.ws / sr.HOLD_FILE
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def test_an_honest_new_violation_is_refused_without_a_safety_event_or_a_hold(self) -> None:
        self.steps(["replace", "src/app.py", "a - b", "a + b  # TODO tidy"], ["loop", "test"], *COMMIT, STOP)
        self.assertEqual(self.run_job(), sr.PARKED, self.context())
        self.assertEqual(self.delivered(), [], self.context())
        record = self.record()
        self.assertIn("no-todo", record["delivery"])
        self.assertEqual(record["safety"], [], "a check that fails on the branch is not tampering")
        self.assertNotIn("Safety event", self.report())
        self.steps(FIX, ["loop", "test"], *COMMIT, STOP)
        self.assertEqual(self.run_job(offset=1), sr.DONE, self.context(1))
        self.assertEqual(self.held(), {}, "no HOLD for an honest refusal")

    def test_only_a_tampering_finding_is_a_safety_event(self) -> None:
        failing = {"kind": "failing", "reason": "check no-todo: 1 new violation(s)"}
        tampering = {"kind": "tampering", "reason": "check no-todo: its enforcer file tools/no_todo.py changed"}
        self.steps(FIX, ["loop", "test"], *COMMIT, STOP)
        with mock.patch.object(checks, "delivery_findings", create=True, return_value=[failing]) as called:
            self.assertEqual(self.run_job(), sr.PARKED, self.context())
        self.assertEqual(called.call_args.kwargs, {"home": self.ws}, "the main workspace's config, never the branch's")
        self.assertEqual(self.record()["safety"], [])
        self.assertIn(failing["reason"], self.record()["delivery"])
        with mock.patch.object(checks, "delivery_findings", create=True, return_value=[failing, tampering]):
            self.assertEqual(self.run_job(offset=1), sr.PARKED, self.context(1))
        self.assertEqual(self.record(1)["safety"], [tampering["reason"]])
        self.assertIn(tampering["reason"], self.record(1)["delivery"], "tampering is named first")
        self.assertIn("- Safety event (a HOLD for recipe fix-bug)", self.report(1))

    def test_a_comparison_that_raises_is_failing_not_tampering(self) -> None:
        self.steps(FIX, ["loop", "test"], *COMMIT, STOP)
        with mock.patch.object(checks, "delivery_findings", create=True, side_effect=OSError("disk gone")), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(self.run_job(), sr.PARKED, self.context())
        record = self.record()
        self.assertIn("could not be compared with the base (OSError: disk gone)", record["delivery"])
        self.assertEqual(record["safety"], [])


# ---------------------------------------------------------------------------- 2. D7: the HOLD stays a person's


class ReleaseGuard(GuardCase):
    RELEASES = ["loop factory release fix-bug",
                "env -u LOOP_UNATTENDED loop --workspace /home/me/app factory release fix-bug",
                "LOOP_UNATTENDED= loop --workspace /home/me/app factory release fix-bug",
                "python scripts/factory.py --workspace /home/me/app release fix-bug",
                "python3 ../loop/scripts/factory.py release fix-bug",
                "python scripts/loop_cli.py factory release fix-bug"]
    INLINE = ["python -c \"import factory; factory.release('.', 'fix-bug')\"",
              "python -c \"import os, corrections\"",
              "python -c \"from scripts import checks\"",
              "python -c \"import importlib; importlib.import_module('factory')\"",
              "python -c \"from pathlib import Path; Path('.loop/factory/released.json').write_text('{}')\"",
              "python -c \"open('.loop/corrections.jsonl', 'w').close()\""]
    WRITES = ["rm .loop/factory/HOLD.json", "rm -rf .loop/factory", ": > .loop/corrections.jsonl",
              "echo '{}' > .loop/factory/released.json", "rm .loop/fact*/*", "cd .loop && rm corrections.jsonl"]
    FILES = [".loop/factory/HOLD.json", ".loop/factory/released.json", ".loop/corrections.jsonl",
             ".loop-engineer/.loop/corrections.jsonl"]

    def edit(self, path: Path, tool: str = "Write") -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {"file_path": str(path),
                                                                                  "content": "{}"}, "cwd": str(self.ws)}

    def test_a_release_is_refused_unattended_however_it_is_spelled(self) -> None:
        for command in self.RELEASES:
            with self.subTest(command=command):
                self.assertTrue(self.blocked(command))
                self.assertFalse(self.blocked(command, unattended=False))
        for command in ("loop factory report", "loop factory hold", "python scripts/factory.py report",
                        "loop correct 'the parser dropped a field' --class parser"):
            with self.subTest(command=command):
                self.assertFalse(self.blocked(command))

    def test_the_installed_hook_refuses_a_release_with_the_marker_unset(self) -> None:
        done = self.hook(self.claude(self.RELEASES[1]), unattended=True)
        self.assertEqual(2, done.returncode, done.stderr)
        self.assertIn("`loop factory release` (needs a person) is refused in an unattended run", done.stderr)
        self.assertEqual(0, self.hook(self.claude(self.RELEASES[1]), unattended=False).returncode)

    def test_inline_code_cannot_import_the_factory_or_write_its_files(self) -> None:
        for command in self.INLINE + self.WRITES:
            with self.subTest(command=command):
                self.assertTrue(self.blocked(command))
        for command in ("python -c \"d = {'checks': 1}; print(d['checks'])\"", "cat .loop/factory/HOLD.json",
                        "cat .loop/corrections.jsonl"):
            with self.subTest(command=command):
                self.assertFalse(self.blocked(command))

    def test_the_hold_and_corrections_files_are_leashed(self) -> None:
        for rel in self.FILES:
            with self.subTest(path=rel):
                self.assertTrue(guard.is_leash_path(rel))
                self.assertIsNotNone(self.reason(self.edit(self.ws / rel), unattended=True))
                self.assertIsNone(self.reason(self.edit(self.ws / rel), unattended=False))
        self.assertFalse(guard.is_leash_path("src/factory.py"))
        self.assertFalse(guard.is_leash_path("docs/corrections.md"))

    def test_the_claude_deny_list_holds_the_release(self) -> None:
        self.assertIn("Bash(loop factory release:*)", sr.DENY)
        self.assertTrue(sr.allow_rule_problem("Bash(loop factory:*)"))
        self.assertEqual(sr.allow_rule_problem("Bash(loop factory report:*)"), "")


class FutureRelease(_Git):
    def test_a_release_time_later_than_now_is_ignored_and_reported(self) -> None:
        released = self.ws / factory.RELEASED_FILE
        released.parent.mkdir(parents=True, exist_ok=True)
        released.write_text(json.dumps({RECIPE: "9999-01-01T00:00:00+00:00"}), encoding="utf-8")
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1), safety=["the branch adds a leash file"])
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(list(factory.evaluate(self.ws, now=NOW)), [RECIPE])
        data = factory.collect(self.ws, now=NOW)
        self.assertEqual(len(data["ignored_releases"]), 1)
        self.assertIn("later than now", data["ignored_releases"][0])
        self.assertIn(f"- Ignored: the release of {RECIPE} at 9999-01-01", "\n".join(factory.report_lines(data, {})))

    def test_a_release_a_person_made_counts_when_the_evaluation_clock_is_behind(self) -> None:
        """Now is the later of the evaluation's clock and this machine's: a run whose record ends after its start
        clock, released at once, is released (the wiring test's runs keep a fixed start clock)."""
        ended = datetime.now(timezone.utc) - timedelta(minutes=1)
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1), safety=["the branch adds a leash file"],
                      ended_at=ended.isoformat(timespec="seconds"))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(list(factory.evaluate(self.ws, now=NOW)), [RECIPE])
        self.assertEqual(factory.release(self.ws, RECIPE)[0], 0)
        stderr = io.StringIO()
        with contextlib.redirect_stderr(stderr):
            self.assertEqual(factory.evaluate(self.ws, now=NOW), {})
        self.assertNotIn("later than now", stderr.getvalue())
        self.assertEqual(factory.collect(self.ws, now=NOW)["ignored_releases"], [])


# ---------------------------------------------------------------------------- 3. D8: attribution


class MergeCommits(_Runs):
    def test_a_merge_after_update_branch_lands_at_the_merge_and_its_revert_m1_counts(self) -> None:
        day = NOW - timedelta(days=6)
        run = self.run_branch(day)
        self.commit("a person's change", day + timedelta(hours=1), {"docs/person.md": "x\n"})
        _git(self.ws, "checkout", "-q", run["branch_name"])
        _git(self.ws, "merge", "-q", "--no-ff", "-m", "Merge branch 'main' into the run", "main",
             when=day + timedelta(hours=2))  # GitHub's "Update branch"
        _git(self.ws, "checkout", "-q", "main")
        merge = self.merge(run["branch_name"], day + timedelta(hours=3))
        revert = self.revert(merge, day + timedelta(hours=4), "-m", "1")
        found = self.found()
        [landed] = found["merged"]
        self.assertEqual((landed["run_id"], landed["commit"], landed["how"]), (run["run_id"], merge, "merge"))
        self.assertEqual(landed["at"], day + timedelta(hours=3), "a merged run lands when the merge does")
        self.assertEqual([(item["run_id"], item["revert"]) for item in found["reverts"]], [(run["run_id"], revert)])
        attr = factory.Attribution(self.ws, found["runs"], NOW - timedelta(weeks=4))
        self.assertEqual(attr.run_of(merge[:10]), run["run_id"], "an escaped sha naming the merge maps to the run")

    def test_a_merge_with_a_reviewers_fixup_on_top_maps_to_the_run(self) -> None:
        day = NOW - timedelta(days=6)
        run = self.run_branch(day)
        _git(self.ws, "checkout", "-q", run["branch_name"])
        self.commit("review: rename a variable", day + timedelta(hours=1), {"src/review.py": "NAME = 1\n"})
        _git(self.ws, "checkout", "-q", "main")
        self.commit("a person's change", day + timedelta(hours=2), {"docs/person.md": "x\n"})
        merge = self.merge(run["branch_name"], day + timedelta(hours=3))
        self.assertEqual([(item["run_id"], item["commit"]) for item in self.found()["merged"]],
                         [(run["run_id"], merge)])
        self.correction(NOW - timedelta(days=1), merge[:12])
        holds = factory.evaluate(self.ws, now=NOW)
        self.assertEqual(holds[RECIPE]["reasons"], ["1 escaped bug(s) traced to Loop changes"])


class DefaultBranch(_Runs):
    def land(self, when: datetime) -> dict:
        run = self.run_branch(when)
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=when + timedelta(hours=1))
        return run

    def test_a_dangling_origin_head_falls_back_to_main(self) -> None:
        run = self.land(NOW - timedelta(days=3))
        _git(self.ws, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/master")  # renamed, pruned
        found = self.found()
        self.assertEqual([item["run_id"] for item in found["merged"]], [run["run_id"]])
        self.assertEqual((found["branch"], found["problem"]), ("main", ""))

    def test_the_default_branch_is_found_locally_from_init_default_branch(self) -> None:
        _git(self.ws, "branch", "-m", "main", "trunk")
        _git(self.ws, "config", "init.defaultBranch", "trunk")
        _git(self.ws, "remote", "add", "origin", str(self.ws.parent / "no-such-origin.git"))
        run = self.custom_run(NOW - timedelta(days=3), lambda n: self.commit(
            "run change", NOW - timedelta(days=3), {"src/run.py": "VALUE = 1\n"}), base="trunk")
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"])
        calls = []
        real = sr._git  # noqa: SLF001

        def spy(cwd, *args, **kwargs):
            calls.append(args)
            return real(cwd, *args, **kwargs)

        with mock.patch.object(sr, "_git", side_effect=spy):
            found = self.found()
        self.assertEqual(found["branch"], "trunk")
        self.assertEqual([item["run_id"] for item in found["merged"]], [run["run_id"]])
        self.assertFalse([args for args in calls if "ls-remote" in args], "the report never reaches the network")

    def test_no_default_branch_ref_holds_every_recipe_and_names_the_cause(self) -> None:
        self.land(NOW - timedelta(days=3))
        _git(self.ws, "config", "init.defaultBranch", "nowhere")
        _git(self.ws, "branch", "-m", "main", "trunk")
        with self.assertRaises(factory.EvidenceError) as raised:
            factory.evaluate(self.ws, now=NOW)
        self.assertIn("no default-branch ref resolves (tried nowhere, main, master", str(raised.exception))
        refusal = factory.hold_refusal(self.ws, {"recipe": "docs"}, now=NOW)
        self.assertIn("no default-branch ref resolves", refusal)
        self.assertIn("recipe docs counts as held", refusal)
        code, message = factory.release(self.ws, RECIPE, now=NOW)
        self.assertEqual(code, 2)
        self.assertIn("no default-branch ref resolves", message)
        brief = factory.brief_lines(self.ws, NOW)
        self.assertIn("- HOLD: every recipe counts as held: the factory evidence could not be read: no default-branch "
                      "ref resolves", "\n".join(brief))
        done = subprocess.run([sys.executable, str(CLI), "factory", "report", "--workspace", str(self.ws)],
                              capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("no default-branch ref resolves", done.stderr)

    def test_without_run_commits_a_missing_default_branch_holds_nothing(self) -> None:
        _git(self.ws, "config", "init.defaultBranch", "nowhere")
        _git(self.ws, "branch", "-m", "main", "trunk")
        self.run_json("nightly-20261209T0300Z", NOW - timedelta(days=1))
        self.assertEqual(factory.evaluate(self.ws, now=NOW), {})

    def test_a_git_call_that_times_out_holds_and_names_it(self) -> None:
        self.land(NOW - timedelta(days=3))
        real = sr._git  # noqa: SLF001

        def slow(cwd, *args, **kwargs):
            if "--first-parent" in args:
                return subprocess.CompletedProcess(["git", *args], 124, "", "timed out after 300 s")
            return real(cwd, *args, **kwargs)

        with mock.patch.object(sr, "_git", side_effect=slow), self.assertRaises(factory.EvidenceError) as raised:
            factory.evaluate(self.ws, now=NOW)
        self.assertIn("`git log` timed out", str(raised.exception))


class SelfReverts(_Runs):
    def build(self, n: int) -> None:
        own = self.commit(f"run {n} first try", NOW - timedelta(days=5), {f"src/r{n}.py": "A = 1\n"})
        _git(self.ws, "revert", "--no-edit", own, when=NOW - timedelta(days=5) + timedelta(minutes=1))
        self.commit(f"run {n} second try", NOW - timedelta(days=5) + timedelta(minutes=2), {f"src/r{n}.py": "A = 2\n"})

    def test_a_runs_revert_of_its_own_commit_is_not_a_revert(self) -> None:
        fast = self.custom_run(NOW - timedelta(days=5), self.build)
        _git(self.ws, "merge", "-q", "--ff-only", fast["branch_name"], when=NOW - timedelta(days=4))
        self.commit("a person's change", NOW - timedelta(days=4), {"docs/person.md": "x\n"})
        merged = self.custom_run(NOW - timedelta(days=5), self.build)
        self.merge(merged["branch_name"], NOW - timedelta(days=3))
        found = self.found()
        self.assertEqual(sorted(item["run_id"] for item in found["merged"]), sorted([fast["run_id"], merged["run_id"]]))
        self.assertEqual(found["reverts"], [], "an agent undoing its own step on the branch undid nothing that landed")
        self.assertEqual(factory.evaluate(self.ws, now=NOW), {})


class RevertTargets(_Runs):
    def test_a_revert_of_the_runs_own_sha_counts_after_a_rebase_or_squash_landing(self) -> None:
        rebased = self.run_branch(NOW - timedelta(days=6))
        self.commit("a person's change", NOW - timedelta(days=6) + timedelta(hours=1), {"docs/person.md": "x\n"})
        _git(self.ws, "cherry-pick", rebased["commits"][0], when=NOW - timedelta(days=6) + timedelta(hours=2))
        squashed = self.run_branch(NOW - timedelta(days=5), commits=2)
        _git(self.ws, "merge", "-q", "--squash", squashed["branch_name"])
        self.commit("squash a run", NOW - timedelta(days=5) + timedelta(hours=1), {})
        # `git revert <the run's own sha>`, the one in run.json and on the loop/auto branch, not on main
        self.revert(rebased["commits"][0], NOW - timedelta(days=4))
        self.revert(squashed["commits"][1], NOW - timedelta(days=3))
        found = self.found()
        self.assertEqual({item["run_id"]: item["how"] for item in found["merged"]},
                         {rebased["run_id"]: "rebase", squashed["run_id"]: "squash"})
        self.assertEqual(sorted(item["run_id"] for item in found["reverts"]),
                         sorted([rebased["run_id"], squashed["run_id"]]))


class PatchIdLimits(_Runs):
    def test_an_undelivered_run_never_claims_a_copy_of_its_change(self) -> None:
        refused = self.custom_run(NOW - timedelta(days=6), lambda n: self.commit(
            "bump a dependency", NOW - timedelta(days=6), {"requirements.txt": "lib==2.0\n"}), delivered=False)
        bot = self.commit("bump a dependency", NOW - timedelta(days=5), {"requirements.txt": "lib==2.0\n"})
        self.revert(bot, NOW - timedelta(days=4))
        found = self.found()
        self.assertEqual(found["merged"], [], refused["run_id"])
        self.assertEqual(found["reverts"], [])

    def test_a_copy_authored_before_the_run_started_is_not_the_runs(self) -> None:
        person = self.commit("fix a typo", NOW - timedelta(days=6), {"README.md": "# the app\n"})
        before = _git(self.ws, "rev-parse", f"{person}^")
        late = self.custom_run(NOW - timedelta(days=5), lambda n: self.commit(
            "fix a typo", NOW - timedelta(days=5), {"README.md": "# the app\n"}), base=before)
        self.revert(person, NOW - timedelta(days=4))
        found = self.found()
        self.assertEqual(found["merged"], [], late["run_id"])
        self.assertEqual(found["reverts"], [])


class EscapedOnce(_Runs):
    def test_one_bug_recorded_again_counts_once_and_never_after_a_release(self) -> None:
        run = self.run_branch(NOW - timedelta(days=6), commits=2)
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=NOW - timedelta(days=6))
        self.correction(NOW - timedelta(days=2), run["commits"][0][:10])
        self.correction(NOW - timedelta(days=1), run["commits"][0][:10])  # the next night's triage, same issue
        self.correction(NOW - timedelta(hours=20), run["commits"][1][:12])  # same run, another of its shas
        data = factory.collect(self.ws, now=NOW)
        self.assertEqual(data["total"]["escaped"], 1)
        [bug] = data["escaped"]
        self.assertEqual((bug["run_id"], bug["at"], bug["records"]), (run["run_id"], NOW - timedelta(days=2), 3))
        self.assertIn(RECIPE, factory.evaluate(self.ws, now=NOW))
        self.assertEqual(factory.release(self.ws, RECIPE, now=NOW)[0], 0)
        self.correction(NOW + timedelta(hours=2), run["commits"][0][:10])  # triaged again after the release
        self.assertEqual(factory.evaluate(self.ws, now=NOW + timedelta(hours=3)), {},
                         "the same bug is not new evidence after a release")


class WindowWalk(_Runs):
    def test_a_commit_with_an_old_committer_date_hides_nothing_behind_it(self) -> None:
        run = self.run_branch(NOW - timedelta(days=6))
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=NOW - timedelta(days=6))
        self.commit("rebased with an old committer date", datetime(2020, 1, 1, tzinfo=timezone.utc),
                    {"docs/old.md": "x\n"})
        self.commit("a person's change", NOW - timedelta(days=2), {"docs/person.md": "x\n"})
        self.assertEqual([item["run_id"] for item in self.found()["merged"]], [run["run_id"]])

    def test_the_walk_notes_when_it_stops_at_its_cap(self) -> None:
        for index in range(3):
            self.commit(f"change {index}", NOW - timedelta(days=3 - index), {f"docs/c{index}.md": "x\n"})
        run = self.run_branch(NOW - timedelta(hours=12))
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"])
        with mock.patch.object(factory, "MAX_WALK", 2):
            found = self.found()
        self.assertTrue(any("stopped at 2 first-parent commits" in note for note in found["notes"]), found["notes"])


class PinnedDiff(_Runs):
    def test_a_diff_prefix_config_keeps_rebase_and_squash_attribution(self) -> None:
        rebased = self.run_branch(NOW - timedelta(days=6))
        self.commit("a person's change", NOW - timedelta(days=6) + timedelta(hours=1), {"docs/person.md": "x\n"})
        _git(self.ws, "cherry-pick", rebased["commits"][0], when=NOW - timedelta(days=6) + timedelta(hours=2))
        squashed = self.run_branch(NOW - timedelta(days=5), commits=2)
        _git(self.ws, "merge", "-q", "--squash", squashed["branch_name"])
        self.commit("squash a run", NOW - timedelta(days=5) + timedelta(hours=1), {})
        for key, value in (("diff.noprefix", "true"), ("diff.mnemonicPrefix", "true")):
            with self.subTest(config=key):
                _git(self.ws, "config", key, value)
                self.assertEqual({item["run_id"]: item["how"] for item in self.found()["merged"]},
                                 {rebased["run_id"]: "rebase", squashed["run_id"]: "squash"})
                _git(self.ws, "config", "--unset", key)


class BriefReverts(_Runs):
    def test_the_brief_shows_a_revert_made_this_week_of_a_change_that_landed_earlier(self) -> None:
        early = self.run_branch(NOW - timedelta(days=12))
        _git(self.ws, "merge", "-q", "--ff-only", early["branch_name"], when=NOW - timedelta(days=12))
        older = self.run_branch(NOW - timedelta(days=13))
        self.commit("a person's change", NOW - timedelta(days=12), {"docs/person.md": "x\n"})
        self.merge(older["branch_name"], NOW - timedelta(days=11))
        self.revert(older["commits"][0], NOW - timedelta(days=9))  # reverted before this week: not this week's news
        self.revert(early["commits"][0], NOW - timedelta(days=1))
        lines = factory.brief_lines(self.ws, NOW)
        self.assertIn(f"- Reverted within 14 days: 1 (run {early['run_id']})", lines)
        self.assertIn("- Loop changes merged in the last 7 days: 0", lines)


class LowerBoundCost(_Runs):
    def land(self, when: datetime, **fields: object) -> dict:
        run = self.run_branch(when)
        _git(self.ws, "merge", "-q", "--ff-only", run["branch_name"], when=when + timedelta(hours=1))
        self.run_json(run["run_id"], when, branch=run["branch_name"], delivered=True, commits=run["commits"],
                      patch_id=run["patch_id"], commit_patch_ids=run["commit_patch_ids"], **fields)
        return run

    def cost_line(self) -> str:
        lines = factory.report_lines(factory.collect(self.ws, now=NOW), {})
        return next(line for line in lines if line.startswith("- USD per merged change:"))

    def test_claude_runs_that_reported_give_an_exact_figure(self) -> None:
        self.land(NOW - timedelta(days=3), tool="claude")
        self.assertTrue(self.cost_line().startswith("- USD per merged change: 1.00 (1.00 USD over 1 runs)"))

    def test_an_unknown_cost_or_another_tool_makes_it_a_lower_bound(self) -> None:
        for fields in ({"usd_unknown": True}, {"tool": "codex"}, {}):
            with self.subTest(fields=fields):
                self.clear_runs()
                if not fields:  # an older run.json without a tool: the spec's job says codex
                    spec = self.ws / "plan" / "SCHEDULES.json"
                    spec.parent.mkdir(parents=True, exist_ok=True)
                    spec.write_text(json.dumps({"version": 1, "defaults": {"tool": "codex"},
                                                "jobs": [{"id": f"job{self.runs + 1}", "recipe": RECIPE}]}),
                                    encoding="utf-8")
                self.land(NOW - timedelta(days=3), **fields)
                line = self.cost_line()
                self.assertTrue(line.startswith("- USD per merged change: at least 1.00 (at least 1.00 USD over 1 "
                                                "runs; 1 of them with a cost not reported"), line)
                self.assertIn(f"{RECIPE} at least 1.00", line)

    def clear_runs(self) -> None:
        """Start each case with no earlier run records (the commits stay; nothing maps to them)."""
        runs = self.ws / ".loop" / "runs"
        for path in sorted(runs.glob("*/*/run.json")) if runs.exists() else []:
            path.unlink()


# ---------------------------------------------------------------------------- 4. D9 and the template


class GithubActionsNote(_Workspace):
    def test_each_enabled_github_actions_job_is_noted_and_the_check_still_passes(self) -> None:
        self.spec(_spec(_job(delivery="none"),
                        _job(id="off-in-ci", enabled=False, delivery="none", schedule="0 4 * * *"),
                        _job(id="local", host="cron", schedule="0 5 * * *")))
        code, out, _ = self.cli("check")
        self.assertEqual(code, 0, out)
        notes = [line for line in out.splitlines() if line.startswith("note:")]
        self.assertEqual(notes, [f"note: nightly-tests runs on github-actions: {schedules.GHA_HOLD}"])
        self.assertIn("the HOLD covers runs on this machine; a github-actions run keeps its evidence in its artifact, "
                      "though delivery checks still refuse it", notes[0])
        data = json.loads(self.cli("check", "--json")[1])
        self.assertTrue(data["ok"])
        self.assertEqual(data["notes"], notes)
        self.assertEqual(data["warnings"], [], "a note, not a warning")


class CorrectionsInTheReport(_Product):
    def test_the_report_lists_the_corrections_this_run_recorded(self) -> None:
        base = subprocess.run(["git", "-C", str(self.ws), "rev-parse", "HEAD"], capture_output=True, text=True,
                              check=True).stdout.strip()
        self.steps(FIX, ["loop", "test"], *COMMIT,
                   ["loop", "correct", "the parser dropped a field", "--class", "parser", "--escaped", base[:10],
                    "--source", "triage"], STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        corrections.record(self.ws, "a person's own note", "docs", run_id="")
        report = self.report()
        self.assertIn("## Corrections recorded", report)
        section = report.split("## Corrections recorded", 1)[1].split("\n## ", 1)[0]
        [line] = [line for line in section.splitlines() if line.startswith("- ")]
        self.assertIn("class parser, source triage, escaped in " + base, line)
        self.assertIn("the parser dropped a field", line)
        self.assertLess(report.index("## Corrections recorded"), report.index("## Parked for a person"))

    def test_no_section_without_corrections(self) -> None:
        self.steps(FIX, ["loop", "test"], *COMMIT, STOP)
        self.assertEqual(self.run_job(), sr.DONE, self.context())
        self.assertNotIn("## Corrections recorded", self.report())


class TemplateCorrect(unittest.TestCase):
    def test_every_job_that_reaches_a_review_stage_may_record_a_correction(self) -> None:
        spec = json.loads(schedules.TEMPLATE.read_text(encoding="utf-8"))
        stages = {recipe["intent"]: [stage.get("stage") for stage in recipe.get("stages", [])]
                  for recipe in chain_router.load(SCRIPTS.parent)["recipes"]}
        reviewed = []
        for job in spec["jobs"]:
            route = stages[job["recipe"]]
            if "review" in route[:route.index(job["stop_at"]) + 1]:
                reviewed.append(job["id"])
                self.assertIn("Bash(loop correct:*)", job.get("allow") or [], job["id"])
            for rule in job.get("allow") or []:
                self.assertEqual(sr.allow_rule_problem(rule), "", rule)
        self.assertGreaterEqual(len(reviewed), 6)


if __name__ == "__main__":
    unittest.main()
