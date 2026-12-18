"""The /loop-engine work chain wired into the session: start, manifest, meta, trace, end, CLI.

Same shape as TestWorkspaceHygiene in test_workspace_layout.py: real session_start and
session_end calls against temporary workspaces - an empty folder, a folder with one
source file, and a copy of the starter template (uninitialized plan, TASKS.yml) plus a
source file. The auto-updater is off, the Loop home is a temporary folder, and no test
reads or writes the real `.loop-engineer/` or the user's home.

Routing itself (which recipe, which stages) is test_chain_router.py's job. These tests
hold the seams: where the `## Chain` block lands, when a plan is bootstrapped, what
session.json keeps across sessions, what closeout reports, and that `loop skills chain`
and `loop verify stage` reach the router.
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
from typing import Any
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = Path("plan") / "SESSION_MANIFEST.md"
BUG = "fix: checkout returns 500"
IDEA = "a marketplace for local tutors with escrow payments"
GIBBERISH = "asdf qwerty"
# Variables the session or the router read from the environment, restored after each test.
ENV_KEYS = ("LOOP_AUTO_UPDATE", "LOOP_ENGINEER_HOME", "LOOP_WORKSPACE", "LOOP_REVIEW_PROVIDER", "LOOP_REVIEW_COMMAND")


def _snapshot(folder: Path) -> dict[str, tuple[int, int]]:
    """Every path under the folder with its size and mtime: any write shows up as a difference."""
    return {p.relative_to(folder).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in sorted(folder.rglob("*"))}


class _ChainSessionCase(unittest.TestCase):
    """Temp workspaces, auto-update off, a temporary Loop home, degraded notes isolated."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="chain-session-")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        # A developer's loop.local.yml at the repo root must not configure a reviewer here.
        config = mock.patch("providers.load", return_value=({}, ""))
        config.start()
        self.addCleanup(config.stop)
        import degraded

        saved = list(degraded._NOTES)
        degraded.clear()

        def restore() -> None:
            degraded._NOTES[:] = saved

        self.addCleanup(restore)
        # Last, so a setUp that fails earlier leaves the environment as it found it.
        self._env = {key: os.environ.get(key) for key in ENV_KEYS}
        os.environ["LOOP_AUTO_UPDATE"] = "off"
        os.environ["LOOP_ENGINEER_HOME"] = str(self.base / "loop-home")
        for key in ("LOOP_WORKSPACE", "LOOP_REVIEW_PROVIDER", "LOOP_REVIEW_COMMAND"):
            os.environ.pop(key, None)

    def tearDown(self) -> None:
        for key, value in self._env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def workspace(self, kind: str) -> Path:
        """empty, src (one source file), or planned (starter copy: uninitialized plan, TASKS.yml, one source file)."""
        ws = self.base / f"{kind}-{len(list(self.base.glob(kind + '-*')))}"
        if kind == "planned":
            shutil.copytree(ROOT / "templates" / "starter", ws)
        else:
            ws.mkdir()
        if kind in ("src", "planned"):
            (ws / "src").mkdir()
            (ws / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")
        return ws

    def start(self, ws: Path, text: str, command: str = "/loop-engine") -> str:
        from session_lifecycle import session_start

        result = session_start(ws, command=command, tool="test", text=text, skip_recall=True)
        self.assertNotIn("refused", result)
        return self.page(ws, result)

    def page(self, ws: Path, result: dict[str, Any]) -> str:
        """The manifest of a started session: the page it prints, or the file a workspace from before the one
        record keeps."""
        return result.get("page") or (ws / MANIFEST).read_text(encoding="utf-8")

    def meta(self, ws: Path) -> dict[str, Any]:
        from session_lifecycle import read_meta

        return read_meta(ws)

    def start_span(self, ws: Path) -> dict[str, Any]:
        import trace_log

        return trace_log.read(ws, "loop.session.start")[-1]["attributes"]

    def ended(self, ws: Path) -> dict[str, Any]:
        import event_store

        return event_store.read(ws, "session.ended")[-1]["payload"]

    def notes(self) -> list[dict]:
        import degraded

        return degraded.notes()

    def heading_at(self, manifest: str, heading: str) -> int:
        """Line index of a manifest heading, asserting it is there at all."""
        lines = manifest.splitlines()
        self.assertIn(heading, lines)
        return lines.index(heading)


class LeanSessions(_ChainSessionCase):
    def test_routine_skill_keeps_memory_and_two_runtime_files_and_no_manifest_file(self):
        from session_lifecycle import session_end
        import trace_log

        ws = self.workspace("src")
        first = self.start(ws, BUG)
        self.assertIn("CHAIN: fix-bug", first)
        session_end(ws, command="/loop-engine", summary="Examined checkout")
        self.assertEqual({Path("memories/MEMORY.md")},
                         {p.relative_to(ws) for p in ws.rglob("*.md")}, "the manifest is printed, not kept")
        self.assertEqual({"session.json", "events.jsonl"},
                         {p.name for p in (ws / ".loop").iterdir()})
        self.assertIn("loop.session.end", trace_log.summary(ws)["spans"])
        self.assertIn("Examined checkout", self.start(ws, "continue"))

    def test_identical_start_leaves_manifest_untouched(self):
        ws = self.workspace("empty")
        (ws / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")  # a workspace from before the one record
        first = self.start(ws, "", "/ask-loop")
        path = ws / MANIFEST
        os.utime(path, (1000000000, 1000000000))
        before = path.stat().st_mtime_ns
        self.assertEqual(first, self.start(ws, "", "/ask-loop"))
        self.assertEqual(before, path.stat().st_mtime_ns)

    def test_shape_marker_retires_only_after_version_is_saved(self):
        from records import SHAPE_MARKER, SHAPE_VERSION
        ws = self.workspace("src")
        marker = ws / SHAPE_MARKER
        marker.parent.mkdir()
        payload = {"version": SHAPE_VERSION, "on": "2026-05-01"}
        marker.write_text(json.dumps(payload), encoding="utf-8")
        self.start(ws, BUG)
        self.assertFalse(marker.exists())
        self.assertEqual(SHAPE_VERSION, self.meta(ws)["record_shape"])
        for other in (dict(payload, notes="keep"), dict(payload, version=SHAPE_VERSION + 1)):
            marker.write_text(json.dumps(other), encoding="utf-8")
            self.start(ws, BUG)
            self.assertEqual(other, json.loads(marker.read_bytes()))

    def test_recall_only_points_to_matches_and_avoids_repeating_last_summary(self):
        from session_lifecycle import session_end, session_start
        ws = self.workspace("src")
        self.start(ws, BUG)
        session_end(ws, summary="Checkout supports vouchers")
        self.start(ws, BUG)
        session_end(ws, summary="Search indexes tags")
        for query, show_match in (("vouchers", True), ("unrelated", False), ("indexes", False)):
            manifest = self.page(ws, session_start(ws, command="/ask-loop", text=query))
            self.assertEqual(show_match, "## Recall" in manifest)
            self.assertNotIn("Session ended", manifest)
            self.assertNotIn("Ended `None`", manifest)
            self.assertEqual(1, manifest.count("Search indexes tags"))
            self.assertNotIn("## Language", manifest)

    def test_long_summaries_have_distinct_lookup_links_even_when_prefixes_match(self):
        from session_lifecycle import session_end, session_start
        ws = self.workspace("src")
        ids = []
        for suffix in ("vendors", "clients"):
            self.start(ws, BUG)
            session_end(ws, summary="Checkout " * 60 + suffix)
            ids.append(self.meta(ws)["last_session_id"])
        manifest = self.page(ws, session_start(ws, command="/ask-loop", text="checkout"))
        self.assertNotEqual(*ids)
        for event_id in ids:
            self.assertEqual(1, manifest.count(f"loop session --id {event_id}"))

    def test_build_slice_only_for_builds_and_current_before_skill_selection(self):
        ws = self.workspace("src")
        tasks = ws / "TASKS.yml"
        tasks.write_text("tasks:\n  - id: TASK-001\n    title: Create a database migration\n", encoding="utf-8")
        context = ws / "plan" / "BUILD_CONTEXT.md"
        self.start(ws, "", "/ask-loop")
        self.assertFalse(context.exists())
        self.assertIn("data-engineering", self.start(ws, "", "/develop-product"))
        os.utime(context, (1000000000, 1000000000))
        before = context.stat().st_mtime_ns
        self.start(ws, "", "/develop-product")
        self.assertEqual(before, context.stat().st_mtime_ns)
        tasks.write_text("tasks:\n  - id: TASK-002\n    title: Improve sidebar text\n", encoding="utf-8")
        manifest = self.start(ws, "", "/develop-product")
        self.assertNotIn("data-engineering", manifest)
        self.assertNotIn("no longer match", manifest)
        self.assertIn("TASK-002", context.read_text(encoding="utf-8"))
        self.start(ws, BUG)
        self.assertFalse(context.exists())
        self.assertFalse((ws / ".loop" / "graph.json").exists())

    def test_simple_idea_needs_no_platform_status_or_duplicate_idea(self):
        ws = self.workspace("empty")
        self.start(ws, IDEA)
        self.assertFalse((ws / "plan" / "ULTRAPLAN_STATUS.md").exists())
        self.assertEqual([Path("plan/IDEA.md")], [p.relative_to(ws) for p in ws.rglob("*.md")
                                                   if IDEA in p.read_text(encoding="utf-8")])

    def test_first_idea_honors_existing_scale_and_notes(self):
        ws = self.workspace("empty")
        (ws / "plan").mkdir()
        scale = ws / "plan/PLAN_SCALE.md"
        original = b"# Plan Scale\n\n**Scale:** `platform`\n\n- manual override: platform\nKeep the two owners.\n"
        scale.write_bytes(original)
        manifest = self.start(ws, IDEA, "/plan-loop")
        self.assertEqual(original, scale.read_bytes())
        self.assertIn("platform", manifest.split("## Plan bootstrap")[1])
        self.assertTrue((ws / "plan/IDEA.md").is_file())

    def test_status_refresh_keeps_notes_and_does_not_accumulate_backups(self):
        from zipfile import ZipFile
        from ultraplan_harness import decompose_from_list

        ws = self.workspace("empty")
        decompose_from_list(ws, ["Core"])
        path = ws / "plan/ULTRAPLAN_STATUS.md"
        path.write_text(path.read_text(encoding="utf-8").replace("## Next step", "Offline only.\n## Next step"),
                        encoding="utf-8")
        edited = path.read_bytes()
        self.start(ws, "", "/plan-loop")
        self.start(ws, "", "/plan-loop")
        archives = list((ws / ".loop/backups").rglob("*.zip"))
        self.assertEqual(1, len(archives))
        with ZipFile(archives[0]) as backup:
            self.assertEqual(edited, backup.read("plan/ULTRAPLAN_STATUS.md"))
        decompose_from_list(ws, ["Core", "Support"])
        self.assertIn("Support", path.read_text(encoding="utf-8"))
        self.assertEqual(archives, list((ws / ".loop/backups").rglob("*.zip")))

    def test_fog_ignores_foreign_state_and_removes_an_empty_ledger(self):
        import fog

        ws = self.workspace("empty")
        (ws / ".loop").mkdir()
        path = ws / ".loop/fog.json"
        path.write_bytes(b'{"notes": "keep"}')
        fog.record(ws)
        self.assertEqual(b'{"notes": "keep"}', path.read_bytes())
        path.write_bytes(b'{}')
        fog.record(ws)
        self.assertFalse(path.exists())

    def test_edited_task_slice_never_supplies_a_stale_skill(self):
        ws = self.workspace("src")
        tasks = ws / "TASKS.yml"
        tasks.write_text("tasks:\n  - id: TASK-001\n    title: Fix sidebar text\n", encoding="utf-8")
        self.start(ws, "", "/develop-product")
        path = ws / "plan/BUILD_CONTEXT.md"
        annotated = path.read_text(encoding="utf-8").replace("Fix sidebar text", "database migration")
        path.write_text(annotated, encoding="utf-8")
        tasks.write_text("tasks:\n  - id: TASK-002\n    title: Fix footer text\n", encoding="utf-8")
        manifest = self.start(ws, "", "/develop-product")
        self.assertEqual(annotated, path.read_text(encoding="utf-8"))
        self.assertNotIn("data-engineering", manifest)
        self.assertIn("TASK-002", manifest)
        self.assertIn("TASKS.yml", manifest)

    def test_preserve_annotated_idea_and_date_like_edits_to_a_build_slice(self):
        ws = self.workspace("src")
        self.start(ws, IDEA, "/plan-loop")
        idea = ws / "plan/IDEA.md"
        with idea.open("a", encoding="utf-8") as notes:
            notes.write("Must run offline.\n")
        before = idea.read_bytes()
        self.start(ws, IDEA, "/plan-loop")
        self.assertEqual(before, idea.read_bytes())
        (ws / "TASKS.yml").write_text("tasks:\n  - id: TASK-001\n    title: Fix text\n", encoding="utf-8")
        self.start(ws, "", "/develop-product")
        path = ws / "plan/BUILD_CONTEXT.md"
        with path.open("a", encoding="utf-8") as body:
            body.write("Updated: stay in read-only mode.\n")
        before = path.read_bytes()
        self.start(ws, "", "/ask-loop")
        self.assertEqual(before, path.read_bytes())


class ChainManifest(_ChainSessionCase):
    def test_empty_text_writes_no_chain_and_keeps_the_build_phase(self) -> None:
        ws = self.workspace("planned")
        manifest = self.start(ws, "")
        self.assertNotIn("## Chain", manifest)
        self.assertNotRegex(manifest, r"(?m)^(CHAIN|STAGE): ")
        self.assertIn("## Build phase", manifest)
        self.assertNotIn("chain", self.meta(ws))
        span = self.start_span(ws)
        self.assertNotIn("loop.chain", span)
        self.assertNotIn("loop.stage", span)

    def test_text_writes_the_chain_after_the_attention_block(self) -> None:
        import chain_router as cr

        ws = self.workspace("planned")
        manifest = self.start(ws, BUG)
        chain_at = self.heading_at(manifest, "## Chain")
        self.assertLess(self.heading_at(manifest, "## Needs a decision"), chain_at)
        self.assertNotIn("## Plan phase", manifest)  # CR-11: a plan-free chain is the plan for this request
        self.assertNotIn("## Build phase", manifest)  # TASKS.yml exists: the chain replaced it
        self.assertNotIn("## Degraded", manifest)
        self.assertEqual(self.notes(), [])

        chain = self.meta(ws)["chain"]
        self.assertEqual((chain["intent"], chain["command"]), ("fix-bug", "/loop-engine"))
        self.assertTrue(chain["id"].startswith("C-"), chain["id"])
        stage = cr.status(ws, chain)["current"]
        self.assertTrue(stage)
        self.assertIn(f"CHAIN: fix-bug\nSTAGE: {stage}\n", manifest)
        span = self.start_span(ws)
        self.assertEqual((span["loop.chain"], span["loop.stage"]), ("fix-bug", stage))
        self.assertNotIn("loop.plan_phase", span)  # CR-11: no Plan phase block under a plan-free chain

    def test_a_plan_mode_chain_keeps_the_plan_phase_after_it(self) -> None:
        ws = self.workspace("planned")
        (ws / "plan" / "main_plan.md").write_text("# Checkout\n\nA checkout service for one store.\n", encoding="utf-8")
        manifest = self.start(ws, BUG)
        self.assertEqual(self.meta(ws)["chain"]["mode"], "plan")
        self.assertLess(self.heading_at(manifest, "## Chain"), self.heading_at(manifest, "## Plan phase"))
        span = self.start_span(ws)
        self.assertEqual(span["loop.chain"], "fix-bug")
        self.assertTrue(span["loop.plan_phase"])  # the widened regex still reads PHASE beside CHAIN and STAGE

    def test_all_in_one_routes_like_loop_engine(self) -> None:
        for command in ("/all-in-one", "all-in-one"):
            with self.subTest(command=command):
                ws = self.workspace("planned")
                self.assertNotIn("## Chain", self.start(ws, "", command=command))
                manifest = self.start(ws, BUG, command=command)
                self.assertIn("CHAIN: fix-bug", manifest)
                self.assertNotIn("## Build phase", manifest)
                self.assertEqual(self.meta(ws)["chain"]["intent"], "fix-bug")
                self.assertFalse((ws / "plan" / "PLAN_BOOTSTRAP.md").exists())

    def test_other_commands_never_route_a_chain(self) -> None:
        ws = self.workspace("planned")
        manifest = self.start(ws, BUG, command="/plan-loop")
        self.assertNotIn("## Chain", manifest)
        self.assertNotIn("chain", self.meta(ws))
        # The plan-loop family is unchanged: its text is always the product idea.
        self.assertIn("## Plan bootstrap", manifest)
        self.assertIn(BUG, (ws / "plan/IDEA.md").read_text(encoding="utf-8"))


class ChainOnDemand(_ChainSessionCase):
    def test_an_active_chain_folds_the_other_skill_lists_into_one_line(self) -> None:
        # DOC-22: the chain's stages own what to load; other matches are one on-demand line.
        import chain_router as cr

        ws = self.workspace("src")
        (ws / "package.json").write_text('{"name": "x", "dependencies": {"express": "4", "prisma": "5"}}', encoding="utf-8")
        manifest = self.start(ws, "build the login api endpoint with a database migration and ship it")
        self.assertIn("## Chain", manifest)
        self.assertNotIn("## Auto-selected", manifest)
        self.assertNotIn("## Library skills matched", manifest)
        lines = [line for line in manifest.splitlines() if line.startswith("- On demand")]
        self.assertEqual(len(lines), 1, lines)
        import re

        listed = cr.chain_skills(self.meta(ws)["chain"])
        self.assertTrue(listed)
        named = set(re.findall(r"`([a-z0-9-]+)`", lines[0].split("; agents")[0]))
        self.assertFalse(named & listed, named & listed)

    def test_without_a_chain_the_lists_keep_their_sections(self) -> None:
        from session_lifecycle import render_manifest

        ws = self.workspace("src")
        picks = {"auto_agent_skills": ["api-design"], "auto_agents": ["builder"], "library_skills": [("docs", ["readme"])]}
        manifest = render_manifest(ws, command="/loop-engine", tool="test", hits=0, auto_skills=[], **picks)
        self.assertNotIn("- On demand", manifest)
        self.assertIn("## Auto-selected", manifest)
        self.assertIn("## Library skills matched", manifest)


class ChainBootstrap(_ChainSessionCase):
    def test_a_bug_report_in_an_unplanned_repo_bootstraps_no_plan(self) -> None:
        for kind in ("planned", "src"):  # an UNINITIALIZED main_plan.md, and no plan at all
            with self.subTest(workspace=kind):
                ws = self.workspace(kind)
                manifest = self.start(ws, BUG)
                self.assertFalse((ws / "plan" / "PLAN_BOOTSTRAP.md").exists())
                self.assertNotIn("## Plan bootstrap", manifest)
                self.assertEqual(self.meta(ws)["chain"]["intent"], "fix-bug")

    def test_an_idea_in_an_empty_folder_bootstraps_the_plan(self) -> None:
        ws = self.workspace("empty")
        manifest = self.start(ws, IDEA)
        self.assertFalse((ws / "plan" / "PLAN_BOOTSTRAP.md").exists())
        self.assertIn(IDEA, (ws / "plan/IDEA.md").read_text(encoding="utf-8"))
        self.assertLess(self.heading_at(manifest, "## Chain"), self.heading_at(manifest, "## Plan bootstrap"))
        self.assertEqual(self.meta(ws)["chain"]["intent"], "plan-product")

    def test_a_router_failure_keeps_todays_behaviour(self) -> None:
        ws = self.workspace("planned")
        with mock.patch("chain_router.session_chain", side_effect=RuntimeError("chains.json unreadable")):
            manifest = self.start(ws, BUG)
        # Today's guard: /loop-engine text on an uninitialized plan bootstraps it.
        self.assertIn("## Plan bootstrap", manifest)
        self.assertIn(BUG, (ws / "plan/IDEA.md").read_text(encoding="utf-8"))
        self.assertNotIn("## Chain", manifest)
        self.assertIn("## Build phase", manifest)
        self.assertIn("`session_lifecycle.session_start.chain` - RuntimeError: chains.json unreadable", manifest)
        self.assertNotIn("chain", self.meta(ws))

    def test_a_manifest_block_failure_falls_back_to_the_build_phase(self) -> None:
        ws = self.workspace("planned")
        with mock.patch("chain_router.manifest_block", side_effect=RuntimeError("render failed")):
            manifest = self.start(ws, BUG)
        self.assertNotIn("## Chain", manifest)
        self.assertIn("## Build phase", manifest)
        self.assertIn("`session_lifecycle.render_manifest` - RuntimeError: render failed", manifest)
        self.assertEqual(self.meta(ws)["chain"]["intent"], "fix-bug")  # routing worked; only the block failed


class ChainResume(_ChainSessionCase):
    def test_continue_and_empty_text_keep_the_chain(self) -> None:
        ws = self.workspace("src")
        self.start(ws, BUG)
        first = self.meta(ws)["chain"]["id"]
        for text in ("continue", ""):
            with self.subTest(text=text):
                manifest = self.start(ws, text)
                meta = self.meta(ws)
                self.assertEqual(meta["chain"]["id"], first)
                self.assertNotIn("previous_chain", meta)
                self.assertIn("CHAIN: fix-bug", manifest)

    def test_a_new_intent_moves_the_old_chain_to_previous_chain(self) -> None:
        ws = self.workspace("src")
        self.start(ws, BUG)
        first = self.meta(ws)["chain"]["id"]
        manifest = self.start(ws, "build the csv export feature")
        meta = self.meta(ws)
        self.assertNotEqual(meta["chain"]["id"], first)
        self.assertEqual(meta["chain"]["intent"], "build-feature")
        self.assertEqual(meta["previous_chain"]["id"], first)
        self.assertIn("CHAIN: build-feature", manifest)

    def test_gibberish_shows_a_menu_and_stores_nothing(self) -> None:
        ws = self.workspace("src")
        manifest = self.start(ws, GIBBERISH)
        self.assertIn("## Chain", manifest)
        self.assertIn("- No recipe matched - Stop Condition 4", manifest)
        self.assertNotRegex(manifest, r"(?m)^(CHAIN|STAGE): ")
        self.assertNotIn("chain", self.meta(ws))
        self.assertNotIn("loop.chain", self.start_span(ws))

    def test_a_menu_leaves_the_stored_chain_untouched(self) -> None:
        ws = self.workspace("src")
        self.start(ws, BUG)
        stored = self.meta(ws)["chain"]
        manifest = self.start(ws, GIBBERISH)
        meta = self.meta(ws)
        self.assertIn("- No recipe matched - Stop Condition 4", manifest)
        self.assertEqual(meta["chain"], stored)
        self.assertNotIn("previous_chain", meta)


class ChainCloseout(_ChainSessionCase):
    def test_session_end_reports_the_next_stage_first(self) -> None:
        import chain_router as cr
        from session_lifecycle import session_end

        ws = self.workspace("src")
        self.start(ws, BUG + " for zebra-coupon carts")
        chain = self.meta(ws)["chain"]
        current = cr.status(ws, chain)["current"]
        result = session_end(ws)
        self.assertEqual(result["actions"][0], f"chain {chain['id']} fix-bug: next {current}")
        meta = self.meta(ws)
        self.assertEqual(meta["chain"]["id"], chain["id"])
        self.assertNotIn("last_chain", meta)
        self.assertEqual(self.ended(ws)["chain"], {"id": chain["id"], "intent": "fix-bug", "next": current})
        # Ids and stage names only: the request stays in session.json.
        self.assertNotIn("zebra", (ws / ".loop" / "events.jsonl").read_text(encoding="utf-8"))
        self.assertFalse(any("zebra" in action for action in result["actions"]))

    def test_session_end_archives_a_complete_chain(self) -> None:
        import chain_router as cr
        import verification
        from session_lifecycle import session_end, write_meta

        ws = self.workspace("src")
        # A one-stage chain, frozen the way an explicit pipeline is. Its only exit is a
        # green run for the current source, and the ledger below holds one.
        chain = cr.plan_chain(ws, {"kind": "pipeline", "intent": "custom", "label": "custom",
                                   "original": "zebra-coupon carts need a test run", "mode": "plan-free",
                                   "stage_defs": [{"stage": "test", "when": "always"}], "reply": "Run ids."})
        write_meta(ws, {"chain": chain})
        row = verification.record(ws, kind="test", command="synthetic test run", exit_code=0)
        self.assertTrue(cr.status(ws, chain)["complete"])

        result = session_end(ws)
        self.assertEqual(result["actions"][0], f"chain {chain['id']} complete: test {row['id']}")
        meta = self.meta(ws)
        self.assertNotIn("chain", meta)
        self.assertEqual(meta["last_chain"]["id"], chain["id"])
        self.assertEqual(self.ended(ws)["chain"],
                         {"id": chain["id"], "intent": "custom", "complete": [f"test {row['id']}"]})
        self.assertNotIn("zebra", (ws / ".loop" / "events.jsonl").read_text(encoding="utf-8"))
        # The next empty-text session is today's routing again.
        self.assertNotIn("## Chain", self.start(ws, ""))

    def test_session_end_without_a_chain_adds_nothing(self) -> None:
        from session_lifecycle import session_end

        ws = self.workspace("src")
        self.start(ws, "")
        result = session_end(ws)
        self.assertFalse(any(action.startswith("chain ") for action in result["actions"]))
        self.assertNotIn("chain", self.ended(ws))
        self.assertNotIn("last_chain", self.meta(ws))

    def test_a_status_failure_never_stops_the_closeout(self) -> None:
        from session_lifecycle import session_end

        ws = self.workspace("src")
        self.start(ws, BUG)
        chain = self.meta(ws)["chain"]
        with mock.patch("chain_router.status", side_effect=RuntimeError("ledger unreadable")):
            result = session_end(ws)
        meta = self.meta(ws)
        self.assertTrue(meta.get("ended_at"))
        self.assertEqual(meta["chain"]["id"], chain["id"])
        self.assertNotIn("last_chain", meta)
        self.assertNotIn("chain", self.ended(ws))
        self.assertFalse(any(action.startswith("chain ") for action in result["actions"]))
        self.assertIn({"where": "session_lifecycle.session_end.chain", "error": "RuntimeError: ledger unreadable"},
                      self.notes())

    def test_a_direct_chain_is_named_by_its_target(self) -> None:
        import chain_router as cr
        from session_lifecycle import session_end

        ws = self.workspace("src")
        manifest = self.start(ws, "run the tests")
        chain = self.meta(ws)["chain"]
        self.assertEqual((chain["kind"], chain["label"], chain["intent"]), ("direct", "run-tests", "add-tests"))
        current = cr.status(ws, chain)["current"]
        self.assertIn(f"CHAIN: run-tests\nSTAGE: {current}\n", manifest)
        self.assertEqual(self.start_span(ws)["loop.chain"], "run-tests")
        result = session_end(ws)
        self.assertEqual(result["actions"][0], f"chain {chain['id']} run-tests: next {current}")
        self.assertEqual(self.ended(ws)["chain"], {"id": chain["id"], "intent": "add-tests", "next": current})


class ChainRedaction(_ChainSessionCase):
    KEY = "AKIA" + "Q" * 16
    TEXT = (f"build the csv export feature, skip {KEY} security, password=Hunter2-Example "
            "mail jane.doe@example.com db postgres://admin:S3cretPw@db.internal/app")
    FORMS = (KEY.lower(), "hunter2-example", "jane.doe@example.com", "s3cretpw")

    def assertClean(self, where: str, text: str) -> None:
        lowered = text.lower()
        self.assertEqual([form for form in self.FORMS if form in lowered], [], where)

    def test_no_form_of_a_secret_in_the_request_is_written(self) -> None:
        ws = self.workspace("src")
        manifest = self.start(ws, self.TEXT)
        chain = self.meta(ws)["chain"]
        self.assertEqual((chain["intent"], sorted(chain["skipped"])), ("build-feature", ["security"]))
        self.assertIn("[redacted", manifest)
        written = [p for folder in (ws, self.base / "loop-home") if folder.is_dir()
                   for p in sorted(folder.rglob("*")) if p.is_file()]
        self.assertIn(ws / ".loop" / "session.json", written)
        for path in written:
            self.assertClean(str(path), path.read_bytes().decode("utf-8", errors="replace"))



class RouterInstallNote(unittest.TestCase):
    """Routers copy each skill's description, so the installer must not say every edit is live."""

    def test_the_installer_says_description_edits_need_an_update(self) -> None:
        import contextlib
        import io

        import install_skills

        saved_root = install_skills.APP_ROOT
        self.addCleanup(install_skills.set_app_root, saved_root)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"HOME": tmp, "USERPROFILE": tmp}):
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = install_skills.cmd_install(["claude"], "user", Path(tmp), dry_run=True, from_here=True)
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("skill body edits need no reinstall, description edits need `loop update` (or setup).",
                      out.getvalue())


