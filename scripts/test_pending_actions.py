"""Parked actions: an irreversible step waits for a person's approval, given one id at a time.

Covers interface 2 of the unattended safety floor (pending_writes.stage_action and friends),
worker merges that need an approved parked action instead of a typed token, and the
`loop pending` / `loop worker merge-*` command line round trip.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pending_writes as pw  # noqa: E402
from execution_runtime import ExecutionError, ExecutionRuntime  # noqa: E402

CLI = Path(__file__).with_name("loop_cli.py")
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_WORKSPACE")
TOKEN = "ghp_" + "Ab1" * 12
ACT_ID = re.compile(r"act-[0-9a-f]{12}")


def _clean_env() -> dict[str, str]:
    env = {key: value for key, value in os.environ.items() if key not in RUN_ENV}
    env.update(PYTHONIOENCODING="utf-8", LOOP_AUTO_UPDATE="off", PYTHONDONTWRITEBYTECODE="1")
    return env


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=True).stdout.strip()


def loop(*argv: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(CLI), *argv], text=True, capture_output=True, check=False,
                          encoding="utf-8", errors="replace", env=env or _clean_env())


class _Attended(unittest.TestCase):
    """Every case starts attended, whatever the shell running the suite has set."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, _clean_env(), clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # resolved, as the code resolves it: a runner's temp folder can be an 8.3 short name (RUNNER~1)
        self.ws = Path(self.tmp.name).resolve() / "ws"
        self.ws.mkdir()

    def stage(self, **overrides: object) -> dict:
        fields = {"action": "deploy", "subject": "staging", "binding": pw.action_binding("chain-1", "staging", "fp1"),
                  "command": "loop verify stage deploy --env staging", "reason": "ship words in the request",
                  "evidence": ["verify-12"], "run_id": ""}
        fields.update(overrides)
        return pw.stage_action(self.ws, **fields)

    def at(self, moment: datetime):
        return mock.patch.object(pw, "_now", return_value=moment.isoformat())


class StageAndDedupe(_Attended):
    def test_stage_writes_the_record_shape_under_pending_actions(self) -> None:
        t0 = datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc)
        with self.at(t0):
            record = self.stage(run_id="nightly-20261210T0900Z")
        self.assertRegex(record["id"], r"^act-[0-9a-f]{12}$")
        path = pw.pending_actions_dir(self.ws) / f"{record['id']}.json"
        self.assertEqual(path, self.ws / ".loop" / "pending" / "actions" / f"{record['id']}.json")
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(on_disk, record)
        self.assertEqual(
            {"id", "kind", "action", "subject", "binding", "command", "reason", "evidence", "run_id", "status",
             "created_at", "expires_at"}, set(on_disk))
        self.assertEqual(("action", "proposed", ["verify-12"]), (on_disk["kind"], on_disk["status"], on_disk["evidence"]))
        self.assertEqual("nightly-20261210T0900Z", on_disk["run_id"])
        self.assertEqual(t0 + timedelta(days=pw.ACTION_TTL_DAYS), datetime.fromisoformat(on_disk["expires_at"]))

    def test_binding_is_sha256_of_the_unit_separated_parts(self) -> None:
        expected = sha256("\x1f".join(("run-1", "abc", "main")).encode("utf-8")).hexdigest()[:16]
        self.assertEqual(expected, pw.action_binding("run-1", "abc", "main"))
        self.assertNotEqual(pw.action_binding("run-1", "abc", "main"), pw.action_binding("run-1", "abd", "main"))
        self.assertNotEqual(pw.action_binding("a\x1fb", "c"), pw.action_binding("a", "b\x1fc", "x"))

    def test_an_open_record_is_returned_instead_of_a_copy(self) -> None:
        first = self.stage()
        self.assertEqual(first["id"], self.stage(reason="asked again")["id"])
        pw.approve_action(self.ws, first["id"])
        self.assertEqual(first["id"], self.stage()["id"], "an approved, unexpired record is still open")
        other = self.stage(binding=pw.action_binding("chain-1", "staging", "fp2"))
        self.assertNotEqual(first["id"], other["id"])
        self.assertEqual(2, len(list(pw.pending_actions_dir(self.ws).glob("act-*.json"))))

    def test_a_closed_record_does_not_dedupe(self) -> None:
        first = self.stage()
        pw.reject_action(self.ws, first["id"])
        again = self.stage()
        self.assertNotEqual(first["id"], again["id"])
        self.assertEqual("proposed", again["status"])

    def test_staging_is_allowed_while_unattended(self) -> None:
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "job-x"}):
            record = self.stage(run_id="job-x")
        self.assertEqual("proposed", record["status"])

    def test_unknown_action_name_and_empty_binding_are_refused(self) -> None:
        with self.assertRaises(pw.PendingError):
            self.stage(action="merge")
        with self.assertRaises(pw.PendingError):
            self.stage(binding="")

    def test_credential_values_never_reach_the_disk(self) -> None:
        record = self.stage(command=f"curl -H 'Authorization: token {TOKEN}' https://example.test/deploy",
                            reason=f"key {TOKEN} came from the request", evidence=[f"log mentions {TOKEN}"])
        text = (pw.pending_actions_dir(self.ws) / f"{record['id']}.json").read_text(encoding="utf-8")
        self.assertNotIn(TOKEN, text)
        self.assertIn("[redacted github token]", text)
        self.assertIn("https://example.test/deploy", record["command"])


