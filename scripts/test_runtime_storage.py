"""Storage rules at the session, tool, verification and feature seams."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import constraints
import feature_paths
import safeguard_hook
import session_lifecycle as life
import verification


class RuntimeStorage(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.product = Path(tmp.name).resolve()
        self.ws = self.product / ".loop-engineer"
        self.state = self.ws / ".loop"
        self.state.mkdir(parents=True)
        self.enterContext(patch.dict(os.environ, {"LOOP_AUTO_UPDATE": "off",
                                                 "LOOP_ENGINEER_HOME": str(self.product / "home")}))
        self.enterContext(patch("providers.load", return_value=({}, "")))

    def start(self):
        result = life.session_start(self.ws, command="/ask-loop", skip_recall=True)
        # The manifest: the page session start prints, or the file a workspace from before the one record keeps.
        return result.get("page") or (self.ws / "plan/SESSION_MANIFEST.md").read_text(encoding="utf-8")

    def test_gate_survives_restart_and_never_purges_a_legacy_checkout(self):
        old = self.state / "old-project"
        old.mkdir()
        keep = old / "notes.md"
        keep.write_bytes(b"keep")
        self.assertIn("loop scratch", self.start())
        self.assertFalse(any(f["rule"] == "runtime-storage" for f in constraints.check(self.ws)))
        leak = self.state / "arbitrary-new-folder"
        leak.mkdir()
        other = self.product / ".loop" / "review.md"
        other.parent.mkdir()
        other.write_bytes(b"keep")
        result = life.session_end(self.ws, command="/ask-loop", summary="done")
        self.assertIn("unmanaged", " ".join(result["actions"]))
        self.assertIn("unmanaged", self.start())
        findings = [f for f in constraints.check(self.ws) if f["rule"] == "runtime-storage"]
        self.assertTrue(findings)
        self.assertEqual(findings[0]["severity"], "high")
        with self.assertRaisesRegex(verification.VerificationError, "unmanaged"):
            verification.mark_done(self.ws, "TASK-1", waiver="no test harness")
        self.assertEqual(keep.read_bytes(), b"keep")
        self.assertEqual(other.read_bytes(), b"keep")
        leak.rmdir()
        other.unlink()
        self.assertFalse(any(f["rule"] == "runtime-storage" for f in constraints.check(self.ws)))

    def test_commands_use_unique_disposable_scratch_on_success_and_failure(self):
        for code in (0, 7):
            args = [sys.executable, str(SCRIPTS / "loop_cli.py"), "--workspace", str(self.ws),
                    "scratch", "--", sys.executable, "-c",
                    "import os, pathlib, sys; p=pathlib.Path(os.environ['LOOP_SCRATCH']); "
                    "print(p); (p/'review.md').write_text('ok'); sys.exit(" + str(code) + ")"]
            result = subprocess.run(args, cwd=self.product, capture_output=True, text=True)
            self.assertEqual(code, result.returncode, result.stderr)
            scratch = Path(result.stdout.strip())
            self.assertTrue(scratch.is_absolute())
            self.assertFalse(scratch.is_relative_to(self.ws))
            self.assertFalse(scratch.exists())
        self.assertEqual([], list(self.state.iterdir()))

    def test_loop_test_supplies_scratch_and_preserves_result(self):
        command = f'"{sys.executable}" -c "import os; print(os.environ[\'LOOP_SCRATCH\'])"'
        (self.state / "dev_config.json").write_text(json.dumps({"test": {"command": command}}))
        run = verification.run_tests(self.ws, echo=False)
        self.assertTrue(run["passed"], run["output_tail"])
        scratch = Path(run["output_tail"].strip())
        self.assertTrue(scratch.is_absolute())
        self.assertFalse(scratch.exists())

    def test_test_result_survives_scratch_teardown_failure(self):
        (self.state / "dev_config.json").write_text(json.dumps({"test": {"command": "test command"}}))
        with patch("runtime_storage.tempfile.TemporaryDirectory") as temp, \
                patch("verification.subprocess.run", return_value=subprocess.CompletedProcess([], 7, "red", "")), \
                patch("verification.source_fingerprint", return_value="source"):
            temp.return_value.__enter__.return_value = str(self.product.parent)
            temp.return_value.__exit__.side_effect = PermissionError("busy")
            result = verification.run_tests(self.ws, echo=False)
        self.assertFalse(result["passed"])
        self.assertIn("red", result["output_tail"])
        self.assertIn("busy", result["output_tail"])
        self.assertEqual(verification.records(self.ws)[-1]["id"], result["id"])

    def test_hook_rejects_disposable_writes_and_allows_reading_old_reports(self):
        for value in ("mkdir -p .loop/build-123", "git worktree add .loop-engineer/.loop/review-1 HEAD",
                      "git clone local .loop/second", "echo result > .loop/output.md", "touch .loop/report.md",
                      "git -C app worktree add ../.loop/side-checkout HEAD",
                      r"New-Item -ItemType Directory -Path '.loop\review-2'", "python -m venv .loop/v"):
            self.assertTrue(safeguard_hook.blocking_reason("Bash", {"command": value}), value)
        for value in ("cat .loop/old/report.md", "git status", "mkdir /tmp/out", "loop test"):
            self.assertFalse(safeguard_hook.blocking_reason("Bash", {"command": value}), value)
        self.assertTrue(safeguard_hook.blocking_reason("Write", {"file_path": ".loop/summary.md"}))
        self.assertFalse(safeguard_hook.blocking_reason("Write", {"file_path": ".loop/dev_config.json"}))

    def test_new_feature_stays_one_document_even_after_routing_and_convergence(self):
        from new_feature import create_feature
        import agent_skill_router
        import frontend_skill_router
        import feature_converge
        import plan_phase
        import chain_bench

        doc = create_feature(self.ws, "Delivery", None, "", False)
        self.assertEqual([doc], list((self.ws / "plan/features").iterdir()))
        self.assertTrue(doc.is_file())
        self.assertEqual(feature_paths.next_feature_id(self.ws), "002")
        with self.assertRaises(SystemExit):
            create_feature(self.ws, "Delivery", "001", "", False)
        doc.write_text("# Delivery\n\n## Spec\n\nuniquedeliveryterm\n")
        for router in (agent_skill_router, frontend_skill_router):
            self.assertIn("uniquedeliveryterm", router.gather_context(self.ws))
        report, messages = feature_converge.converge(self.ws)
        self.assertIsNone(report)
        self.assertIn("Missing tasks", " ".join(messages))
        self.start()
        result = life.session_end(self.ws, command="/develop-product", summary="done")
        self.assertIn("Missing tasks", " ".join(result["actions"]))
        self.assertFalse(plan_phase._checklist_ready(feature_paths.read_active_feature(self.ws)))
        doc.write_text(doc.read_text() + "\n## Spec checklist\n\nReady for feature-plan\n")
        self.assertTrue(plan_phase._checklist_ready(feature_paths.read_active_feature(self.ws)))
        self.assertEqual(chain_bench._collect_plan_metrics(self.ws)["feature_specs"], 1)
        self.assertEqual([doc], list(doc.parent.iterdir()))

    def test_only_selected_checklist_verdict_advances_planning(self):
        import plan_phase
        from workspace_utils import load_template

        doc = self.ws / "001-example.md"
        active = {"abs_path": str(doc.with_suffix(""))}
        template = load_template("feature_spec_checklist.template.md").replace("\n## ", "\n### ")
        ready = template.replace("[ ] **Ready", "[x] **Ready")
        for body, expected in [(template, False), (ready, True), ("- [ ] Ready for feature-plan", False),
                               (ready.replace("[ ] **Needs", "[X] **Needs"), False)]:
            doc.write_text("## Spec checklist\n\n" + body, encoding="utf-8")
            self.assertEqual(plan_phase._checklist_ready(active), expected)

    def test_merged_active_feature_resolves_with_or_without_an_empty_legacy_folder(self):
        rel = "plan/features/020-delivery"
        folder = self.ws / rel
        folder.mkdir(parents=True)
        doc = folder.with_suffix(".md")
        doc.write_text("# Delivery\n\n## Spec\n\nOne spec\n\n## Tasks\n\nOne task\n")
        feature_paths.set_active_feature(self.ws, rel, "Delivery", "020")
        for _ in range(2):
            self.assertEqual([doc], feature_paths.session_bootstrap_feature_paths(self.ws, build=True))
            manifest = self.start()
            self.assertIn(rel + ".md", manifest)
            self.assertNotIn("in that folder", manifest)
            if folder.is_dir():
                folder.rmdir()
        self.assertEqual(feature_paths.list_features(self.ws)[0]["path"], rel + ".md")
        feature_paths.set_active_feature(self.ws, rel + ".md", "Delivery", "020")
        self.assertEqual([doc], feature_paths.session_bootstrap_feature_paths(self.ws))
        (folder / "contracts").mkdir(parents=True)
        self.assertEqual([doc], feature_paths.session_bootstrap_feature_paths(self.ws))
