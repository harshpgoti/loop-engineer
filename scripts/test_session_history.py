"""The session history: closeout events plus exported rows, searched without a database.

Also the regressions SQLite caused: routers reading back their own picks, a recall that
found its own query, a store error that left the Stop hook holding a closed session,
query text that broke the search, and a `loop session --query` the CLI refused.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import degraded  # noqa: E402
import session_history as sh  # noqa: E402
from event_store import append as append_event  # noqa: E402

SCRIPTS = Path(__file__).resolve().parent


def legacy_row(created: str, title: str, body: str, *, tags: str = "", command: str = "/plan-loop", ident: int = 1) -> dict:
    return {"id": f"legacy-{ident}", "legacy_id": ident, "created_at": created, "workspace": "w", "command": command,
            "title": title, "body": body, "tags": tags, "scope": None, "imported_from": "state.db",
            "exported_at": "2026-12-01T00:00:00+00:00"}


class Workspace(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.ws = Path(self._tmp.name)
        (self.ws / ".loop").mkdir()
        degraded.clear()
        self.addCleanup(degraded.clear)

    def legacy(self, *rows: dict) -> None:
        path = sh.legacy_path(self.ws)
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            for row in rows:
                handle.write(json.dumps(row) + "\n")

    def ended(self, summary: str, *, key: str, review: str = "", actions: tuple[str, ...] = ()) -> dict:
        return append_event(self.ws, "session.ended",
                            {"command": "/loop-engine", "summary": summary, "review": review, "actions": list(actions)},
                            idempotency_key=key)


class Search(Workspace):
    def test_closeout_events_and_legacy_rows_are_both_found(self) -> None:
        self.ended("chose Postgres for billing", key="2026-12-01T10:00:00:end:a")
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "billing moved to Stripe"))
        found = sh.search(self.ws, "billing")
        self.assertEqual({"event", "legacy"}, {row["source"] for row in found})

    def test_the_rarer_word_ranks_first(self) -> None:
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "deploy deploy deploy", ident=1),
                    legacy_row("2026-09-02T00:00:00", "Session ended", "tenant isolation deploy", ident=2),
                    legacy_row("2026-09-03T00:00:00", "Session ended", "deploy notes", ident=3))
        self.assertEqual("legacy-2", sh.search(self.ws, "tenant deploy")[0]["id"])

    def test_a_tie_goes_to_the_newest(self) -> None:
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "auth flow", ident=1),
                    legacy_row("2026-09-05T00:00:00", "Session ended", "auth flow", ident=2))
        self.assertEqual(["legacy-2", "legacy-1"], [row["id"] for row in sh.search(self.ws, "auth")])

    def test_query_syntax_is_never_interpreted(self) -> None:
        """FTS5 raised on ordinary text: a quote, a hyphen, a bare OR."""
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "the user-facing billing page", ident=1),
                    legacy_row("2026-09-02T00:00:00", "Session ended", "invoices and credits, not refunds or fees", ident=2))
        for query in ('"billing', "billing OR", "NEAR(billing", "user-facing", "billing*", "AND", ")(", ""):
            with self.subTest(query=query):
                result = sh.search(self.ws, query)
                self.assertIsInstance(result, list)
        self.assertEqual(["legacy-1"], [row["id"] for row in sh.search(self.ws, '"user-facing" OR billing*')])
        self.assertEqual([], sh.search(self.ws, "OR AND NOT"), "operators are syntax, not words to match")

    def test_since_bounds_search_and_recent(self) -> None:
        self.legacy(legacy_row("2026-08-01T00:00:00", "old billing", "billing", ident=1),
                    legacy_row("2026-09-10T00:00:00", "new billing", "billing", ident=2))
        self.assertEqual(["new billing"], [r["title"] for r in sh.search(self.ws, "billing", since="2026-09-01")])
        self.assertEqual(["new billing"], [r["title"] for r in sh.recent(self.ws, since="2026-09-01")])

    def test_a_torn_line_is_skipped_and_reported(self) -> None:
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "billing kept"))
        with sh.legacy_path(self.ws).open("a", encoding="utf-8") as handle:
            handle.write('{"id": "legacy-9", "body": "half a li\n')
        self.ended("billing event", key="k1")
        with (self.ws / ".loop" / "events.jsonl").open("a", encoding="utf-8") as handle:
            handle.write("{not json\n")
        self.assertEqual(2, len(sh.search(self.ws, "billing")))
        self.assertTrue(any("unreadable" in note["error"] for note in degraded.notes()))


class LogRowsAreNotHistory(Workspace):
    def test_recall_and_start_rows_are_skipped(self) -> None:
        """A recall that logged its query became the top hit of the next recall."""
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session recall (lifecycle)", "query='billing'; hits=0",
                               tags="recall lifecycle", ident=1),
                    legacy_row("2026-09-02T00:00:00", "Session started", "auto_skills=['billing']",
                               tags="lifecycle start", ident=2),
                    legacy_row("2026-09-03T00:00:00", "Session ended", "billing decided", tags="lifecycle end", ident=3))
        self.assertEqual(["legacy-3"], [row["id"] for row in sh.search(self.ws, "billing")])
        self.assertEqual(["legacy-3"], [row["id"] for row in sh.recent(self.ws)])
        self.assertEqual(3, sh.count(self.ws), "skipped from search, still kept in the file")

    def test_a_recall_writes_nothing(self) -> None:
        import session_lifecycle

        self.ended("billing decided", key="k1")
        before = sorted(p.relative_to(self.ws).as_posix() for p in self.ws.rglob("*"))
        events = (self.ws / ".loop" / "events.jsonl").read_bytes()
        for _ in range(3):
            hits = session_lifecycle.run_recall(self.ws, query="billing")
        self.assertEqual(1, len(hits))
        self.assertEqual(events, (self.ws / ".loop" / "events.jsonl").read_bytes())
        self.assertEqual(before, sorted(p.relative_to(self.ws).as_posix() for p in self.ws.rglob("*")))


class Lookup(Workspace):
    def test_get_by_event_id_start_time_or_old_row_number(self) -> None:
        event = self.ended("billing decided", key="2026-12-01T10:00:00+00:00:end:abc")
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "old", ident=42))
        self.assertEqual(event["id"], sh.get(self.ws, event["id"])["id"])
        self.assertEqual(event["id"], sh.get(self.ws, "2026-12-01T10:00:00+00:00")["id"])
        self.assertEqual("legacy-42", sh.get(self.ws, "42")["id"])
        self.assertEqual("legacy-42", sh.get(self.ws, "#42")["id"])
        self.assertEqual("legacy-42", sh.get(self.ws, "legacy-42")["id"])
        self.assertIsNone(sh.get(self.ws, "43"))
        self.assertIsNone(sh.get(self.ws, ""))

    def test_the_closeout_body_carries_review_and_actions(self) -> None:
        self.ended("summary text", key="k1", review="memory ok", actions=("wrote HANDOFF.md",))
        body = sh.recent(self.ws)[0]["body"]
        self.assertIn("summary text", body)
        self.assertIn("Review: memory ok", body)
        self.assertIn("Actions: wrote HANDOFF.md", body)


class RoutersIgnoreHistory(Workspace):
    def test_a_router_does_not_read_past_sessions(self) -> None:
        """The closeout rows listed the routers' own picks, so every pick re-selected itself."""
        import agent_skill_router
        import frontend_skill_router

        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# Plan\n\nA product.\n", encoding="utf-8")
        marker = "zebracornmarker"
        self.ended(f"auto_skills=['{marker}']", key="k1")
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session started", f"auto_agent_skills=['{marker}']"))
        for router in (agent_skill_router, frontend_skill_router):
            with self.subTest(router=router.__name__):
                self.assertNotIn(marker, router.gather_context(self.ws))