class Expiry(_Attended):
    T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)

    def test_a_proposed_record_expires_after_the_ttl(self) -> None:
        with self.at(self.T0):
            record = self.stage()
        with self.at(self.T0 + timedelta(days=pw.ACTION_TTL_DAYS) - timedelta(minutes=1)):
            self.assertEqual("proposed", pw.list_actions(self.ws)[0]["status"])
        later = self.T0 + timedelta(days=pw.ACTION_TTL_DAYS, minutes=1)
        with self.at(later):
            self.assertEqual("expired", pw.list_actions(self.ws)[0]["status"])
            self.assertEqual([record["id"]], [row["id"] for row in pw.list_actions(self.ws, status="expired")])
            with self.assertRaisesRegex(pw.PendingError, "expired"):
                pw.approve_action(self.ws, record["id"])
            fresh = self.stage()
        self.assertNotEqual(record["id"], fresh["id"])
        stored = json.loads((pw.pending_actions_dir(self.ws) / f"{record['id']}.json").read_text(encoding="utf-8"))
        self.assertEqual("proposed", stored["status"], "expiry is computed, never written")

    def test_an_approved_record_past_expiry_is_not_usable(self) -> None:
        with self.at(self.T0):
            record = self.stage()
            pw.approve_action(self.ws, record["id"])
            self.assertIsNotNone(pw.approved_action(self.ws, action="deploy", subject="staging", binding=record["binding"]))
        with self.at(self.T0 + timedelta(days=8)):
            self.assertIsNone(pw.approved_action(self.ws, action="deploy", subject="staging", binding=record["binding"]))
            self.assertEqual("expired", pw.list_actions(self.ws)[0]["status"])

    def test_list_is_newest_first(self) -> None:
        with self.at(self.T0):
            old = self.stage(subject="staging")
        with self.at(self.T0 + timedelta(hours=1)):
            new = self.stage(subject="prod", binding="b2")
        self.assertEqual([new["id"], old["id"]], [row["id"] for row in pw.list_actions(self.ws)])


