"""A task's worktree: made at the product's home, written on the task, removed when the task is finished.

Real git, in a temporary product folder. Nothing here touches a repository outside it.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import loop_write as lw  # noqa: E402
import task_file as tf  # noqa: E402
import upkeep  # noqa: E402
import worktrees as wt  # noqa: E402

RECORD = tf.header() + """  - id: TASK-001
    title: Discount applies to the invoice total
    status: in_progress
    acceptance:
      - the total shows the discount
  - id: TASK-002
    title: Export the invoice
    status: todo
    acceptance:
      - a PDF is written
"""


def git(cwd: Path, *args: str) -> str:
    done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                           *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace", check=False)
    if done.returncode:
        raise AssertionError(f"git {' '.join(args)}: {done.stderr}")
    return done.stdout.strip()


class Product(unittest.TestCase):
    """A product folder that is a git repository, with its workspace in `.loop-engineer/`."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="loop-worktrees-")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "product"
        self.ws = self.home / ".loop-engineer"
        (self.ws / "plan").mkdir(parents=True)
        (self.ws / "plan" / "main_plan.md").write_text("# Plan\n", encoding="utf-8")
        (self.ws / tf.OPEN_FILE).write_text(RECORD, encoding="utf-8")
        (self.home / "app.py").write_text("print('hi')\n", encoding="utf-8")
        (self.home / ".gitignore").write_text(".loop-engineer/\nnode_modules/\n.env\n", encoding="utf-8")
        git(self.home, "init", "-q", "-b", "main")
        git(self.home, "add", "--", "app.py", ".gitignore")
        git(self.home, "commit", "-q", "-m", "first")
        env = mock.patch.dict(os.environ, {"LOOP_AUTO_UPDATE": "off"})
        env.start()
        self.addCleanup(env.stop)
        for key in ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_WORKSPACE"):
            os.environ.pop(key, None)

    def task(self, ident: str) -> str:
        return next(b.text for b in lw.read(self.ws / tf.OPEN_FILE) if b.id == ident)

    def tree(self, ident: str = "TASK-001") -> Path:
        return self.home / ".worktrees" / ident

    def finish(self, ident: str = "TASK-001") -> None:
        path = self.ws / tf.OPEN_FILE
        text = path.read_text(encoding="utf-8")
        lead, _, rest = text.partition(f"  - id: {ident}\n")
        path.write_text(lead + f"  - id: {ident}\n" + rest.replace("status: in_progress", "status: done", 1),
                        encoding="utf-8")


