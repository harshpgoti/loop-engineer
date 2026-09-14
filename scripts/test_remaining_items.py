"""Tokens and phases in the trace, acceptance coverage, spec-silent diffs, external review,
the worker default, recall pointers, and the degraded exit report."""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class Repo(unittest.TestCase):
    TASKS = (
        "tasks:\n  - id: TASK-010\n    title: Cart total\n    status: review\n    files: [src/cart.py]\n"
        "    acceptance:\n      - \"AC-1: an empty cart totals 0\"\n      - \"AC-2: totals sum price times qty\"\n"
    )

    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-rem-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "src").mkdir()
        (self.ws / "tests").mkdir()
        (self.ws / "src" / "cart.py").write_text("def total(items):\n    return 0\n", encoding="utf-8")
        (self.ws / "tests" / "test_cart.py").write_text("def test_empty_cart_ac_1():\n    pass\n", encoding="utf-8")
        (self.ws / "TASKS.yml").write_text(self.TASKS, encoding="utf-8")
        (self.ws / "CONTEXT.md").write_text("# Context\n\nCart logic in `src/cart.py`.\n", encoding="utf-8")
        git(self.ws, "init", "-q")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "init")
        patcher = mock.patch.dict(os.environ, {"LOOP_NO_GH": "1", "LOOP_REVIEW_PROVIDER": "", "LOOP_COUNCIL_PROVIDER": ""})
        patcher.start()
        self.addCleanup(patcher.stop)


class AcceptanceCoverage(Repo):
    def test_unnamed_acceptance_id_is_a_gap(self) -> None:
        import feature_converge
        from task_context import parse_tasks

        gaps = feature_converge.acceptance_gaps(self.ws, parse_tasks(self.ws)[0])
        self.assertEqual(1, len(gaps))
        self.assertIn("AC-2", gaps[0])
        self.assertNotIn("AC-1,", gaps[0])

    def test_every_id_named_is_clean(self) -> None:
        import feature_converge
        from task_context import parse_tasks

        (self.ws / "tests" / "test_cart.py").write_text("# AC-1\n# AC-2 sums\n", encoding="utf-8")
        self.assertEqual([], feature_converge.acceptance_gaps(self.ws, parse_tasks(self.ws)[0]))


class SpecSilentDiff(Repo):
    def test_new_file_and_env_setting_are_reported(self) -> None:
        import plan_check

        (self.ws / "src" / "payments.py").write_text('import os\nKEY = os.environ["STRIPE_WEBHOOK_SECRET"]\n', encoding="utf-8")
        tokens = {f["token"]: f["kind"] for f in plan_check.check_diff(self.ws)}
        self.assertEqual("file", tokens.get("src/payments.py"))
        self.assertEqual("setting", tokens.get("STRIPE_WEBHOOK_SECRET"))

    def test_constraints_surface_it_as_medium(self) -> None:
        import constraints

        (self.ws / "src" / "payments.py").write_text('import os\nKEY = os.getenv("STRIPE_WEBHOOK_SECRET")\n', encoding="utf-8")
        spec_silent = [f for f in constraints.check(self.ws) if f["rule"] == "spec-silent"]
        self.assertTrue(spec_silent)
        self.assertTrue(all(f["severity"] == "medium" for f in spec_silent))


class ExternalReview(Repo):
    def config(self, command: str) -> None:
        (self.ws / "loop.local.yml").write_text(f"review:\n  provider: openai\n  command: {command}\n", encoding="utf-8")

    def test_review_runs_the_configured_command_with_the_diff(self) -> None:
        import external_review
        import verification

        (self.ws / "src" / "cart.py").write_text("def total(items):\n    return sum(i['price'] for i in items)\n", encoding="utf-8")
        self.config(f'"{sys.executable}" -c "import sys; d=sys.stdin.read(); print(\'Approve\' if \'AC-2\' in d and \'sum(\' in d else \'missing\')"')
        result = external_review.run(self.ws)
        self.assertEqual(0, result["exit_code"])
        self.assertIn("Approve", (self.ws / "plan" / "REVIEW.md").read_text(encoding="utf-8"))
        self.assertEqual("review", verification.records(self.ws)[-1]["kind"])

    def test_credential_in_the_diff_is_never_sent(self) -> None:
        import external_review

        (self.ws / "src" / "cart.py").write_text("KEY = 'AKIAABCDEFGHIJKLMNOP'\n", encoding="utf-8")
        self.config(f'"{sys.executable}" -c "print(1)"')
        with self.assertRaises(external_review.ReviewError):
            external_review.run(self.ws)

    def test_no_command_configured(self) -> None:
        import external_review

        with mock.patch("providers.ROOT", self.ws):
            with self.assertRaises(external_review.ReviewError):
                external_review.run(self.ws)