class ApproveOneAtATime(_Attended):
    def test_approve_then_complete_is_single_use(self) -> None:
        record = self.stage()
        approved = pw.approve_action(self.ws, record["id"])
        self.assertEqual("approved", approved["status"])
        self.assertIn("approved_at", approved)
        match = pw.approved_action(self.ws, action="deploy", subject="staging", binding=record["binding"])
        self.assertEqual(record["id"], match["id"])
        self.assertIsNone(pw.approved_action(self.ws, action="deploy", subject="prod", binding=record["binding"]))
        self.assertIsNone(pw.approved_action(self.ws, action="deploy", subject="staging", binding="other"))
        done = pw.complete_action(self.ws, record["id"], evidence="verify-99")
        self.assertEqual("done", done["status"])
        self.assertIn("done_at", done)
        self.assertIn("verify-99", done["evidence"])
        self.assertIsNone(pw.approved_action(self.ws, action="deploy", subject="staging", binding=record["binding"]))
        with self.assertRaisesRegex(pw.PendingError, "only a proposed action"):
            pw.approve_action(self.ws, record["id"])
        with self.assertRaisesRegex(pw.PendingError, "cannot be rejected"):
            pw.reject_action(self.ws, record["id"])

    def test_complete_needs_an_approved_record(self) -> None:
        record = self.stage()
        with self.assertRaises(pw.PendingError):
            pw.complete_action(self.ws, record["id"])

    def test_unknown_and_path_like_ids_are_refused(self) -> None:
        for bad in ("act-000000000000", "../../etc/passwd", "act-../x", ""):
            with self.subTest(bad=bad), self.assertRaisesRegex(pw.PendingError, "unknown action"):
                pw.approve_action(self.ws, bad)

    def test_approve_is_refused_while_unattended_by_the_env_flag(self) -> None:
        record = self.stage()
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "nightly-x"}):
            with self.assertRaisesRegex(pw.PendingError, r"unattended run \(run nightly-x\)"):
                pw.approve_action(self.ws, record["id"])
            with self.assertRaisesRegex(pw.PendingError, "unattended"):
                pw.approve_pending(self.ws, write_id=record["id"])
            with self.assertRaisesRegex(pw.PendingError, "unattended"):
                pw.approve_pending(self.ws, approve_all=True)
        self.assertEqual("proposed", pw.list_actions(self.ws)[0]["status"])

    def test_approve_is_refused_by_an_unattended_session_file(self) -> None:
        record = self.stage()
        (self.ws / ".loop" / "session.json").write_text(json.dumps({"mode": "unattended"}), encoding="utf-8")
        with self.assertRaisesRegex(pw.PendingError, "unattended"):
            pw.approve_action(self.ws, record["id"])

    def test_approve_all_never_approves_an_action(self) -> None:
        record = self.stage()
        pw.stage_memory_write(self.ws, target="memory", action="append", content="- a durable note", reason="r")
        results = pw.approve_pending(self.ws, approve_all=True)
        self.assertTrue(any(line.startswith("approved memory write") for line in results), results)
        self.assertIn("skipped 1 parked action(s)", results[-1])
        self.assertEqual("proposed", pw.list_actions(self.ws)[0]["status"])
        self.assertEqual([record["id"]], [item["id"] for item in pw.list_pending(self.ws)])
        only_actions = pw.approve_pending(self.ws, approve_all=True, kind="action")
        self.assertEqual(1, len(only_actions))
        self.assertTrue(only_actions[0].startswith("skipped 1 parked action(s)"), only_actions)
        self.assertEqual("proposed", pw.list_actions(self.ws)[0]["status"])

    def test_approve_pending_with_an_act_id_routes_to_approve_action(self) -> None:
        record = self.stage()
        results = pw.approve_pending(self.ws, write_id=record["id"])
        self.assertEqual(1, len(results))
        self.assertIn(record["command"], results[0])
        self.assertEqual("approved", pw.list_actions(self.ws)[0]["status"])
        self.assertEqual([], pw.approve_pending(self.ws, write_id=record["id"], kind="memory"))

    def test_list_pending_shows_open_actions_and_dedupe_keeps_them(self) -> None:
        first = self.stage()
        second = self.stage(subject="prod", binding="b2")
        done = self.stage(subject="dev", binding="b3")
        pw.approve_action(self.ws, done["id"])
        pw.complete_action(self.ws, done["id"])
        listed = {item["id"]: item for item in pw.list_pending(self.ws)}
        self.assertEqual({first["id"], second["id"]}, set(listed))
        self.assertEqual({"action"}, {item["kind"] for item in listed.values()})
        self.assertEqual([], pw.dedupe_pending(self.ws))
        self.assertEqual(2, len(pw.list_pending(self.ws)))

    def test_reject_by_id_keeps_the_record_for_the_report(self) -> None:
        record = self.stage()
        self.assertEqual([f"rejected action {record['id']} (deploy staging)"], pw.reject_pending(self.ws, write_id=record["id"]))
        self.assertEqual([], pw.list_pending(self.ws))
        self.assertEqual("rejected", pw.list_actions(self.ws)[0]["status"])