class Adding(Product):
    def test_the_worktree_is_at_the_product_home_and_written_on_the_task(self) -> None:
        made = wt.add(self.ws, "TASK-001")
        self.assertEqual((self.tree(), "loop/task-001", True), (made["path"], made["branch"], made["made"]))
        self.assertTrue((self.tree() / "app.py").is_file())
        self.assertEqual("loop/task-001", git(self.tree(), "branch", "--show-current"))
        self.assertIn("    worktree: .worktrees/TASK-001\n", self.task("TASK-001"))
        self.assertIn("    branch: loop/task-001\n", self.task("TASK-001"))
        self.assertFalse((self.ws / ".loop").exists(), "nothing is made in the workspace's own state folder")
        self.assertEqual("", git(self.home, "status", "--porcelain"), "the folder is kept out of the product's status")

    def test_a_task_that_has_one_gets_the_one_it_has(self) -> None:
        wt.add(self.ws, "TASK-001")
        again = wt.add(self.ws, "task-001")
        self.assertEqual((self.tree(), False), (again["path"], again["made"]))
        self.assertEqual(1, self.task("TASK-001").count("worktree:"))

    def test_a_named_branch_and_base(self) -> None:
        git(self.home, "branch", "release")
        made = wt.add(self.ws, "TASK-002", branch="fix/export", base="release")
        self.assertEqual("fix/export", git(made["path"], "branch", "--show-current"))

    def test_what_cannot_get_one(self) -> None:
        self.finish()
        (self.home / ".worktrees").mkdir()
        (self.home / ".worktrees" / "TASK-002").mkdir()
        for ident, said in (("TASK-009", "not an open task"), ("TASK-001", "finished task"),
                            ("TASK-002", "already there"), ("../x", "not a task id")):
            with self.subTest(ident=ident), self.assertRaisesRegex(wt.WorktreeError, said):
                wt.add(self.ws, ident)

    def test_an_unattended_run_makes_none(self) -> None:
        with mock.patch("unattended.is_unattended", return_value=True), \
                self.assertRaisesRegex(wt.WorktreeError, "unattended"):
            wt.add(self.ws, "TASK-001")
        self.assertFalse(self.tree().exists())

    def test_a_folder_that_is_no_repository_gets_none(self) -> None:
        other = self.home.parent / "plain"
        (other / ".loop-engineer").mkdir(parents=True)
        (other / ".loop-engineer" / tf.OPEN_FILE).write_text(RECORD, encoding="utf-8")
        with mock.patch.object(wt, "_git", side_effect=lambda cwd, *a, **k: (1, "not a repository")), \
                self.assertRaisesRegex(wt.WorktreeError, "not in a git repository"):
            wt.add(other / ".loop-engineer", "TASK-001")

    def test_the_command_line(self) -> None:
        import contextlib
        import io

        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            self.assertEqual(0, wt.main(["--workspace", str(self.ws), "add", "TASK-001"]))
            self.assertEqual(0, wt.main(["--workspace", str(self.ws), "list"]))
            self.assertEqual(1, wt.main(["--workspace", str(self.ws), "add", "TASK-404"]))
            self.assertEqual(0, wt.main(["--workspace", str(self.ws), "remove", "TASK-001"]))
        said = out.getvalue()
        self.assertIn("TASK-001 (in_progress): .worktrees/TASK-001 on loop/task-001", said)
        self.assertIn("refused: TASK-404 is not an open task here", said)
        self.assertIn("TASK-001: worktree removed; its branch loop/task-001 stays", said)