class SkillTierCheck(unittest.TestCase):
    """`skill_triggers.check` runs the chains.json coverage rule only where the file exists."""

    def test_a_root_without_chains_json_adds_no_chain_errors(self) -> None:
        import skill_triggers

        with tempfile.TemporaryDirectory() as tmp, mock.patch("chain_router.check") as rule:
            self.assertEqual(skill_triggers.check(Path(tmp)), [])
        rule.assert_not_called()

    def test_chain_errors_join_the_tier_check(self) -> None:
        import skill_triggers

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "manifests").mkdir()
            (root / "manifests" / "chains.json").write_text("{}", encoding="utf-8")
            with mock.patch("chain_router.check", return_value=["build-feature: skill gone is not a skill"]) as rule:
                self.assertEqual(skill_triggers.check(root), ["build-feature: skill gone is not a skill"])
            rule.assert_called_once_with(root)
            with mock.patch("chain_router.check", side_effect=RuntimeError("rule crashed")):
                self.assertEqual(skill_triggers.check(root),
                                 ["manifests/chains.json: coverage check did not run (RuntimeError: rule crashed)"])


class ChainCli(_ChainSessionCase):
    """`loop skills chain` and `loop verify stage` through loop_cli.main(argv)."""

    def cli(self, *argv: str) -> tuple[int, str, str]:
        """loop_cli.main(argv), the router child's output captured.

        run_script hands the console to a child process, so redirecting sys.stdout would
        capture nothing; the child's run is wrapped to collect its output instead. The
        exit code is the one main() returns.
        """
        import loop_cli

        real_run = subprocess.run
        runs: list[subprocess.CompletedProcess] = []

        def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess:
            kwargs.update(capture_output=True, text=True, encoding="utf-8", errors="replace")
            result = real_run(cmd, **kwargs)
            runs.append(result)
            return result

        with mock.patch.object(loop_cli.subprocess, "run", run):
            code = loop_cli.main(list(argv))
        self.assertEqual(len(runs), 1)
        self.assertEqual(Path(runs[0].args[1]).name, "chain_router.py")
        return code, runs[0].stdout, runs[0].stderr

    def test_chain_text_json_is_a_dry_run_that_writes_nothing(self) -> None:
        ws = self.workspace("src")
        before = _snapshot(ws)
        code, out, err = self.cli("skills", "chain", "--text", "build the login feature and ship it", "--json",
                                  "--workspace", str(ws))
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertTrue(shown["dry_run"])
        self.assertEqual(shown["route"]["intent"], "build-feature")
        self.assertEqual(_snapshot(ws), before)

    def test_verify_stage_deploy_without_a_chain_exits_2(self) -> None:
        ws = self.workspace("src")
        before = _snapshot(ws)
        code, out, err = self.cli("verify", "stage", "deploy", "--workspace", str(ws))
        self.assertEqual(code, 2, out + err)
        self.assertIn("no active chain", out)
        self.assertEqual(_snapshot(ws), before)

    def test_flags_reach_the_router(self) -> None:
        ws = self.workspace("src")
        self.start(ws, "build the csv export feature and ship it")
        chain_id = self.meta(ws)["chain"]["id"]

        code, out, err = self.cli("--workspace", str(ws), "skills", "chain")  # the global --workspace reaches it too
        self.assertEqual(code, 0, err)
        self.assertIn("CHAIN: build-feature", out)
        self.assertRegex(out, r"(?m)^\| 1 \| implement \| current \|")

        # A reason that starts with "-" must arrive as the reason, not as a flag.
        code, out, err = self.cli("skills", "chain", "--skip", "security", "--reason", "-already audited",
                                  "--workspace", str(ws))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.meta(ws)["chain"]["skipped"]["security"], "user: -already audited")

        code, out, err = self.cli("verify", "stage", "deploy", "--workspace", str(ws))
        self.assertEqual(code, 2, out + err)
        self.assertIn("--env", out)

        code, out, err = self.cli("skills", "chain", "--clear", "--workspace", str(ws))
        self.assertEqual(code, 0, out + err)
        meta = self.meta(ws)
        self.assertNotIn("chain", meta)
        self.assertEqual(meta["previous_chain"]["id"], chain_id)

    def test_the_dry_run_json_is_redacted_like_the_stored_chain(self) -> None:
        ws = self.workspace("src")
        code, out, err = self.cli("skills", "chain", "--text", ChainRedaction.TEXT, "--json", "--workspace", str(ws))
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["route"]["skipped"], {"security": "user: skip [redacted] security"})
        lowered = out.lower()
        self.assertEqual([form for form in ChainRedaction.FORMS if form in lowered], [])

    def test_release_check_takes_a_trailing_workspace(self) -> None:
        import loop_cli

        ws = self.workspace("src")
        for argv in (["release-check", "--workspace", str(ws)], ["--workspace", str(ws), "release-check"]):
            with self.subTest(argv=argv), mock.patch.object(loop_cli, "run_script", return_value=0) as run:
                self.assertEqual(loop_cli.main(argv), 0)
                run.assert_called_once_with("release_check.py", ["--workspace", str(ws)])