class _WorkerRepo(_Attended):
    def setUp(self) -> None:
        super().setUp()
        base = Path(self.tmp.name)
        self.repo = base / "repo"
        self.data = base / "workspace" / ".loop-engineer"
        self.repo.mkdir(parents=True)
        self.data.mkdir(parents=True)
        git(self.repo, "init")
        git(self.repo, "config", "user.email", "loop@example.test")
        git(self.repo, "config", "user.name", "Loop Test")
        (self.repo / "README.md").write_text("base\n", encoding="utf-8")
        git(self.repo, "add", "README.md")
        git(self.repo, "commit", "-m", "base")
        self.branch = git(self.repo, "rev-parse", "--abbrev-ref", "HEAD")
        self.runtime = ExecutionRuntime(self.data)

    def ready_delivery(self, task: str, mode: str = "local-only") -> dict:
        delivery = self.runtime.prepare(task, "delivery", self.repo, task, ["land"], delivery_mode=mode, executor="builder")
        self.commit_and_review(delivery, "change\n")
        return delivery

    def commit_and_review(self, delivery: dict, text: str) -> str:
        worktree = Path(delivery["worktree"])
        (worktree / "README.md").write_text(text, encoding="utf-8")
        git(worktree, "commit", "-am", text.strip())
        validation = self.runtime.start_validation(delivery["run_id"], "reviewer")
        self.runtime.submit_validation(validation["run_id"], "pass", "pass", "pass")
        return git(worktree, "rev-parse", "HEAD")

    def park(self, delivery: dict, **kwargs: str) -> str:
        with self.assertRaisesRegex(ExecutionError, r"merge needs a person's approval: loop pending approve act-") as parked:
            self.runtime.merge_local(delivery["run_id"], self.branch, **kwargs)
        return ACT_ID.search(str(parked.exception)).group(0)

    def merges(self) -> list[dict]:
        return [row for row in pw.list_actions(self.data) if row["action"] == "worker-merge"]