class Removing(Product):
    def setUp(self) -> None:
        super().setUp()
        wt.add(self.ws, "TASK-001")

    def test_a_clean_worktree_whose_work_is_merged_goes_and_its_branch_stays(self) -> None:
        (self.tree() / "app.py").write_text("print('done')\n", encoding="utf-8")
        git(self.tree(), "commit", "-q", "-am", "work")
        with self.assertRaisesRegex(wt.WorktreeError, r"is kept: its branch loop/task-001 has 1 commit\(s\) no other branch has"):
            wt.remove(self.ws, "TASK-001")
        self.assertTrue(self.tree().is_dir(), "commits nobody merged or pushed keep the worktree")
        git(self.home, "merge", "-q", "--no-ff", "-m", "merge", "loop/task-001")
        self.assertIn("worktree removed", wt.remove(self.ws, "TASK-001"))
        self.assertFalse(self.tree().exists())
        self.assertIn("loop/task-001", git(self.home, "branch", "--list", "loop/task-001"))
        self.assertNotIn("worktree:", self.task("TASK-001"))

    def test_work_another_branch_or_a_squash_already_has_does_not_keep_it(self) -> None:
        (self.tree() / "app.py").write_text("print('done')\n", encoding="utf-8")
        git(self.tree(), "commit", "-q", "-am", "work")
        git(self.home, "branch", "release", "loop/task-001")
        self.assertIn("worktree removed", wt.remove(self.ws, "TASK-001"), "another branch holds the commits")
        wt.add(self.ws, "TASK-002")
        (self.tree("TASK-002") / "new.py").write_text("x = 1\n", encoding="utf-8")
        git(self.tree("TASK-002"), "add", "--", "new.py")
        git(self.tree("TASK-002"), "commit", "-q", "-m", "more")
        git(self.home, "merge", "-q", "--squash", "loop/task-002")
        git(self.home, "commit", "-q", "-m", "squashed")
        self.assertIn("worktree removed", wt.remove(self.ws, "TASK-002"), "squashed into the product's checkout")

    def test_a_task_removes_only_the_folder_named_after_it(self) -> None:
        with self.assertRaisesRegex(lw.WriteError, "is written by `loop worktree add"):
            lw.write_entries(self.ws, "tasks", [{"title": "Other", "acceptance": ["a"], "worktree": ".worktrees/TASK-001"}])
        for named in (".worktrees/TASK-001", ".worktrees/task-001", ".worktrees/TASK-001."):
            # Written into the file by hand, on a task that is then dropped: a session start would clean up after it.
            lw.set_fields(self.ws / tf.OPEN_FILE, "TASK-002", {"status": "cancelled", "worktree": tf.quote(named)})
            with self.subTest(named=named):
                with self.assertRaises(wt.WorktreeError):
                    wt.remove(self.ws, "TASK-002")
                upkeep.run(self.ws, today=date(2026, 12, 18))
                self.assertTrue((self.tree() / "app.py").is_file(), "the task that is still open keeps its folder")

    def test_work_nobody_saved_keeps_it(self) -> None:
        cases = (("app.py", "print('edited')\n", "changes nobody committed"), ("new.py", "x = 1\n", "changes nobody committed"),
                 (".env", "KEY=1\n", "may not be made again"))
        for name, text, why in cases:
            with self.subTest(name=name):
                path = self.tree() / name
                before = path.read_bytes() if path.exists() else None
                path.write_text(text, encoding="utf-8")
                with self.assertRaisesRegex(wt.WorktreeError, why):
                    wt.remove(self.ws, "TASK-001")
                self.assertTrue(path.is_file())
                self.assertIn("worktree: .worktrees/TASK-001", self.task("TASK-001"))
                path.unlink() if before is None else path.write_bytes(before)

    def test_what_a_tool_rebuilds_does_not_keep_it(self) -> None:
        (self.tree() / "node_modules" / "left-pad").mkdir(parents=True)
        (self.tree() / "node_modules" / "left-pad" / "index.js").write_text("x\n", encoding="utf-8")
        self.assertIn("worktree removed", wt.remove(self.ws, "TASK-001"))

    def test_a_detached_checkout_is_kept(self) -> None:
        git(self.tree(), "checkout", "-q", "--detach")
        with self.assertRaisesRegex(wt.WorktreeError, "on no branch"):
            wt.remove(self.ws, "TASK-001")

    def test_a_line_that_names_another_folder_removes_nothing(self) -> None:
        victim = self.home / "keep"
        victim.mkdir()
        (victim / "notes.md").write_text("mine\n", encoding="utf-8")
        for named in ("keep", "../product/keep", str(victim), ".worktrees/../keep", ".worktrees/TASK-001/sub"):
            with self.subTest(named=named):
                lw.set_fields(self.ws / tf.OPEN_FILE, "TASK-002", {"worktree": tf.quote(named)})
                with self.assertRaisesRegex(wt.WorktreeError, "not a folder inside"):
                    wt.remove(self.ws, "TASK-002")
                self.assertTrue((victim / "notes.md").is_file())

    def test_a_folder_that_is_not_a_worktree_of_this_product_is_left(self) -> None:
        fake = self.home / ".worktrees" / "TASK-002"
        fake.mkdir()
        (fake / "data.txt").write_text("keep\n", encoding="utf-8")
        lw.set_fields(self.ws / tf.OPEN_FILE, "TASK-002", {"worktree": ".worktrees/TASK-002"})
        with self.assertRaisesRegex(wt.WorktreeError, "not a worktree of a repository here"):
            wt.remove(self.ws, "TASK-002")
        self.assertTrue((fake / "data.txt").is_file())


class Closing(Product):
    """A session start cleans up after a finished task: by code, and never past unsaved work."""

    def setUp(self) -> None:
        super().setUp()
        wt.add(self.ws, "TASK-001")

    def test_a_finished_task_loses_its_worktree_and_moves_to_the_archive(self) -> None:
        self.finish()
        said = upkeep.run(self.ws, today=date(2026, 12, 18))
        self.assertIn("1 finished entries moved to TASKS_ARCHIVE.yml", said)
        self.assertIn("1 worktrees of finished tasks removed", said)
        self.assertFalse(self.tree().exists())
        self.assertNotIn("TASK-001", (self.ws / tf.OPEN_FILE).read_text(encoding="utf-8"))
        self.assertIn("- id: TASK-001", (self.ws / tf.ARCHIVE_FILE).read_text(encoding="utf-8"))
        self.assertEqual("", upkeep.run(self.ws, today=date(2026, 12, 18)), "a second run has nothing to do or say")

    def test_a_finished_task_with_unsaved_work_stays_where_it_is(self) -> None:
        self.finish()
        (self.tree() / "new.py").write_text("x = 1\n", encoding="utf-8")
        said = upkeep.run(self.ws, today=date(2026, 12, 18))
        self.assertIn("LOOK AT:", said)
        self.assertIn("changes nobody committed", said)
        self.assertTrue((self.tree() / "new.py").is_file())
        self.assertIn("worktree: .worktrees/TASK-001", self.task("TASK-001"), "the task still says where its work is")
        self.assertFalse((self.ws / tf.ARCHIVE_FILE).exists())

    def test_an_open_task_keeps_its_worktree(self) -> None:
        self.assertEqual("", upkeep.run(self.ws, today=date(2026, 12, 18)))
        self.assertTrue(self.tree().is_dir())


