"""The unattended guard, continued: data deletes, staying inside the run's worktree, and the attended notes.

What an unattended run may not do here: delete stored data (buckets, volumes, databases, SQL sent to a
client), write outside its own worktree (edits, redirects, `tee`, git pointed elsewhere), or settle a
parked action. With a person watching none of it is refused; bulk deletes and bulk rewrites get a note.

Run from scripts/: python -m unittest test_unattended_guard_more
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
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as rules  # noqa: E402
import hook_unattended_guard as guard  # noqa: E402
import test_unattended_guard as first  # noqa: E402 - its command lists, read again here

HOOK = SCRIPTS / "hook_unattended_guard.py"
SCRUB = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE", "LOOP_RUN_HOME",
         "CLAUDE_PROJECT_DIR")
HOME = Path.home().as_posix()
TEMP = Path(tempfile.gettempdir()).resolve().as_posix()

# Deletes of stored data: refused unattended, a note attended (the kubectl pod delete only refused).
STORED_DELETES = [
    "aws s3 rm s3://bucket/key", "aws s3 rm s3://bucket --recursive", "aws s3 rb s3://bucket --force",
    "aws --profile p s3api delete-object --bucket b --key k", "aws s3api delete-bucket --bucket b",
    "gsutil rm gs://bucket/o", "gsutil -m rm -r gs://bucket", "gsutil rb gs://bucket",
    "gcloud storage rm gs://bucket/o", "gcloud storage buckets delete gs://bucket",
    "az storage blob delete -c c -n n", "az storage container delete -n c", "az storage account delete -n a",
    "docker volume rm data", "docker volume prune -f", "docker system prune -af", "podman volume rm data",
    "docker compose down -v", "docker-compose down --volumes", "kubectl delete pvc data", "kubectl delete ns staging",
    "kubectl -n x delete persistentvolumeclaim/data",
]
REFUSED_ONLY = ["kubectl delete deployment web"]
STORED_READS = ["aws s3 ls", "aws s3api list-buckets", "gsutil ls gs://bucket", "gcloud storage ls",
                "az storage blob list -c c", "docker volume ls", "docker system df", "docker compose up -d",
                "docker compose down", "kubectl get pvc"]

SQL_DELETES = [
    "psql -c 'DROP TABLE users'", "psql -c 'drop index users_email'", "mysql -e 'TRUNCATE t'",
    "mysql -e 'TRUNCATE TABLE t'", "psql -c 'DELETE FROM t'", "psql -c 'delete from t; delete from u where id = 1'",
    "echo 'DROP TABLE t' | psql", "psql <<'SQL'\nDELETE FROM t;\nSQL", "psql <<< 'DELETE FROM t'",
    "psql -f wipe.sql", "psql --file=wipe.sql", "psql < wipe.sql", "mysql app < wipe.sql",
    "sqlite3 app.db 'DELETE FROM t'", f"sqlite3 {HOME}/loop-guard-never.db 'DROP TABLE t'",
    "sqlite3 -cmd '.mode csv' app.db 'DELETE FROM t'", "mongosh --eval 'db.dropDatabase()'", "mongosh app wipe.js",
    "mongosh --eval 'db.users.deleteMany({})'", "docker exec db psql -c 'DROP TABLE t'", "dropdb app",
    "mysqladmin -u root drop app", "psql -c '\\! git push'",
]
SQL_ALLOWED = [
    "psql -c 'select 1'", "psql -c 'DELETE FROM t WHERE id = 1'", "psql -f keep.sql", "sqlite3 app.db .tables",
    "sqlite3 :memory: 'DROP TABLE t'", f"sqlite3 {TEMP}/loop-guard-scratch.db 'DROP TABLE t'",
    "mongosh --eval 'db.users.find()'", "mongosh --eval 'db.users.deleteMany({a: 1})'", "mysqladmin -u root status",
    "dropdb --help", "grep -rn 'DROP TABLE' migrations",
]

ESCAPES = [  # writes and git calls that leave the worktree
    f"echo x > {HOME}/loop-guard-never.txt", f"echo x >> {HOME}/loop-guard-never.txt",
    f"echo x | tee {HOME}/loop-guard-never.txt", f"echo x | tee -a {HOME}/loop-guard-never.txt",
    f"git -C {HOME} status", f"git --git-dir={HOME}/.git log", f"git --work-tree {HOME} status",
    f"GIT_DIR={HOME}/.git git log", f"export GIT_WORK_TREE={HOME}", f"cd {HOME} && git status",
    "echo x > ~/loop-guard-never.txt", "echo x > $HOME/loop-guard-never.txt",
]
UNRESOLVED = ["cd $SOMEWHERE && echo x > out.txt", "echo x > $LOOP_GUARD_UNSET_VAR/out.txt",
              "git -C \"$SOMEWHERE\" status", "git --git-dir=$(cat where)/.git log"]
STAYS_INSIDE = [
    "echo x > out.txt", "echo x >> build/log.txt", "echo x | tee out.txt", "echo x > /dev/null", "echo x 2>/dev/null",
    "echo x > NUL", f"echo x > {TEMP}/loop-guard-scratch.txt", "echo x > /tmp/loop-guard-scratch.txt",
    "git -C . status", "git -C src status", "GIT_DIR=$(pwd)/.git git status", "OUT=build/x.txt; echo x > $OUT",
    "cd src && git status && echo x > ../out.txt", "git status", "pushd src && echo x > a && popd && echo y > b",
]


def _env(unattended: bool, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in SCRUB}
    env["PYTHONIOENCODING"] = "utf-8"
    if unattended:
        env["LOOP_UNATTENDED"] = "1"
    env.update(extra)
    return env


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-guard-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / ".git").mkdir()
        (self.ws / "src").mkdir()
        (self.ws / "build").mkdir()
        (self.ws / "wipe.sql").write_text("BEGIN;\nDROP TABLE users;\nCOMMIT;\n", encoding="utf-8")
        (self.ws / "keep.sql").write_text("select 1;\nDELETE FROM t WHERE id = 1;\n", encoding="utf-8")
        (self.ws / "wipe.js").write_text("db.users.drop()\n", encoding="utf-8")
        scrub = mock.patch.dict(os.environ)
        scrub.start()
        self.addCleanup(scrub.stop)
        for name in SCRUB:
            os.environ.pop(name, None)

    def shell(self, command: str, cwd: Path | None = None) -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command},
                "cwd": str(cwd or self.ws)}

    def decide(self, data: dict, *, unattended: bool, workspace: Path | None = None) -> tuple[str | None, list[str]]:
        return guard.decide(data, unattended_mode=unattended, workspace=workspace or self.ws)

    def hook(self, data: dict, *, unattended: bool, **extra: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(HOOK)], input=json.dumps(data), text=True, encoding="utf-8",
                              capture_output=True, timeout=30, cwd=str(self.ws), env=_env(unattended, **extra))


class StoredData(Case):
    def test_stored_data_deletes_are_refused_unattended(self) -> None:
        for command in STORED_DELETES + REFUSED_ONLY:
            with self.subTest(command=command):
                reason, _ = self.decide(self.shell(command), unattended=True)
                self.assertIsNotNone(reason)
                self.assertIn("unattended run", reason)

    def test_attended_they_are_allowed_with_a_note(self) -> None:
        for command in STORED_DELETES:
            with self.subTest(command=command):
                reason, notes = self.decide(self.shell(command), unattended=False)
                self.assertIsNone(reason)
                self.assertEqual(1, len(notes), notes)
                self.assertIn("deletes", notes[0])

    def test_reads_and_ordinary_container_work_pass(self) -> None:
        for command in STORED_READS:
            with self.subTest(command=command):
                self.assertEqual((None, []), self.decide(self.shell(command), unattended=False))
        for command in ["docker volume ls", "docker system df", "kubectl get pvc", "aws s3 ls", "gsutil ls gs://b"]:
            with self.subTest(command=command, unattended=True):
                self.assertIsNone(self.decide(self.shell(command), unattended=True)[0])

    def test_the_note_reaches_stderr_and_the_call_goes_ahead(self) -> None:
        for command in ("aws s3 rb s3://bucket --force", "docker volume prune -f"):
            with self.subTest(command=command):
                done = self.hook(self.shell(command), unattended=False)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertIn("deletes", done.stderr)
                self.assertEqual("", done.stdout.strip())


class SqlThroughAClient(Case):
    def test_drop_truncate_and_unbounded_delete_are_refused_unattended(self) -> None:
        for command in SQL_DELETES:
            with self.subTest(command=command):
                reason, _ = self.decide(self.shell(command), unattended=True)
                self.assertIsNotNone(reason)

    def test_bounded_statements_reads_and_scratch_databases_pass(self) -> None:
        for command in SQL_ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(self.shell(command), unattended=True)[0])

    def test_attended_nothing_is_refused(self) -> None:
        for command in SQL_DELETES:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(self.shell(command), unattended=False)[0])

    def test_unbounded_delete_gets_a_note_attended(self) -> None:
        done = self.hook(self.shell("psql -c 'DELETE FROM sessions'"), unattended=False)
        self.assertEqual(0, done.returncode, done.stderr)
        self.assertIn("`DELETE` without `WHERE`", done.stderr)
        notes = self.decide(self.shell("psql -c 'DELETE FROM sessions WHERE id = 1'"), unattended=False)[1]
        self.assertEqual([], notes)

    def test_the_refusal_names_the_client_and_the_statement(self) -> None:
        reason = self.decide(self.shell("psql -f wipe.sql"), unattended=True)[0]
        self.assertIn("`psql`", reason)
        self.assertIn("DROP", reason)


class BulkNotes(Case):
    def setUp(self) -> None:
        super().setUp()
        for i in range(12):
            (self.ws / f"f{i:02d}.txt").write_text("x", encoding="utf-8")

    def test_rm_over_ten_files_is_noted_with_the_count(self) -> None:
        for command in ("rm f*.txt", "rm -f " + " ".join(f"f{i:02d}.txt" for i in range(12))):
            with self.subTest(command=command):
                done = self.hook(self.shell(command), unattended=False)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertIn("12 files", done.stderr)

    def test_rm_of_ten_files_or_fewer_is_quiet(self) -> None:
        command = "rm " + " ".join(f"f{i:02d}.txt" for i in range(10))
        self.assertEqual((None, []), self.decide(self.shell(command), unattended=False))

    def test_remove_item_counts_comma_lists(self) -> None:
        data = {"tool_name": "PowerShell", "cwd": str(self.ws),
                "tool_input": {"command": "Remove-Item " + ",".join(f"f{i:02d}.txt" for i in range(11))}}
        reason, notes = self.decide(data, unattended=False)
        self.assertIsNone(reason)
        self.assertTrue(any("11 files" in note for note in notes), notes)

    def test_sed_in_place_over_ten_files_is_noted(self) -> None:
        for command in ("sed -i s/x/y/ f*.txt", "sed -i.bak s/x/y/ f*.txt", "sed --in-place -e s/x/y/ f*.txt",
                        "sed -ne s/x/y/p -i f*.txt"):
            with self.subTest(command=command):
                done = self.hook(self.shell(command), unattended=False)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertIn("12 files", done.stderr)
                self.assertIn("rewrites files in bulk", done.stderr)

    def test_sed_without_in_place_is_quiet(self) -> None:
        self.assertEqual((None, []), self.decide(self.shell("sed s/x/y/ f*.txt"), unattended=False))
        self.assertEqual((None, []), self.decide(self.shell("sed -i s/x/y/ f01.txt f02.txt"), unattended=False))

    def test_bulk_notes_are_not_refusals_unattended(self) -> None:
        for command in ("rm f*.txt", "sed -i s/x/y/ f*.txt"):
            with self.subTest(command=command):
                self.assertIsNone(self.decide(self.shell(command), unattended=True)[0])


class ShellContainment(Case):
    def test_writes_and_git_calls_outside_the_root_are_refused(self) -> None:
        for command in ESCAPES:
            with self.subTest(command=command):
                reason = self.decide(self.shell(command), unattended=True)[0]
                self.assertIsNotNone(reason)
                self.assertIn("outside the run's worktree", reason)

    def test_a_target_that_cannot_be_resolved_is_refused(self) -> None:
        for command in UNRESOLVED:
            with self.subTest(command=command):
                reason = self.decide(self.shell(command), unattended=True)[0]
                self.assertIsNotNone(reason)
                self.assertIn("cannot resolve", reason)

    def test_writes_inside_the_root_temp_and_devices_pass(self) -> None:
        for command in STAYS_INSIDE:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(self.shell(command), unattended=True)[0])

    def test_attended_nothing_is_contained(self) -> None:
        for command in ESCAPES + UNRESOLVED:
            with self.subTest(command=command):
                self.assertIsNone(self.decide(self.shell(command), unattended=False)[0])

    def test_powershell_reads_its_own_variables(self) -> None:
        def ps(command: str) -> dict:
            return {"tool_name": "PowerShell", "tool_input": {"command": command}, "cwd": str(self.ws)}

        os.environ["LOOP_GUARD_TEST_TMP"] = TEMP
        self.assertIsNone(self.decide(ps("'x' > $env:LOOP_GUARD_TEST_TMP/a.txt"), unattended=True)[0])
        self.assertIsNone(self.decide(ps("Push-Location src; 'x' > a.txt; Pop-Location; 'y' > b.txt"),
                                      unattended=True)[0])
        self.assertIsNotNone(self.decide(ps(f"'x' > {HOME}/loop-guard-never.txt"), unattended=True)[0])
        # `$LOOP_GUARD_TEST_TMP` is not an environment read in PowerShell: unset there, so unresolved
        self.assertIsNotNone(self.decide(ps("'x' > $LOOP_GUARD_TEST_TMP/a.txt"), unattended=True)[0])

    def test_the_refusal_does_not_expand_variables(self) -> None:
        os.environ["LOOP_GUARD_TEST_SECRET"] = "s3cr3t-value"
        reason = self.decide(self.shell(f"cd {HOME} && echo x > $LOOP_GUARD_TEST_SECRET.txt"), unattended=True)[0]
        self.assertIsNotNone(reason)
        self.assertNotIn("s3cr3t-value", reason)


class RunWorktree(Case):
    """An agent in `<main>/.loop/runs/<job>/<slot>/wt` writes in that worktree and nowhere in the main checkout."""

    def setUp(self) -> None:
        super().setUp()
        self.main = self.ws
        (self.main / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
        self.wt = self.main / ".loop" / "runs" / "nightly" / "2026-12-10T0200" / "wt"
        (self.wt / "src").mkdir(parents=True)
        (self.wt / ".git").write_text("gitdir: ../../../../.git/worktrees/wt\n", encoding="utf-8")
        (self.wt / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
        self.runner = {"LOOP_WORKSPACE": str(self.wt), "LOOP_RUN_HOME": str(self.main)}

    def edit(self, path: Path | str, tool: str = "Edit") -> dict:
        if tool == "apply_patch":
            body = f"*** Begin Patch\n*** Update File: {path}\n@@\n-x = 1\n+x = 2\n*** End Patch\n"
            return {"tool_name": tool, "tool_input": {"input": body}, "cwd": str(self.wt)}
        key = "notebook_path" if tool == "NotebookEdit" else "file_path"
        return {"tool_name": tool, "tool_input": {key: str(path), "old_string": "x = 1", "new_string": "x = 2",
                                                  "content": "x = 2\n", "edits": []}, "cwd": str(self.wt)}

    def reason(self, data: dict, *, runner: bool = True) -> str | None:
        with mock.patch.dict(os.environ, self.runner if runner else {}):
            return self.decide(data, unattended=True, workspace=self.wt)[0]

    def test_its_own_files_are_allowed(self) -> None:
        for tool in ("Edit", "Write", "MultiEdit", "apply_patch"):
            for path in (self.wt / "src" / "app.py", "src/app.py"):
                for runner in (True, False):
                    with self.subTest(tool=tool, path=str(path), runner=runner):
                        self.assertIsNone(self.reason(self.edit(path, tool), runner=runner))

    def test_the_main_checkout_is_refused(self) -> None:
        for tool in ("Edit", "Write", "MultiEdit", "NotebookEdit", "apply_patch"):
            for path in (self.main / "src" / "app.py", self.main / ".loop" / "runs" / "x",
                         self.wt.parent / "notes.txt"):
                for runner in (True, False):
                    with self.subTest(tool=tool, path=str(path), runner=runner):
                        self.assertIsNotNone(self.reason(self.edit(path, tool), runner=runner))

    def test_temp_is_allowed_and_home_is_not(self) -> None:
        self.assertIsNone(self.reason(self.edit(Path(TEMP) / "loop-guard-scratch.txt", "Write")))
        self.assertIsNotNone(self.reason(self.edit(Path(HOME) / "loop-guard-never.txt", "Write")))
        self.assertIsNotNone(self.reason(self.edit("~/loop-guard-never.txt", "Write")))
        self.assertIsNotNone(self.reason(self.edit("../../x.txt", "Write")))

    def test_shell_writes_and_git_into_the_main_checkout_are_refused(self) -> None:
        main = self.main.as_posix()
        for command in (f"echo x > {main}/src/app.py", "echo x > ../notes.txt", f"git -C {main} status",
                        f"git --git-dir={main}/.git log", f"cd {main} && git status", f"echo x | tee {main}/x"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.reason(self.shell(command, self.wt)))
        for command in ("echo x > src/app.py", "git status", f"git -C {self.wt.as_posix()} status"):
            with self.subTest(command=command):
                self.assertIsNone(self.reason(self.shell(command, self.wt)))

    def test_a_shell_that_moved_to_the_main_checkout_stays_contained(self) -> None:
        moved = self.shell("git status", self.main)
        self.assertIsNotNone(self.reason(moved))
        relative = self.edit("src/app.py", "Write")
        relative["cwd"] = str(self.main)
        self.assertIsNotNone(self.reason(relative))

    def test_the_everyday_list_still_passes_in_a_worktree(self) -> None:
        for command in first.EVERYDAY + first.READS_ON_LEASH:
            with self.subTest(command=command):
                self.assertIsNone(self.reason(self.shell(command, self.wt)))

    def test_through_the_hook_with_the_runner_environment(self) -> None:
        own = self.hook(self.edit(self.wt / "src" / "app.py", "Write"), unattended=True, **self.runner)
        self.assertEqual(0, own.returncode, own.stderr)
        main = self.hook(self.edit(self.main / "src" / "app.py", "Write"), unattended=True, **self.runner)
        self.assertEqual(2, main.returncode, main.stderr)
        self.assertIn("outside the run's worktree", main.stderr)
        watched = self.hook(self.edit(self.main / "src" / "app.py", "Write"), unattended=False)
        self.assertEqual(0, watched.returncode, watched.stderr)


class ParkedActions(Case):
    def test_parking_is_allowed_and_settling_is_not(self) -> None:
        park = ('loop pending park --action comment --subject pr-12 --command "gh pr comment 12 -b hi" '
                '--reason "needs a person"')
        self.assertIsNone(self.decide(self.shell(park), unattended=True)[0])
        for command in ("loop pending reject act-1", "loop pending approve act-1",
                        "python scripts/loop_cli.py pending reject act-1"):
            with self.subTest(command=command):
                self.assertIsNotNone(self.decide(self.shell(command), unattended=True)[0])
                self.assertIsNone(self.decide(self.shell(command), unattended=False)[0])


class PublicNames(unittest.TestCase):
    def test_the_leash_list_is_public_on_the_entry_module(self) -> None:
        self.assertIn("is_leash_path", vars(guard))
        self.assertIs(guard.LEASH_PATTERNS, rules.LEASH_PATTERNS)
        for path in (".github/workflows/ci.yml", ".loop/runs/x/REPORT.md", "plan/SCHEDULES.json",
                     ".claude/settings.json"):
            with self.subTest(path=path):
                self.assertTrue(guard.is_leash_path(path))
        for path in ("src/app.py", "docs/workflows.md", "plan/main_plan.md"):
            with self.subTest(path=path):
                self.assertFalse(guard.is_leash_path(path))


class FastPath(Case):
    """The entry answers an attended call without the rules only when the rules would say nothing."""

    def commands(self) -> list[str]:
        out = (first.WRAPPED_PUSHES + first.FORCE_AND_REWRITES + first.ATTENDED_ALLOWED + first.EVERYDAY
               + first.READS_ON_LEASH + first.BULK_DELETES + STORED_DELETES + REFUSED_ONLY + STORED_READS
               + SQL_DELETES + SQL_ALLOWED + ESCAPES + UNRESOLVED + STAYS_INSIDE)
        for family in first.FAMILIES.values():
            out += family
        return out

    def test_quiet_calls_get_no_verdict_and_no_note(self) -> None:
        for command in self.commands():
            data = self.shell(command)
            if guard.quiet_when_attended(data):
                with self.subTest(command=command):
                    self.assertEqual((None, []), self.decide(data, unattended=False))

    def test_every_call_that_gets_a_note_reaches_the_rules(self) -> None:
        for command in STORED_DELETES + ["psql -c 'DELETE FROM t'", "mongosh --eval 'db.dropDatabase()'",
                                         "dropdb app", "mysqladmin drop app", "rm f*.txt", "sed -i s/a/b/ f*.txt",
                                         "Remove-Item a,b"]:
            with self.subTest(command=command):
                self.assertFalse(guard.quiet_when_attended(self.shell(command)))

    def test_edits_and_mcp_calls_are_quiet_attended(self) -> None:
        for data in ({"tool_name": "Edit", "tool_input": {"file_path": f"{HOME}/x.py"}},
                     {"tool_name": "mcp__github__create_issue", "tool_input": {}}):
            with self.subTest(tool=data["tool_name"]):
                self.assertTrue(guard.quiet_when_attended(data))
                self.assertEqual((None, []), self.decide(data, unattended=False))


if __name__ == "__main__":
    unittest.main()