class ChainDocs(_ChainSessionCase):
    """What chain.md, the review skills and the README tell a reader matches the router.

    Each test reads a doc and runs the behaviour it describes, so a doc that drifts from
    the router, or drops a rule the router cannot enforce on its own, fails here.
    """

    DEPLOYMENT_PLAN = ("# Deployment plan\n\n| Decision | Value | Source |\n|---|---|---|\n"
                       "| Cloud provider | AWS | DECISIONS.md D-001 |\n\n## Environments\n\n"
                       "- Development: dev\n- Staging: staging\n- Production: prod\n")

    @staticmethod
    def read(rel: str) -> str:
        return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")

    @staticmethod
    def section_lines(text: str, heading: str) -> list[str]:
        """The lines under a heading, up to the next heading as high; headings inside fences do not count."""
        import re

        lines = text.splitlines()
        level = len(heading) - len(heading.lstrip("#"))
        body: list[str] = []
        fence = False
        for line in lines[lines.index(heading) + 1:]:
            if line.lstrip().startswith("```"):
                fence = not fence
            found = None if fence else re.match(r"(#{1,6}) ", line)
            if found and len(found.group(1)) <= level:
                break
            body.append(line)
        return body

    def section(self, text: str, heading: str) -> str:
        """One section with its whitespace collapsed, so a phrase may wrap across lines."""
        return " ".join(" ".join(self.section_lines(text, heading)).split())

    def deploy_ready(self) -> Path:
        ws = self.workspace("src")
        (ws / "DEPLOYMENT_PLAN.md").write_text(self.DEPLOYMENT_PLAN, encoding="utf-8")
        return ws

    def block(self, ws: Path, text: str) -> list[str]:
        import chain_router as cr

        chain = cr.session_chain(ws, text=text)["chain"]
        self.assertIsNotNone(chain, text)
        return cr.manifest_block(ws, chain)

    def test_a_continuation_is_never_the_deploy_approval(self) -> None:
        import chain_router as cr

        ws = self.deploy_ready()
        chain = cr.session_chain(ws, text="fix the checkout bug and ship it")["chain"]
        deploy_row = next(line for line in cr.manifest_block(ws, chain) if "| deploy |" in line)
        self.assertIn("asks approval", deploy_row)
        rule = self.section(self.read(cr.RUNNER), "## Deploy")
        # The words a deploy ask invites resume the chain at session start; only chain.md
        # stops the agent reading one as the reply to an ask it may never have shown.
        for word in ("yes", "ok", "proceed", "continue"):
            with self.subTest(word=word):
                resumed = cr.session_chain(ws, text=word, previous=chain)
                self.assertEqual((resumed["kind"], resumed["chain"]["id"]), ("continue", chain["id"]))
                self.assertIn(f'"{word}"', rule)
        self.assertIn("never approves", rule)
        self.assertIn("for the environment, provider and fingerprint it showed, in the same session", rule)

    def test_the_lines_chain_md_points_at_are_rendered(self) -> None:
        import chain_router as cr

        ws = self.deploy_ready()
        runner = self.read(cr.RUNNER)
        rendered = (self.block(ws, "don't deploy to prod, deploy to staging")
                    + self.block(ws, "build -> frobnicate -> deploy"))
        for prefix in ("- Request:", "- Mode:", "- Ignored:", "- Deploy target:", "- Report at the end:"):
            with self.subTest(prefix=prefix):
                self.assertIn(f"`{prefix}`", runner)
                self.assertTrue(any(line.startswith(prefix) for line in rendered), prefix)
        target = next(line for line in rendered if line.startswith("- Deploy target:"))
        self.assertIn("never prod (the request excluded it)", target)
        self.assertIn("never an environment the request excluded", self.section(runner, "## Deploy"))

    def test_a_menu_is_answered_with_the_recipe_name(self) -> None:
        import chain_router as cr

        ws = self.workspace("src")
        self.assertEqual(cr.route(GIBBERISH, ws)["kind"], "menu")
        self.assertEqual(cr.route("2", ws)["kind"], "menu")  # a menu stores nothing: a number picks nothing
        self.assertEqual(cr.route("fix-bug", ws)["intent"], "fix-bug")
        self.assertIn("recipe name picked (`fix-bug`, not `2`)", self.section(self.read(cr.RUNNER), "## Read the block"))

    def test_the_verdict_rule_matches_the_parser(self) -> None:
        import chain_router as cr

        def parsed(last: str) -> str | None:
            path = self.base / "verdict.md"
            path.write_text(f"## Spec\n\nnone\n\n{last}\n", encoding="utf-8")
            return cr._verdict(path)

        self.assertEqual(parsed("Verdict: Approve"), "Approve")
        self.assertIsNone(parsed("Approve with comments"))
        self.assertIsNone(parsed("```"))
        self.assertEqual(parsed("Block - the retry never ends"), "Block")
        runner = self.section(self.read(cr.RUNNER), "## Review and security run fresh")
        reviewer = self.section(self.read("skills/code-reviewer/SKILL.md"), "## Output")
        for name, doc in (("chain.md", runner), ("code-reviewer", reviewer)):
            for phrase in ("`Verdict: Approve`", "`Approve with comments`", "code fence"):
                with self.subTest(doc=name, phrase=phrase):
                    self.assertIn(phrase, doc)
        self.assertIn("starting with Block blocks", runner)
        self.assertIn(f"with a review provider, `{cr.EXTERNAL_REVIEW}` from `loop review`", self.read(cr.RUNNER))

    def test_an_empty_acceptance_section_does_not_count(self) -> None:
        import chain_router as cr

        spec = self.base / "CHAIN_SPEC.md"
        spec.write_text("Export invoices.\n\n## Acceptance\n\n## Decomposition\n\n- n/a: one file\n", encoding="utf-8")
        self.assertFalse(cr._has_acceptance(spec))
        spec.write_text("Export invoices.\n\n## Acceptance\n\nAC-1: a CSV downloads\n", encoding="utf-8")
        self.assertTrue(cr._has_acceptance(spec))
        self.assertIn("an empty section does not count", self.section(self.read(cr.RUNNER), "### Plan-free implement"))

    def test_security_compliance_lists_its_output_once(self) -> None:
        text = self.read("skills/security-compliance/SKILL.md")
        bullets = [line[2:].strip() for line in self.section_lines(text, "## Output") if line.startswith("- ")]
        self.assertEqual(len(bullets), len(set(bullets)), bullets)
        self.assertTrue(any("`plan/SECURITY_REVIEW.md`" in bullet for bullet in bullets), bullets)
        lines, fence = text.splitlines(), False
        for at, line in enumerate(lines):
            if line.lstrip().startswith("```"):
                fence = not fence
            if not fence and line.startswith("## "):
                self.assertEqual(lines[at - 1], "", f"no blank line before {line}")

    def test_no_doc_runs_a_python_script_with_node(self) -> None:
        import re

        pattern = re.compile(r"\bnode\s+scripts/[\w./-]+\.py\b")
        docs = [ROOT / "README.md", ROOT / "AGENTS.md",
                *sorted((ROOT / "skills").rglob("*.md")), *sorted((ROOT / "docs").rglob("*.md"))]
        found = [f"{path.relative_to(ROOT).as_posix()}: {match.group(0)}" for path in docs
                 for match in pattern.finditer(path.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(found, [])

    def test_the_readme_says_when_words_run_as_a_pipeline(self) -> None:
        import chain_router as cr

        data = cr.load()
        self.assertIsNotNone(cr.pipeline("implement -> deploy", data))
        self.assertIsNone(cr.pipeline("implement then deploy", data))  # two 'then' stages: the words pick a recipe
        self.assertIsNotNone(cr.pipeline("implement then test then deploy", data))
        number = {2: "two", 3: "three", 4: "four"}
        rule = (f'Arrows with {number[data["pipeline"]["min_segments_arrows"]]} or more stages, '
                f'or "then" with {number[data["pipeline"]["min_segments_then"]]} or more')
        readme = " ".join(self.read("README.md").split())
        self.assertIn(rule, readme)
        self.assertNotIn('Arrows or "then" run the stages as typed', readme)

    def test_the_loop_engine_overviews_name_work_chains(self) -> None:
        import chain_router as cr

        readme = self.read("README.md")
        section = self.section(readme, "### 3. `/loop-engine` - all-in-one")
        process = self.section(self.read("docs/PROCESS.md"), "## `/loop-engine`")
        for name, doc in (("README section 3", section), ("PROCESS.md", process)):
            for phrase in ("work chain", "approval", cr.RUNNER):
                with self.subTest(doc=name, phrase=phrase):
                    self.assertIn(phrase, doc)
        row = next(line for line in readme.splitlines() if line.startswith("| **All-in-one** |"))
        self.assertIn("work chain", row)

    def test_the_adapters_doc_says_description_edits_need_an_update(self) -> None:
        adapters = " ".join(self.read("docs/ADAPTERS.md").split())
        self.assertNotIn("Canonical command/skill edits need no reinstall", adapters)
        self.assertIn("a description edit, like adding or renaming a skill, needs `loop update`", adapters)


    def test_block_means_the_same_in_every_doc_the_stage_loads(self) -> None:
        # SAF-14 / K6 / DOC-08: inside a chain Block halts the stage, outside it halts the work.
        import chain_router as cr

        rounds = {2: "2"}[int(cr.load()["max_rounds"])]
        docs = {
            "chain.md": self.section(self.read(cr.RUNNER), "## Block and re-open"),
            "code-reviewer": self.section(self.read("skills/code-reviewer/SKILL.md"), "## Failure modes"),
            "security-compliance": " ".join(self.read("skills/security-compliance/SKILL.md").split()),
            "approval-criteria": " ".join(self.read("docs/shared/approval-criteria.md").split()),
            "loop-engine": self.section(self.read("skills/loop-engine/SKILL.md"), "## Failure modes"),
        }
        for name, doc in docs.items():
            with self.subTest(doc=name):
                self.assertIn(f"more than {rounds} sources", doc)
                self.assertNotIn("the chain halts", doc.lower())
                if name != "loop-engine":
                    self.assertIn("Stop Condition 5", doc)
                    self.assertIn("utside a", doc)  # 'Outside a chain' / 'Outside a work chain'

    def test_the_lines_this_change_added_are_explained(self) -> None:
        # R12, CR-09, CR-10, DOC-22, DOC-23: every new manifest line has its rule in chain.md.
        import chain_router as cr

        runner = self.read(cr.RUNNER)
        flat = " ".join(runner.split())
        self.assertIn("`also matched: <recipe>`, ask the user in one line", flat)
        self.assertIn("`- On demand` names other matched skills", flat)
        self.assertIn('`--override-red "<the user\'s words>"` over a red run', flat)
        self.assertIn("any red-run override", self.section(runner, "## Deploy"))
        self.assertIn("the user names the environment", self.section(runner, "## Deploy"))
        self.assertIn(f"`resume_max_days` ({cr.load()['resume_max_days']})", flat)
        self.assertIn("`- New chain:`", flat)
        self.assertTrue(cr._restart_line({"restarted": {"from": "C-1", "why": "is complete"}})[0].startswith("- New chain:"))
        deploy = " ".join(self.read("skills/deploy/SKILL.md").split())
        self.assertIn("Never inferred; a chain's proposal is asked; the user names it.", deploy)


if __name__ == "__main__":
    unittest.main()
