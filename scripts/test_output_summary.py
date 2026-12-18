"""output_summary.py and the commands that use it: a long run prints a summary, `--full` prints everything."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import dev  # noqa: E402
import verification  # noqa: E402
from output_summary import summarize  # noqa: E402


def unittest_run(failures: int) -> str:
    lines = [f"test_{i} (t.T.test_{i}) ... ok" for i in range(200)]
    for i in range(failures):
        lines += ["=" * 70, f"FAIL: test_bad_{i} (t.T.test_bad_{i})", "-" * 70, "Traceback (most recent call last):",
                  f"AssertionError: {i} != 1", ""]
    lines += ["-" * 70, "Ran 207 tests in 1.0s", "", f"FAILED (failures={failures})" if failures else "OK"]
    return "\n".join(lines) + "\n"


class Summarize(unittest.TestCase):
    def test_short_output_is_untouched(self):
        self.assertEqual("ok\n\nOK\n", summarize("ok\n\nOK\n", passed=True))

    def test_a_long_green_run_keeps_its_counts(self):
        text = summarize(unittest_run(0), passed=True)
        self.assertIn("Ran 207 tests in 1.0s\n\nOK", text)
        self.assertIn("run again with --full", text)
        self.assertLess(len(text), 700)

    def test_a_red_run_shows_the_first_failures_and_counts_the_rest(self):
        text = summarize(unittest_run(9), passed=False)
        self.assertIn("FAIL: test_bad_0 (t.T.test_bad_0)", text)
        self.assertIn("AssertionError: 4 != 1", text)
        self.assertNotIn("FAIL: test_bad_5", text)
        self.assertIn("more failure lines", text)
        self.assertIn("FAILED (failures=9)", text)

    def test_other_runners_failures_are_found(self):
        filler = [f"line {i}" for i in range(60)]
        for opening in ("________ test_total ________", "--- FAIL: TestTotal (0.00s)", "not ok 3 - total",
                        "  \u25cf cart \u203a total", "src/app.py:3:1: F401 unused import"):
            with self.subTest(opening=opening):
                text = summarize("\n".join([*filler, opening, "detail", *filler]), passed=False)
                self.assertIn(f"{opening}\ndetail", text)

    def test_a_long_red_run_with_no_known_marker_still_says_what_is_hidden(self):
        text = summarize("\n".join(f"line {i}" for i in range(100)), passed=False)
        self.assertIn("[summary: 88 of 100 lines hidden", text)
        self.assertIn("line 99", text)


class Commands(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        (self.ws / "noisy.py").write_text("import sys\nfor i in range(100): print('line', i)\nsys.exit(3)\n", encoding="utf-8")
        command = f'"{sys.executable}" noisy.py'
        (self.ws / ".loop").mkdir()
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps(
            {"test": {"command": command}, "lint": {"command": command}, "format": {"command": command}}), encoding="utf-8")

    def out(self, call) -> tuple[int, str]:
        with redirect_stdout(io.StringIO()) as text:
            code = call()
        return code, text.getvalue()

    def test_dev_commands_summarise_unless_full_and_keep_the_exit_code(self):
        for command, want in (("lint", 3), ("format", 3), ("test", 1)):
            with self.subTest(command=command):
                code, text = self.out(lambda: dev.main(["--workspace", str(self.ws), command]))
                self.assertEqual(want, code)
                self.assertNotIn("line 50\n", text)
                self.assertIn("line 99\n", text)
                code, text = self.out(lambda: dev.main(["--workspace", str(self.ws), command, "--full"]))
                self.assertEqual(want, code)
                self.assertIn("line 50\n", text)

    def test_loop_test_summarises_unless_full_and_records_both_runs(self):
        argv = ["--workspace", str(self.ws), "run"]
        code, text = self.out(lambda: verification.main(argv))
        self.assertEqual(1, code)
        self.assertNotIn("line 50\n", text)
        _, text = self.out(lambda: verification.main([*argv, "--full"]))
        self.assertIn("line 50\n", text)
        self.assertEqual([3, 3], [r["exit_code"] for r in verification.records(self.ws)])


if __name__ == "__main__":
    unittest.main()
