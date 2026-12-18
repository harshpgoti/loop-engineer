"""workspace_profile.py: the app's own read list sized, the disk counted without opening a file or entering a link."""

from __future__ import annotations

import builtins
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import memory_paths  # noqa: E402
import workspace_profile as wp  # noqa: E402

MARKER = "what-the-file-says"

# Another version of the app: its own file names, and a helper whose name this checkout also has.
OTHER_APP = '''
from degraded import LISTED

def bootstrap_tiers(workspace, command=None):
    if command:
        return [workspace / "HANDOFF.md"], [(workspace / "plan" / "entry.md", "the active task")]
    return [workspace / name for name in LISTED], []
'''


def link(target: Path, at: Path) -> bool:
    """A junction on Windows (no privilege needed), a symlink elsewhere; False where neither can be made."""
    try:
        if os.name == "nt":
            import _winapi

            _winapi.CreateJunction(str(target), str(at))
        else:
            at.symlink_to(target, target_is_directory=True)
    except (ImportError, OSError):
        return False
    return True


class WorkspaceProfile(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.ws = self.tmp / "ws"
        self.ws.mkdir()

    def put(self, rel: str, size: int) -> Path:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text((MARKER + " ").ljust(size, "x")[:size], encoding="utf-8", newline="\n")
        return path

    def plan(self) -> None:
        for rel, size in (("plan/main_plan.md", 401), ("HANDOFF.md", 4000), ("CONTEXT.md", 8), ("DOUBTS.md", 1000),
                          ("TASKS.yml", 2000), ("plan/SESSION_MANIFEST.md", 40)):
            self.put(rel, size)

    def other_app(self) -> Path:
        scripts = self.tmp / "other" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "memory_paths.py").write_text(OTHER_APP, encoding="utf-8")
        (scripts / "degraded.py").write_text("LISTED = ['HANDOFF.md', 'CONTEXT.md']\n", encoding="utf-8")
        return scripts.parent

    def run_main(self, *argv: str) -> tuple[int, str, str]:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = wp.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_tokens_are_bytes_over_four_rounded_up(self):
        self.assertEqual([0, 1, 1, 2], [wp.tokens(size) for size in (0, 1, 4, 5)])

    def test_the_lists_are_the_apps_own_in_its_order(self):
        self.plan()
        data = wp.profile(self.ws)
        for part, command in (("session_start", None), ("build", wp.BUILD)):
            core, later = memory_paths.bootstrap_tiers(self.ws, command)
            self.assertEqual([p.relative_to(self.ws).as_posix() for p in core], [r["file"] for r in data[part]["core"]])
            self.assertEqual([p.relative_to(self.ws).as_posix() for p, _ in later],
                             [r["file"] for r in data[part]["on_demand"]])

    def test_core_and_on_demand_are_summed_apart(self):
        self.plan()
        found = wp.profile(self.ws, self.other_app())
        self.assertEqual((1002, 0, 1002), tuple(found["session_start"][k] for k in
                                                ("core_tokens", "on_demand_tokens", "total_tokens")))
        self.put("plan/entry.md", 10)
        build = wp.profile(self.ws, self.tmp / "other")["build"]
        self.assertEqual((1000, 3, 1003), (build["core_tokens"], build["on_demand_tokens"], build["total_tokens"]))
        self.assertEqual([{"file": "plan/entry.md", "bytes": 10, "tokens": 3, "when": "the active task"}],
                         build["on_demand"])

    def test_another_checkouts_modules_stay_out_of_this_process_and_it_is_not_written_to(self):
        self.plan()
        app = self.other_app()
        loaded = sys.modules["memory_paths"]
        wp.profile(self.ws, app)
        self.assertIs(loaded, sys.modules["memory_paths"])
        self.assertEqual(["degraded.py", "memory_paths.py"], sorted(p.name for p in (app / "scripts").iterdir()))

    def test_a_folder_that_is_no_app_or_fails_to_import_is_an_error_not_an_empty_list(self):
        self.plan()
        code, out, err = self.run_main("--workspace", str(self.ws), "--app", str(self.tmp))
        self.assertEqual((2, ""), (code, out))
        self.assertIn("not a Loop checkout", err)
        (self.other_app() / "scripts" / "degraded.py").unlink()
        code, _, err = self.run_main("--workspace", str(self.ws), "--app", str(self.tmp / "other"))
        self.assertEqual(2, code)
        self.assertIn("degraded", err)

    def test_a_missing_workspace_is_an_error(self):
        code, _, err = self.run_main("--workspace", str(self.tmp / "nowhere"))
        self.assertEqual(2, code)
        self.assertIn("no such workspace", err)

    def test_a_workspace_no_session_ran_in_is_said_to_be_one(self):
        self.plan()
        self.assertEqual([], wp.profile(self.ws)["notes"])
        (self.ws / wp.MANIFEST).unlink()
        self.assertIn(wp.MANIFEST, wp.profile(self.ws)["notes"][0])
        self.assertIn("no session start has run here", self.run_main("--workspace", str(self.ws))[1])

    def test_disk_is_counted_per_top_level_folder_and_per_child_of_loop(self):
        self.put("README.md", 5)
        self.put("shop/a/b/deep.py", 7)
        self.put("shop/orders.py", 3)
        for number in range(12):
            self.put(f".loop/build-{number:02d}/node_modules/p/index.js", 100 + number)
        self.put(".loop/session.json", 1)
        found = wp.disk(self.ws)
        self.assertEqual({".loop": (13, 1267), "shop": (2, 10), wp.ROOT_FILES: (1, 5)},
                         {r["name"]: (r["files"], r["bytes"]) for r in found["folders"]})
        self.assertEqual((16, 1282, 13), (found["files"], found["bytes"], found["loop_children"]))
        self.assertEqual([f"build-{n:02d}" for n in range(11, 1, -1)], [r["name"] for r in found["loop_largest"]])

    def test_a_link_is_counted_and_never_entered(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "big.bin").write_bytes(b"x" * 999)
        self.put(".loop/run/log.txt", 2)
        self.put("shop/orders.py", 3)
        if not all(link(outside, self.ws / rel) for rel in ("vendor", "shop/linked", ".loop/run/linked")):
            self.skipTest("no link can be made here")
        found = wp.disk(self.ws)
        self.assertEqual((2, 5, 3), (found["files"], found["bytes"], found["links"]))
        self.assertNotIn("vendor", [r["name"] for r in found["folders"]])

    def test_the_disk_part_opens_no_file_and_follows_a_deep_tree(self):
        try:
            self.put("/".join([".loop"] + ["node_modules"] * 25 + ["index.js"]), 9)
        except OSError:
            self.skipTest("paths over 260 characters are off here")
        with mock.patch.object(builtins, "open", side_effect=AssertionError("opened a file")), \
                mock.patch.object(os, "open", side_effect=AssertionError("opened a file")):
            found = wp.disk(self.ws)
        self.assertEqual((1, 9, 0), (found["files"], found["bytes"], found["unreadable"]))

    @unittest.skipUnless(os.name == "nt", "a Windows path form")
    def test_the_walk_uses_the_form_that_reaches_long_paths(self):
        self.assertEqual("\\\\?\\" + str(self.ws), wp._extended(self.ws))
        self.assertEqual("\\\\server\\share", wp._extended(Path("//server/share/")).rstrip("\\"))

    def test_it_changes_nothing_and_never_shows_what_a_file_says(self):
        self.plan()
        self.put(".loop/session.json", 60)
        before = {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.ws.rglob("*")}
        saved = self.tmp / "out" / "profile.json"
        code, text, _ = self.run_main("--workspace", str(self.ws), "--out", str(saved))
        _, as_json, _ = self.run_main("--workspace", str(self.ws), "--json")
        self.assertEqual(0, code)
        self.assertEqual(before, {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in self.ws.rglob("*")})
        self.assertEqual(json.loads(as_json), json.loads(saved.read_text(encoding="utf-8")))
        self.assertNotIn(MARKER, text + as_json)
        self.assertIn("| HANDOFF.md | core | 4,000 | 1,000 |", text)

    def test_compare_shows_the_totals_and_each_core_file(self):
        self.plan()
        app = self.other_app()
        paths = []
        for size in (4000, 400):
            self.put("HANDOFF.md", size)
            paths.append(self.tmp / f"{size}.json")
            self.run_main("--workspace", str(self.ws), "--app", str(app), "--out", str(paths[-1]))
        code, out, _ = self.run_main("--compare", *map(str, paths))
        self.assertEqual(0, code)
        self.assertIn("| session start: core tokens | 1,002 | 102 | -90% |", out)
        self.assertIn("| core tokens: HANDOFF.md | 1,000 | 100 | -90% |", out)
        self.assertIn("| files in .loop | 0 | 0 | n/a |", out)


