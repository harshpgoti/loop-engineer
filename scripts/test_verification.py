"""Verification ledger, the done gate, impacted tests, the build router gate, hooks, and the hook installer."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import verification as v  # noqa: E402

PASS = f'"{sys.executable}" -c "import sys; sys.exit(0)"'
FAIL = f'"{sys.executable}" -c "import sys; sys.exit(3)"'

TASKS = """tasks:
  - id: TASK-001
    title: Import one claim
    phase: implement
    status: review
    priority: P1
    acceptance:
      - a user sees one imported claim
  - id: TASK-002
    title: Next
    status: pending
"""


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class Repo(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-verify-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "src").mkdir()
        (self.ws / "tests").mkdir()
        (self.ws / "src" / "claims.py").write_text("def load():\n    return 1\n", encoding="utf-8")
        (self.ws / "tests" / "test_claims.py").write_text("from src.claims import load\n", encoding="utf-8")
        (self.ws / "tests" / "test_other.py").write_text("import os\n", encoding="utf-8")
        (self.ws / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
        (self.ws / "TASKS.yml").write_text(TASKS, encoding="utf-8")
        self.config(PASS)
        git(self.ws, "init", "-q")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "init")

    def config(self, command: str, **extra: str) -> None:
        (self.ws / ".loop").mkdir(exist_ok=True)
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps({"test": {"command": command, **extra}}), encoding="utf-8")

    def run_tests(self, **kw) -> dict:
        with redirect_stdout(io.StringIO()):
            return v.run_tests(self.ws, **kw)


class Ledger(Repo):
    def test_nothing_recorded_is_not_verified(self) -> None:
        self.assertFalse(v.status(self.ws)["verified"])

    def test_green_run_verifies_current_source(self) -> None:
        entry = self.run_tests()
        self.assertTrue(entry["passed"])
        self.assertTrue(v.status(self.ws)["verified"])

    def test_source_change_invalidates_and_revert_restores(self) -> None:
        self.run_tests()
        src = self.ws / "src" / "claims.py"
        original = src.read_text(encoding="utf-8")
        src.write_text(original + "# changed\n", encoding="utf-8")
        self.assertFalse(v.status(self.ws)["verified"])
        src.write_text(original, encoding="utf-8")
        self.assertTrue(v.status(self.ws)["verified"])

    def test_committing_tested_content_keeps_verification(self) -> None:
        (self.ws / "src" / "claims.py").write_text("def load():\n    return 2\n", encoding="utf-8")
        self.run_tests()
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "change")
        self.assertTrue(v.status(self.ws)["verified"])

    def test_state_file_writes_do_not_invalidate(self) -> None:
        self.run_tests()
        (self.ws / "HANDOFF.md").write_text("# Handoff\n", encoding="utf-8")
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "BUILD_CONTEXT.md").write_text("x", encoding="utf-8")
        self.assertTrue(v.status(self.ws)["verified"])

    def test_failing_run_is_recorded_and_not_verified(self) -> None:
        self.config(FAIL)
        entry = self.run_tests()
        self.assertFalse(entry["passed"])
        self.assertEqual(3, entry["exit_code"])
        self.assertIn("failed", v.status(self.ws)["reason"])

    def test_missing_config_raises(self) -> None:
        (self.ws / ".loop" / "dev_config.json").unlink()
        with self.assertRaises(v.VerificationError):
            v.run_tests(self.ws)


class DoneGate(Repo):
    def test_done_refused_without_green_run(self) -> None:
        with self.assertRaises(v.VerificationError):
            v.mark_done(self.ws, "TASK-001")

    def test_done_cites_the_green_run(self) -> None:
        entry = self.run_tests(task="TASK-001")
        result = v.mark_done(self.ws, "TASK-001")
        text = (self.ws / "TASKS.yml").read_text(encoding="utf-8")
        self.assertEqual(entry["id"], result["verified_by"])
        self.assertIn(f"    verified_by: {entry['id']}", text)
        self.assertIn("    status: done", text)
        self.assertIn("      - a user sees one imported claim", text)
        self.assertIn("  - id: TASK-002\n    title: Next\n    status: pending", text)

    def test_waiver_is_recorded_verbatim(self) -> None:
        result = v.mark_done(self.ws, "TASK-001", waiver="no database in CI")
        self.assertFalse(result["verified"])
        self.assertIn('verified_by: "waived - no database in CI"', (self.ws / "TASKS.yml").read_text(encoding="utf-8"))
        self.assertEqual("waiver", v.records(self.ws)[-1]["kind"])

    def test_unknown_task(self) -> None:
        self.run_tests()
        with self.assertRaises(v.VerificationError):
            v.mark_done(self.ws, "TASK-999")


class Impacted(Repo):
    def test_changed_source_selects_its_tests(self) -> None:
        (self.ws / "src" / "claims.py").write_text("def load():\n    return 5\n", encoding="utf-8")
        self.assertEqual(["src/claims.py"], v.changed_files(self.ws))
        self.assertEqual(["tests/test_claims.py"], v.impacted_tests(self.ws))

    def test_reference_by_module_name(self) -> None:
        (self.ws / "tests" / "test_import_flow.py").write_text("from src import claims\n", encoding="utf-8")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "t")
        self.assertIn("tests/test_import_flow.py", v.impacted_tests(self.ws, ["src/claims.py"]))

    def test_test_path_detection(self) -> None:
        for rel in ("tests/x.py", "a/test_b.py", "web/app.test.ts", "web/app.spec.tsx", "pkg/foo_test.go", "src/AppTest.java"):
            self.assertTrue(v.is_test_path(rel), rel)
        for rel in ("src/app.py", "src/testing_utils.py", "docs/test-plan.md"):
            self.assertFalse(v.is_test_path(rel), rel)


class BuildRouter(Repo):
    def test_built_but_unverified_task_routes_to_test(self) -> None:
        import build_phase

        result = build_phase.compute_build_phase(self.ws)
        self.assertEqual("test", result["phase"], result["reason"])
        self.assertIn("not verified", result["reason"])

    def test_verified_task_routes_to_converge(self) -> None:
        import build_phase

        self.run_tests(task="TASK-001")
        self.assertEqual("converge", build_phase.compute_build_phase(self.ws)["phase"])

    def test_manifest_block_states_verification(self) -> None:
        import build_phase

        self.assertIn("Verification: NOT verified", build_phase.render_phase_block(self.ws))


class ProtectTests(Repo):
    def payload(self, rel: str) -> dict:
        return {"hook_event_name": "PreToolUse", "tool_name": "Edit", "cwd": str(self.ws),
                "tool_input": {"file_path": str(self.ws / rel)}}

    def set_status(self, status: str, **fields: str) -> None:
        v.set_task_fields(self.ws / "TASKS.yml", "TASK-001", {"status": status, **fields})

    def test_existing_test_blocked_during_active_task(self) -> None:
        import hook_protect_tests

        self.set_status("in_progress")
        ok, reason = hook_protect_tests.decide(self.payload("tests/test_claims.py"))
        self.assertFalse(ok)
        self.assertIn("TASK-001", reason)

    def test_new_test_allowed(self) -> None:
        import hook_protect_tests

        self.set_status("in_progress")
        (self.ws / "tests" / "test_new.py").write_text("x", encoding="utf-8")
        self.assertTrue(hook_protect_tests.decide(self.payload("tests/test_new.py"))[0])

    def test_named_by_task_allowed(self) -> None:
        import hook_protect_tests

        text = (self.ws / "TASKS.yml").read_text(encoding="utf-8").replace(
            "    status: review\n", "    status: in_progress\n    files: [tests/test_claims.py]\n")
        (self.ws / "TASKS.yml").write_text(text, encoding="utf-8")
        self.assertTrue(hook_protect_tests.decide(self.payload("tests/test_claims.py"))[0])

    def test_no_active_task_allowed(self) -> None:
        import hook_protect_tests

        self.assertTrue(hook_protect_tests.decide(self.payload("tests/test_claims.py"))[0])

    def test_override_env(self) -> None:
        import hook_protect_tests

        self.set_status("in_progress")
        with mock.patch.dict(os.environ, {"LOOP_ALLOW_TEST_EDIT": "1"}):
            self.assertTrue(hook_protect_tests.decide(self.payload("tests/test_claims.py"))[0])


class StopGate(Repo):
    def session(self, command: str = "/develop-product") -> None:
        (self.ws / ".loop" / "session.json").write_text(json.dumps({"command": command, "ended_at": None}), encoding="utf-8")

    def test_unverified_change_blocks_once(self) -> None:
        import hook_stop_gate

        self.session("C:/Program Files/Git/develop-product")
        (self.ws / "src" / "claims.py").write_text("def load():\n    return 9\n", encoding="utf-8")
        data = {"hook_event_name": "Stop", "cwd": str(self.ws)}
        self.assertFalse(hook_stop_gate.decide(data)[0])
        self.assertTrue(hook_stop_gate.decide(data)[0])

    def test_verified_change_allows(self) -> None:
        import hook_stop_gate

        self.session()
        (self.ws / "src" / "claims.py").write_text("def load():\n    return 9\n", encoding="utf-8")
        self.run_tests()
        self.assertTrue(hook_stop_gate.decide({"cwd": str(self.ws)})[0])

    def test_planning_session_allows(self) -> None:
        import hook_stop_gate

        self.session("/plan-loop")
        (self.ws / "src" / "claims.py").write_text("x = 1\n", encoding="utf-8")
        self.assertTrue(hook_stop_gate.decide({"cwd": str(self.ws)})[0])


class HookIO(unittest.TestCase):
    def test_cursor_stop_asks_to_continue_instead_of_exit_2(self) -> None:
        import hook_io

        out = io.StringIO()
        with redirect_stdout(out):
            code = hook_io.block({"hook_event_name": "stop", "cursor_version": "1"}, "run tests")
        self.assertEqual(0, code)
        self.assertEqual({"followup_message": "run tests"}, json.loads(out.getvalue()))

    def test_claude_block_is_exit_2(self) -> None:
        import hook_io

        with mock.patch("sys.stderr", new=io.StringIO()):
            self.assertEqual(2, hook_io.block({"hook_event_name": "PreToolUse"}, "no"))

    def test_file_path_from_either_shape(self) -> None:
        import hook_io

        self.assertEqual("a.py", hook_io.file_path({"tool_input": {"file_path": "a.py"}}))
        self.assertEqual("b.py", hook_io.file_path({"file_path": "b.py"}))
        self.assertEqual("c.py", hook_io.file_path({"tool_input": json.dumps({"path": "c.py"})}))


class Installer(unittest.TestCase):
    def setUp(self) -> None:
        self.project = Path(tempfile.mkdtemp(prefix="loop-hooks-")).resolve()
        self.addCleanup(shutil.rmtree, self.project, True)

    def test_claude_install_is_idempotent_and_keeps_user_hooks(self) -> None:
        import install_hooks

        settings = self.project / ".claude" / "settings.json"
        settings.parent.mkdir()
        user = {"hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "mine.sh"}]}]},
                "permissions": {"allow": ["Bash(ls)"]}}
        settings.write_text(json.dumps(user), encoding="utf-8")
        install_hooks.apply("claude", self.project)
        install_hooks.apply("claude", self.project)
        data = json.loads(settings.read_text(encoding="utf-8"))
        commands = [h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]]
        self.assertEqual(1, sum("hook_protect_tests.py" in c for c in commands))
        self.assertIn("mine.sh", commands)
        self.assertEqual(["Bash(ls)"], data["permissions"]["allow"])
        self.assertIn("Stop", data["hooks"])
        install_hooks.apply("claude", self.project, remove=True)
        data = json.loads(settings.read_text(encoding="utf-8"))
        self.assertEqual(["mine.sh"], [h["command"] for g in data["hooks"]["PreToolUse"] for h in g["hooks"]])
        self.assertNotIn("Stop", data["hooks"])

    def test_cursor_install(self) -> None:
        import install_hooks

        install_hooks.apply("cursor", self.project)
        data = json.loads((self.project / ".cursor" / "hooks.json").read_text(encoding="utf-8"))
        self.assertEqual(1, data["version"])
        self.assertEqual({"preToolUse", "stop", "postToolUse"}, set(data["hooks"]))


class TraceLog(unittest.TestCase):
    def test_span_redacts_and_summarizes(self) -> None:
        import trace_log

        ws = Path(tempfile.mkdtemp(prefix="loop-trace-")).resolve()
        self.addCleanup(shutil.rmtree, ws, True)
        trace_log.span(ws, "execute_tool", {"gen_ai.tool.name": "Bash", "loop.command": trace_log.redact("curl -H 'token: abc123'")})
        rows = trace_log.read(ws)
        self.assertEqual(1, len(rows))
        self.assertNotIn("abc123", json.dumps(rows))
        self.assertEqual({"Bash": 1}, trace_log.summary(ws, trace_id="")["tools"])


if __name__ == "__main__":
    unittest.main()