class Closeout(Workspace):
    def setUp(self) -> None:
        super().setUp()
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "main_plan.md").write_text("# Plan\n\nA product.\n", encoding="utf-8")

    def test_a_store_error_still_closes_the_session(self) -> None:
        """The Stop hook holds a session whose `ended_at` is missing; a store error must not cause that."""
        import session_lifecycle

        with mock.patch("event_store.append", side_effect=OSError("disk full")):
            result = session_lifecycle.session_end(self.ws, command="/loop-engine", summary="done")
        meta = session_lifecycle.read_meta(self.ws)
        self.assertTrue(meta.get("ended_at"))
        self.assertTrue(any("event store skipped" in action for action in result["actions"]))
        self.assertTrue(any(note["where"] == "session_lifecycle.session_end" for note in degraded.notes()))

    def test_the_summary_is_searchable_and_a_retry_dedupes(self) -> None:
        import session_lifecycle

        session_lifecycle.session_start(self.ws, command="/loop-engine", tool="test", text="", skip_recall=True)
        session_lifecycle.session_end(self.ws, command="/loop-engine", summary="picked Stripe for payments")
        session_lifecycle.session_end(self.ws, command="/loop-engine", summary="picked Stripe for payments")
        self.assertEqual(1, len(sh.search(self.ws, "stripe")))
        session_lifecycle.session_end(self.ws, command="/loop-engine", summary="then moved invoices to Stripe")
        self.assertEqual(2, len(sh.search(self.ws, "stripe")))
        self.assertFalse((self.ws / "state.db").exists(), "nothing creates a database")

    def test_no_database_is_created_by_start_or_end(self) -> None:
        import session_lifecycle

        session_lifecycle.session_start(self.ws, command="/loop-engine", tool="test", text="")
        session_lifecycle.session_end(self.ws, command="/loop-engine", summary="done")
        self.assertFalse((self.ws / "state.db").exists())