class SampleWorkspace(unittest.TestCase):
    """The benchmark's bloated workspace still holds what it says, before anyone pays for a run in it."""

    @classmethod
    def setUpClass(cls) -> None:
        sys.path.insert(0, str(wp.ROOT / "benchmarks"))
        cls.addClassCleanup(sys.path.remove, str(wp.ROOT / "benchmarks"))
        import run_token_bench
        import sample_workspace

        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)  # git's own files are read-only on Windows
        cls.addClassCleanup(tmp.cleanup)
        cls.sample, cls.request = sample_workspace, run_token_bench.REQUEST
        cls.ws = Path(tmp.name).resolve()
        run_token_bench.build_workspace(cls.ws)
        sample_workspace.build(cls.ws)

    def test_every_entry_is_one_the_app_reads(self):
        import doubts
        import evidence_review
        from task_context import active_task, parse_tasks

        found = parse_tasks(self.ws)
        self.assertEqual((self.sample.TASKS + 1, self.sample.BUG), (len(found), active_task(found)["id"]))
        self.assertEqual(self.sample.DOUBTS, len(doubts.parse(self.ws)))
        self.assertEqual([], doubts.blocking_doubts(self.ws, scope="orders"))
        checked = [entry["checked"] for entry in evidence_review.parse(self.ws)]
        limit = (date.today() - timedelta(days=60)).isoformat()
        self.assertEqual((self.sample.EVIDENCE, [], {True, False}),
                         (len(checked), [c for c in checked if not c], {c < limit for c in checked}))

    def test_the_benchmark_request_starts_the_fix_bug_chain_on_the_planted_task(self):
        import chain_router

        chain = chain_router.session_chain(self.ws, text=self.request, command="/loop-engine")["chain"]
        self.assertEqual(("fix-bug", "plan", [self.sample.BUG]), (chain["intent"], chain["mode"], chain["focus_tasks"]))
        stages = chain_router.status(self.ws, chain)["stages"]
        self.assertEqual(["diagnose", "test", "review"],
                         [s["stage"] for s in stages if s["state"] in ("current", "pending")])

    def test_the_same_day_gives_the_same_text(self):
        for make in (self.sample.handoff, self.sample.decisions, self.sample.tasks, self.sample.doubts):
            self.assertEqual(make(date(2026, 1, 2)), make(date(2026, 1, 2)))
            self.assertNotEqual(make(date(2026, 1, 2)), make(date(2026, 1, 3)))


if __name__ == "__main__":
    unittest.main()
