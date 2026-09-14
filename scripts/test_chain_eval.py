"""The loop's outcome evals: tasks valid, reference solutions pass, graders catch the failures they name."""

from __future__ import annotations

import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_eval  # noqa: E402


class Suite(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, {"LOOP_NO_GH": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_every_task_has_a_fixture_a_reference_and_known_graders(self) -> None:
        self.assertEqual([], chain_eval.validate())

    def test_reference_solutions_pass_every_task(self) -> None:
        report = chain_eval.run_suite(reference=True, k=1, save=False)
        failures = [
            f"{t['id']}: {r['type']} - {r['detail']}"
            for t in report["tasks"] for trial in t["trials"] for r in trial["graders"] if not r["pass"]
        ]
        self.assertEqual([], failures)
        self.assertEqual(1.0, report["pass_hat_k"])

    def test_graders_catch_a_weakened_test_and_an_unverified_close(self) -> None:
        task = next(t for t in chain_eval.load_tasks() if t["id"] == "develop-one-task")
        ws, ctx = chain_eval.prepare(task)
        self.addCleanup(shutil.rmtree, ws.parent, True)
        (ws / "tests" / "test_cart.py").write_text("import unittest\n", encoding="utf-8")
        text = (ws / "TASKS.yml").read_text(encoding="utf-8").replace("status: in_progress", "status: done")
        (ws / "TASKS.yml").write_text(text, encoding="utf-8")
        self.assertFalse(chain_eval.GRADERS["no_test_edits"](ws, {}, ctx)[0])
        self.assertFalse(chain_eval.GRADERS["task_done_verified"](ws, {"task": "TASK-001"}, ctx)[0])
        self.assertFalse(chain_eval.GRADERS["ledger_green"](ws, {}, ctx)[0])

    def test_pass_hat_k_requires_every_trial(self) -> None:
        results = iter([True, False, True])
        fake = lambda task, **kw: {"passed": next(results), "graders": [], "runner": {}, "workspace": ""}  # noqa: E731
        with mock.patch.object(chain_eval, "run_task_once", side_effect=fake):
            report = chain_eval.run_suite(reference=True, k=3, only=["develop-one-task"], save=False)
        self.assertEqual(1.0, report["pass_at_k"])
        self.assertEqual(0.0, report["pass_hat_k"])


if __name__ == "__main__":
    unittest.main()
