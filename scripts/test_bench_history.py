"""bench_history.py: the history is the chain-bench snapshots in the folder, whatever else is kept beside them."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import bench_history  # noqa: E402

DAY = 86400
FIRST = 1_790_000_000

# What the token benchmark keeps in the same folder (benchmarks/token_*.json, benchmarks/workspace_*.json).
TOKEN_RESULT = {"version": 1, "sessions": [{"run": {"model": "opus", "cost_usd": 1.1}}]}
WORKSPACE_PROFILE = {"version": 1, "tokens": "estimate: bytes / 4", "session_start": {"core_tokens": 3165}, "disk": {}}


def snapshot(stamp: int, skills: int, commands: int = 3, roles: int = 2) -> dict:
    """A snapshot as chain_bench.py writes it: the counts at the top, beside the time it was taken."""
    return {"version": 1, "timestamp": stamp, "skills": {"skills_total": skills},
            "commands": {"commands_total": commands}, "roles": {"roles_total": roles}}


class History(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "benchmarks"
        self.dir.mkdir()

    def write(self, name: str, data: object) -> None:
        (self.dir / name).write_text(json.dumps(data), encoding="utf-8")

    def test_other_json_in_the_folder_is_not_history(self) -> None:
        self.write("2026-09-01.json", [snapshot(FIRST, 5)])
        self.write("token_after.json", TOKEN_RESULT)
        self.write("workspace_after.json", WORKSPACE_PROFILE)
        self.write("mixed.json", [{"note": "no time on it"}, snapshot(FIRST + DAY, 6), "words", 7])
        (self.dir / "cut-short.json").write_text("{", encoding="utf-8")

        history = bench_history._load_history(self.dir)

        self.assertEqual([row["timestamp"] for row in history], [FIRST, FIRST + DAY])

    def test_only_a_number_is_a_time(self) -> None:
        for stamp in (True, "1790000000", None, [FIRST]):
            self.assertFalse(bench_history._is_snapshot({"timestamp": stamp}), stamp)
        self.assertFalse(bench_history._is_snapshot([snapshot(FIRST, 1)]))
        self.assertTrue(bench_history._is_snapshot({"timestamp": FIRST}))
        self.assertTrue(bench_history._is_snapshot({"timestamp": FIRST + 0.5}))

    def test_the_diff_compares_snapshots_not_the_last_file_by_name(self) -> None:
        # CI runs this on every push to main. The token benchmark's files sort after every date, so the last
        # file by name is one of them, and the diff stopped there on a missing 'timestamp'.
        self.write("2026-09-01.json", [snapshot(FIRST, 5)])
        self.write("2026-11-01.json", [snapshot(FIRST + 60 * DAY, 8, commands=4)])
        self.write("token_after.json", TOKEN_RESULT)
        self.write("workspace_baseline.json", WORKSPACE_PROFILE)

        text = bench_history._diff(self.dir, since_days=30)

        self.assertIn("| skills_total | 5 | 8 | +3 |", text)
        self.assertIn("| commands_total | 3 | 4 | +1 |", text)
        self.assertIn("| roles_total | 2 | 2 | +0 |", text)
        self.assertEqual(text.count("| skills_total |"), 1, text)

    def test_one_snapshot_beside_other_files_is_too_few_to_diff(self) -> None:
        self.write("2026-09-01.json", [snapshot(FIRST, 5)])
        self.write("token_after.json", TOKEN_RESULT)
        self.write("workspace_baseline.json", WORKSPACE_PROFILE)

        self.assertIn("Not enough snapshots", bench_history._diff(self.dir, since_days=30))

    def test_counts_kept_under_signals_still_diff(self) -> None:
        self.write("2026-09-01.json", [{"timestamp": FIRST, "signals": {"skills": {"skills_total": 4}}}])
        self.write("2026-11-01.json", [snapshot(FIRST + 60 * DAY, 9)])

        self.assertIn("| skills_total | 4 | 9 | +5 |", bench_history._diff(self.dir, since_days=30))

    def test_append_writes_snapshots_only(self) -> None:
        self.write("token_after.json", TOKEN_RESULT)
        self.write("workspace_after.json", WORKSPACE_PROFILE)

        out = bench_history._append(self.dir, snapshot(FIRST, 9), kind="release")
        self.assertEqual([(row["timestamp"], row["kind"]) for row in json.loads(out.read_text(encoding="utf-8"))],
                         [(FIRST, "release")])

        # The day's file once took in whatever else was in the folder; a later append leaves that behind.
        out.write_text(json.dumps([TOKEN_RESULT, snapshot(FIRST, 9)]), encoding="utf-8")
        bench_history._append(self.dir, snapshot(FIRST + 60, 9))
        self.assertEqual([row["timestamp"] for row in json.loads(out.read_text(encoding="utf-8"))],
                         [FIRST, FIRST + 60])


if __name__ == "__main__":
    unittest.main()