class Cli(Workspace):
    def loop(self, *args: str) -> subprocess.CompletedProcess:
        env = dict(os.environ, LOOP_AUTO_UPDATE="off", PYTHONIOENCODING="utf-8")
        return subprocess.run([sys.executable, str(SCRIPTS / "loop_cli.py"), "--workspace", str(self.ws), *args],
                              capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)

    def test_session_query_option_and_positional_both_search(self) -> None:
        """`state_budget` pointed at `loop session --query <term>`, which the CLI refused."""
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "billing moved to Stripe", ident=7),
                    legacy_row("2026-09-02T00:00:00", "Session ended", "unrelated deploy notes", ident=8))
        for args in (("session", "--query", "billing"), ("session", "-q", "billing"), ("session", "billing")):
            with self.subTest(args=args):
                proc = self.loop(*args)
                self.assertEqual(0, proc.returncode, proc.stderr)
                self.assertIn("legacy-7", proc.stdout)
                self.assertNotIn("legacy-8", proc.stdout, "a search, not the recent list")

    def test_session_id_accepts_an_old_row_number(self) -> None:
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "billing moved to Stripe", ident=7))
        proc = self.loop("session", "--id", "7")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("billing moved to Stripe", proc.stdout)
        self.assertEqual(1, self.loop("session", "--id", "8").returncode)

    def test_recall_prints_and_writes_no_file(self) -> None:
        self.legacy(legacy_row("2026-09-01T00:00:00", "Session ended", "billing moved to Stripe"))
        proc = self.loop("recall", "--query", "billing")
        self.assertEqual(0, proc.returncode, proc.stderr)
        self.assertIn("billing moved to Stripe", proc.stdout)
        self.assertFalse((self.ws / "plan" / "SESSION_RECALL.md").exists())
        self.assertFalse((self.ws / "state.db").exists())


if __name__ == "__main__":
    unittest.main()