class Proving(Product):
    """`loop test` runs on the product's checkout. A task worked in its own worktree is not proved by a run that
    did not have its work."""

    def setUp(self) -> None:
        super().setUp()
        import json

        (self.ws / ".loop").mkdir()
        command = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps({"test": {"command": command, "cwd": ".."}}), encoding="utf-8")
        wt.add(self.ws, "TASK-001")

    def done(self, **how) -> dict:
        import verification

        verification.run_tests(self.ws, task="TASK-001", echo=False)
        return verification.mark_done(self.ws, "TASK-001", **how)

    def refused(self) -> str:
        import verification

        with self.assertRaises(verification.VerificationError) as caught:
            self.done()
        self.assertIn("status: in_progress", self.task("TASK-001"))
        return str(caught.exception)

    def work(self, text: str = "print('done')\n", commit: bool = True) -> None:
        (self.tree() / "app.py").write_text(text, encoding="utf-8")
        if commit:
            git(self.tree(), "commit", "-q", "-am", "work")

    def test_work_only_in_the_worktree_is_not_proved_by_a_run_without_it(self) -> None:
        self.work()
        said = self.refused()
        for part in ("TASK-001 cannot be marked done", "apart from the checkout the tests run on", "1 commit(s)",
                     "`loop test` ran without that work"):
            self.assertIn(part, said)
        self.work("print('more')\n", commit=False)
        self.assertIn("has changes nobody committed", self.refused())

    def test_taking_the_folder_away_does_not_prove_the_task(self) -> None:
        self.work()
        with self.assertRaises(wt.WorktreeError):
            wt.remove(self.ws, "TASK-001")
        git(self.home, "worktree", "remove", str(self.tree()))  # by hand, past the command
        self.assertFalse(self.tree().exists())
        self.assertIn("its branch loop/task-001 has 1 commit(s)", self.refused(), "the work is still on its branch alone")
        git(self.home, "merge", "-q", "--no-ff", "-m", "merge", "loop/task-001")
        self.assertTrue(self.done()["verified"])

    def test_a_worktree_with_nothing_in_it_changes_nothing(self) -> None:
        self.assertTrue(self.done()["verified"])
        self.assertIn("status: done", self.task("TASK-001"))

    def test_merged_work_is_proved(self) -> None:
        self.work()
        git(self.home, "merge", "-q", "--no-ff", "-m", "merge", "loop/task-001")
        self.assertTrue(self.done()["verified"])

    def test_squashed_work_is_proved(self) -> None:
        self.work()
        git(self.home, "merge", "-q", "--squash", "loop/task-001")
        git(self.home, "commit", "-q", "-m", "squashed")
        self.assertTrue(self.done()["verified"])
        self.assertIn("passed | source", self.task("TASK-001"))

    def test_a_waiver_says_it_was_not_proved(self) -> None:
        self.work()
        result = self.done(waiver="the fix ships from its branch")
        self.assertFalse(result["verified"])
        self.assertIn("waived - the fix ships from its branch", self.task("TASK-001"))
        self.assertNotIn("passed | source", self.task("TASK-001"))

    def test_an_unattended_run_cleans_nothing(self) -> None:
        self.finish()
        with mock.patch("unattended.is_unattended", return_value=True):
            self.assertEqual("", upkeep.run(self.ws, today=date(2026, 12, 18)))
        self.assertTrue(self.tree().is_dir())
        self.assertIn("TASK-001", (self.ws / tf.OPEN_FILE).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