class WorkerMergeLocal(_WorkerRepo):
    def test_merge_parks_then_lands_once_approved_and_the_approval_is_single_use(self) -> None:
        delivery = self.ready_delivery("TASK-PARK")
        base = git(self.repo, "rev-parse", "HEAD")
        action_id = self.park(delivery)
        self.assertEqual(action_id, self.park(delivery), "a retried merge reuses the parked record")
        self.assertEqual(base, git(self.repo, "rev-parse", "HEAD"))
        record = self.merges()[0]
        self.assertEqual((delivery["run_id"], "proposed"), (record["subject"], record["status"]))
        self.assertEqual(f"loop worker merge-local {delivery['run_id']} --target {self.branch}", record["command"])
        pw.approve_action(self.data, action_id)
        head = self.runtime.merge_local(delivery["run_id"], self.branch)
        self.assertEqual(head, git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual("done", self.merges()[0]["status"])
        self.assertNotEqual(action_id, self.park(delivery), "a done approval never lands a second time")

    def test_a_moved_head_voids_the_approval(self) -> None:
        delivery = self.ready_delivery("TASK-MOVED")
        base = git(self.repo, "rev-parse", "HEAD")
        first = self.park(delivery)
        pw.approve_action(self.data, first)
        self.commit_and_review(delivery, "moved after approval\n")
        second = self.park(delivery, approval=first)
        self.assertNotEqual(first, second)
        self.assertEqual(base, git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual({"approved", "proposed"}, {row["status"] for row in self.merges()})

    def test_refused_unattended_even_with_a_valid_approved_id(self) -> None:
        delivery = self.ready_delivery("TASK-UNATTENDED")
        base = git(self.repo, "rev-parse", "HEAD")
        action_id = self.park(delivery)
        pw.approve_action(self.data, action_id)
        before = sorted(path.name for path in pw.pending_actions_dir(self.data).iterdir())
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1", "LOOP_RUN_ID": "next-tasks-x"}):
            with self.assertRaisesRegex(ExecutionError, "refused in an unattended run"):
                self.runtime.merge_local(delivery["run_id"], self.branch, approval=action_id)
        self.assertEqual(base, git(self.repo, "rev-parse", "HEAD"))
        # the approval is left as it was; the only new record is the note the refusal parks, which approves nothing
        after = sorted(path.name for path in pw.pending_actions_dir(self.data).iterdir())
        self.assertEqual(before, [name for name in after if name in before])
        added = [row for row in pw.list_actions(self.data) if f"{row['id']}.json" not in before]
        self.assertEqual([(row["action"], row["status"], row["run_id"]) for row in added],
                         [("other", "proposed", "next-tasks-x")])
        self.assertEqual("approved", self.merges()[0]["status"])
        self.assertEqual([action_id], [row["id"] for row in self.merges()])

    def test_refused_unattended_stages_nothing(self) -> None:
        delivery = self.ready_delivery("TASK-UNATTENDED-FIRST")
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):
            with self.assertRaisesRegex(ExecutionError, "refused in an unattended run"):
                self.runtime.merge_local(delivery["run_id"], self.branch)
        self.assertEqual([], self.merges())

    def test_the_typed_approve_token_is_refused_and_says_what_replaced_it(self) -> None:
        delivery = self.ready_delivery("TASK-TOKEN")
        base = git(self.repo, "rev-parse", "HEAD")
        token = f"approve:{delivery['run_id']}"
        with self.assertRaisesRegex(ExecutionError, r"no longer accepted.*approval id replaced it"):
            self.runtime.merge_local(delivery["run_id"], self.branch, approval=token)
        pw.approve_action(self.data, self.merges()[0]["id"])
        with self.assertRaisesRegex(ExecutionError, r"no longer accepted: the approval is now the parked action act-"):
            self.runtime.merge_local(delivery["run_id"], self.branch, approval=token)
        with self.assertRaisesRegex(ExecutionError, "is not the approved action"):
            self.runtime.merge_local(delivery["run_id"], self.branch, approval="act-000000000000")
        self.assertEqual(base, git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual("approved", self.merges()[0]["status"])


class WorkerMergeGithub(_WorkerRepo):
    def fake_gh(self, head: str) -> tuple[list[str], Path]:
        calls = Path(self.tmp.name) / "gh_calls.jsonl"
        script = Path(self.tmp.name) / "fake_gh.py"
        script.write_text(
            "import json, sys\n"
            f"open({str(calls)!r}, 'a', encoding='utf-8').write(json.dumps(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1:3] == ['pr', 'view']:\n"
            f"    print(json.dumps({{'headRefOid': {head!r}, 'state': 'OPEN', 'url': 'https://example.test/pr/7',"
            " 'statusCheckRollup': [{'conclusion': 'SUCCESS'}]}))\n",
            encoding="utf-8")
        return [sys.executable, str(script)], calls

    def calls(self, path: Path) -> list[list[str]]:
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []

    def test_github_merge_parks_lands_after_approval_and_is_refused_unattended(self) -> None:
        delivery = self.runtime.prepare("TASK-GH", "delivery", self.repo, "GH", ["land"], delivery_mode="direct-pr", executor="builder")
        head = self.commit_and_review(delivery, "pr change\n")
        gh, calls = self.fake_gh(head)
        with self.assertRaisesRegex(ExecutionError, "loop pending approve act-") as parked:
            self.runtime.merge_github(delivery["run_id"], "7", gh=gh)
        self.assertFalse(any(call[:2] == ["pr", "merge"] for call in self.calls(calls)))
        action_id = ACT_ID.search(str(parked.exception)).group(0)
        self.assertEqual(f"loop worker merge-github {delivery['run_id']} --pr 7", self.merges()[0]["command"])
        pw.approve_action(self.data, action_id)
        seen = len(self.calls(calls))
        with mock.patch.dict(os.environ, {"LOOP_UNATTENDED": "1"}):
            with self.assertRaisesRegex(ExecutionError, "refused in an unattended run"):
                self.runtime.merge_github(delivery["run_id"], "7", approval=action_id, gh=gh)
        self.assertEqual(seen, len(self.calls(calls)), "an unattended merge never reaches gh")
        self.assertEqual(head, self.runtime.merge_github(delivery["run_id"], "7", approval=action_id, gh=gh))
        self.assertIn(["pr", "merge", "7", "--merge", "--match-head-commit", head], self.calls(calls))
        self.assertEqual("done", self.merges()[0]["status"])


class Cli(_WorkerRepo):
    def test_pending_list_approve_reject_round_trip(self) -> None:
        keep = self.stage()
        drop = self.stage(subject="prod", binding="b2", command="loop verify stage deploy --env prod")
        pw.stage_memory_write(self.ws, target="memory", action="append", content="- a durable note", reason="r")
        ws = str(self.ws)
        listed = loop("--workspace", ws, "pending", "list")
        self.assertEqual(0, listed.returncode, listed.stderr)
        for expected in (keep["id"], "deploy staging [proposed, expires ", keep["expires_at"],
                         "command: loop verify stage deploy --env staging", f"approve: loop pending approve {keep['id']}"):
            self.assertIn(expected, listed.stdout)
        bulk = loop("--workspace", ws, "pending", "approve", "--all")
        self.assertEqual(0, bulk.returncode, bulk.stderr)
        self.assertIn("approved memory write", bulk.stdout)
        self.assertIn("skipped 2 parked action(s)", bulk.stdout)
        self.assertEqual({"proposed"}, {row["status"] for row in pw.list_actions(self.ws)})
        one = loop("--workspace", ws, "pending", "approve", keep["id"])
        self.assertEqual(0, one.returncode, one.stderr)
        self.assertIn(f"approved action {keep['id']}", one.stdout)
        again = loop("--workspace", ws, "pending", "approve", keep["id"])
        self.assertEqual(1, again.returncode)
        self.assertIn("only a proposed action", again.stderr)
        rejected = loop("pending", "reject", drop["id"], "--workspace", ws)
        self.assertEqual(0, rejected.returncode, rejected.stderr)
        statuses = {row["id"]: row["status"] for row in pw.list_actions(self.ws)}
        self.assertEqual({keep["id"]: "approved", drop["id"]: "rejected"}, statuses)
        after = loop("--workspace", ws, "pending", "list")
        self.assertIn(f"{keep['id']} deploy staging [approved", after.stdout)
        self.assertNotIn(drop["id"], after.stdout)

    def test_every_pending_approve_is_refused_while_unattended(self) -> None:
        record = self.stage()
        env = dict(_clean_env(), LOOP_UNATTENDED="1", LOOP_RUN_ID="nightly-y")
        for argv in (["pending", "approve", record["id"]], ["pending", "approve", "--all"],
                     ["pending", "approve", "--all", "--kind", "memory"]):
            with self.subTest(argv=argv):
                result = loop("--workspace", str(self.ws), *argv, env=env)
                self.assertEqual(2, result.returncode, result.stdout)
                self.assertIn("refused in an unattended run (run nightly-y)", result.stderr)
        self.assertEqual("proposed", pw.list_actions(self.ws)[0]["status"])

    def test_worker_merge_local_without_approval_parks_then_lands(self) -> None:
        delivery = self.ready_delivery("TASK-CLI-MERGE")
        data = str(self.data)
        first = loop("worker", "merge-local", delivery["run_id"], "--target", self.branch, "--workspace", data)
        self.assertEqual(2, first.returncode, first.stdout + first.stderr)
        self.assertIn("merge needs a person's approval: loop pending approve act-", first.stdout)
        action_id = ACT_ID.search(first.stdout).group(0)
        approved = loop("--workspace", data, "pending", "approve", action_id)
        self.assertEqual(0, approved.returncode, approved.stderr)
        landed = loop("worker", "merge-local", delivery["run_id"], "--target", self.branch, "--approval", action_id,
                      "--workspace", data)
        self.assertEqual(0, landed.returncode, landed.stdout + landed.stderr)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), json.loads(landed.stdout)["head"])


if __name__ == "__main__":
    unittest.main()