class WorkerDefault(Repo):
    def test_manifest_prints_the_enqueue_command_when_configured(self) -> None:
        import build_phase

        text = (self.ws / "TASKS.yml").read_text(encoding="utf-8").replace("status: review", "status: in_progress")
        (self.ws / "TASKS.yml").write_text(text, encoding="utf-8")
        (self.ws / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
        (self.ws / ".loop").mkdir()
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps({"worker": {"command": ["claude", "-p", "{prompt}"]}}), encoding="utf-8")
        block = build_phase.render_phase_block(self.ws)
        self.assertIn("loop worker enqueue TASK-010", block)
        self.assertIn("Build task TASK-010 only", block)


class TraceTokens(unittest.TestCase):
    def test_transcript_usage_counts_each_message_once(self) -> None:
        import hook_trace

        folder = Path(tempfile.mkdtemp(prefix="loop-tt-"))
        self.addCleanup(shutil.rmtree, folder, True)
        transcript = folder / "t.jsonl"
        usage = {"input_tokens": 2, "cache_read_input_tokens": 100, "output_tokens": 30}
        lines = [
            {"type": "assistant", "message": {"id": "m1", "usage": usage}},
            {"type": "assistant", "message": {"id": "m1", "usage": usage}},
            {"type": "assistant", "message": {"id": "m2", "usage": usage}},
            {"type": "user", "message": {"content": "hi"}},
        ]
        transcript.write_text("\n".join(json.dumps(line) for line in lines), encoding="utf-8")
        self.assertEqual({"input": 204, "output": 60, "turns": 2}, hook_trace.transcript_usage(str(transcript)))

    def test_summary_reports_tokens_duration_and_phases(self) -> None:
        import trace_log

        ws = Path(tempfile.mkdtemp(prefix="loop-ts-"))
        self.addCleanup(shutil.rmtree, ws, True)
        trace_log.span(ws, "loop.session.start", {"loop.build_phase": "implement"})
        trace_log.span(ws, "invoke_agent", {"gen_ai.usage.input_tokens": 500, "gen_ai.usage.output_tokens": 40})
        trace_log.span(ws, "invoke_agent", {"gen_ai.usage.input_tokens": 900, "gen_ai.usage.output_tokens": 70})
        trace_log.span(ws, "loop.session.end", {"loop.duration_s": 12.5})
        result = trace_log.summary(ws, trace_id="")
        self.assertEqual({"input": 900, "output": 70}, result["tokens"])
        self.assertEqual(12.5, result["duration_s"])
        self.assertIn("build_phase=implement", result["phases"])


class RecallPointers(unittest.TestCase):
    def test_manifest_recall_lines_are_pointers(self) -> None:
        import session_lifecycle

        ws = Path(tempfile.mkdtemp(prefix="loop-rp-"))
        self.addCleanup(shutil.rmtree, ws, True)
        (ws / "plan").mkdir()
        (ws / "plan" / "main_plan.md").write_text("# P\n\nplan\n", encoding="utf-8")
        recall = [{"id": 7, "created_at": "2026-09-01T10:00:00", "command": "/plan-loop", "title": "Chose Postgres", "body": "long prose " * 50}]
        text = session_lifecycle.render_manifest(ws, command="/plan-loop", tool=None, hits=1, auto_skills=[], recall=recall)
        self.assertIn("Chose Postgres - `loop session --id 7`", text)
        self.assertNotIn("long prose long prose", text)


class DegradedExitReport(unittest.TestCase):
    def test_exit_report_names_the_step(self) -> None:
        import degraded

        degraded.clear()
        self.addCleanup(degraded.clear)
        degraded.note("somewhere.step", RuntimeError("boom"))
        buffer = io.StringIO()
        with redirect_stderr(buffer), mock.patch.dict(os.environ, {"LOOP_QUIET_DEGRADED": ""}):
            degraded._report_at_exit()
        self.assertIn("somewhere.step (RuntimeError: boom)", buffer.getvalue())


if __name__ == "__main__":
    unittest.main()
