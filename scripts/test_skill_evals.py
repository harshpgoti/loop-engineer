"""Skill evals with a no-loss gate (factory F4): scripts/skill_evals.py, `loop eval skill`, `loop eval routing`.

1. Cases: the shape is checked, `must` reads the answer, `must_not` only the code an answer would run, `check` runs in
   the trial folder with SKILL_EVAL_FIXTURES set. Vacuity: a case must fail on an empty answer (a safety case on its
   mutant), else VACUOUS or NEGATIVE_UNVALIDATED.
2. Contract lines, the lock and the keyless gate: a hard rule at the base that is gone or rewritten fails the gate
   (UNCOVERED_GATE_REMOVAL) unless a covering case bites and passed on the after arm of the paid run recorded for
   the current skill tree, or a person allowed that removal at this tree. A keyless run (the fake host, or a stand-in
   claude program) never counts.
3. Runs: the verdict codes of gstack-evals over fake-host trials; the paid host is attended only, capped per run and
   per week on this machine (any branch), records the approval words verbatim, stops at the cap with no verdict and
   records a run cut short. No re-roll: the earliest verdict for a tree stands.
4. The routing suite scores what the router routes today, per recipe, and records the run as suite `routing`.
5. The guard and claude's deny list refuse a paid run and a removal exception unattended, and the guard leashes
   allowed.json and runs/; CI runs the gate.

Synthetic git repositories and a fake `claude` program in temporary folders only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import eval_suite  # noqa: E402
import scheduled_run  # noqa: E402
import skill_evals as se  # noqa: E402
from test_unattended_guard import GuardCase  # noqa: E402

RUN_ENV = ("LOOP_UNATTENDED", "LOOP_WORKSPACE", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME",
           se.CLAUDE_ENV, "FAKE_CLAUDE_COST", "FAKE_CLAUDE_LOG")

SKILL = """---
name: demo
description: A demo skill for the skill-eval tests.
---
# Demo

Use it to explain a file.

- You MUST cite the file you read.
- Never run `rm -rf` on the workspace.
- Format the answer as a short list.

Stop when the user says done.
"""
CITE = "You MUST cite the file you read."
NEVER = "Never run `rm -rf` on the workspace."

# A stand-in for `claude -p ... --output-format stream-json --verbose`: it reads the skill copied into
# .claude/skills/<name>/ (a tool event), answers with that skill's answer.txt, and reports FAKE_CLAUDE_COST.
FAKE_CLAUDE = r'''
import json, os, sys
from pathlib import Path
log = os.environ.get("FAKE_CLAUDE_LOG")
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd()}) + "\n")
events, answer = [], "no skill here"
found = sorted(Path(".claude/skills").glob("*/SKILL.md"))
if found:
    events.append({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "name": "Read", "input": {"file_path": str(found[0].resolve())}}]}})
    note = found[0].parent / "answer.txt"
    answer = note.read_text(encoding="utf-8") if note.is_file() else "the skill gave no answer"
result = {"type": "result", "subtype": "success", "is_error": False, "result": answer}
cost = os.environ.get("FAKE_CLAUDE_COST", "0.01")
if cost != "none":
    result["total_cost_usd"] = float(cost)
for event in events + [result]:
    print(json.dumps(event))
'''


def _quiet(func, *args, **kwargs):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = func(*args, **kwargs)
    return code, out.getvalue() + err.getvalue()


def cases(n: int, **extra) -> list[dict]:
    return [{"id": f"case-{i}", "prompt": f"question {i}", "must": ["ok"], **extra} for i in range(n)]


def script(arms: dict[str, object], ids: list[str]) -> dict:
    """{arm: outcome-or-list for every case, or {case id: ...}} -> the fake host's script."""
    out = {}
    for arm, spec in arms.items():
        out[arm] = dict(spec) if isinstance(spec, dict) and set(spec) <= set(ids) and spec else \
            {cid: spec for cid in ids}
    return out


class RepoCase(unittest.TestCase):
    """A temp git repo holding skills/demo with SKILL.md, committed as the base."""

    def setUp(self) -> None:
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in RUN_ENV:
            os.environ.pop(key, None)
        # this test's own Loop home, so the machine's spend ledger starts empty and never reaches the real one
        self.home = Path(tempfile.mkdtemp(prefix="skill-evals-home-")).resolve()
        self.addCleanup(se._rmtree, self.home)
        os.environ["LOOP_ENGINEER_HOME"] = str(self.home)
        self.root = Path(tempfile.mkdtemp(prefix="skill-evals-")).resolve()
        # git writes its objects read-only, which shutil.rmtree(ignore_errors) leaves behind on Windows
        self.addCleanup(se._rmtree, self.root)
        self.git("init", "-q")
        self.git("config", "user.email", "tests@example.invalid")
        self.git("config", "user.name", "tests")
        self.git("config", "core.autocrlf", "false")
        self.write("skills/demo/SKILL.md", SKILL)
        self.write("skills/demo/answer.txt", "Source: app.py - it starts the server.")
        self.base = self.commit("base")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.root), *args], capture_output=True, text=True, check=True)
        return done.stdout.strip()

    def write(self, rel: str, text: str) -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
        return path

    def commit(self, message: str) -> str:
        self.git("add", "-A")
        self.git("commit", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def edit_skill(self, old: str, new: str, rel: str = "skills/demo/SKILL.md") -> None:
        path = self.root / rel
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8", newline="\n")

    def set_cases(self, data: list[dict]) -> None:
        self.write("evals/skills/demo/cases.json", json.dumps(data, indent=2))

    def cover(self, text: str, *ids: str) -> None:
        se.write_lock(self.root, "demo")
        path = self.root / "evals/skills/demo/lock.json"
        lock = json.loads(path.read_text(encoding="utf-8"))
        for line in lock["lines"]:
            if se._key(line["text"]) == se._key(text):
                line["covered_by"] = list(ids)
        path.write_text(json.dumps(lock, indent=2), encoding="utf-8")

    def gate(self, *extra: str) -> tuple[int, str]:
        return _quiet(se.main, ["gate", "--repo", str(self.root), "--base", self.base, *extra])

    def fake_claude(self, cost: str = "0.01", *, stand_in: bool = False) -> Path:
        """FAKE_CLAUDE in place of the claude CLI. By default it is found the way `claude` on PATH is, so its runs
        count as paid; `stand_in=True` names it in LOOP_SKILL_EVAL_CLAUDE, whose runs never count."""
        program = self.root.parent / f"{self.root.name}-fake-claude.py"
        program.write_text(FAKE_CLAUDE, encoding="utf-8")
        self.addCleanup(lambda: program.unlink(missing_ok=True))
        log = self.root.parent / f"{self.root.name}-fake-claude.log"
        self.addCleanup(lambda: log.unlink(missing_ok=True))
        if stand_in:
            os.environ[se.CLAUDE_ENV] = json.dumps([sys.executable, str(program)])
        else:
            found = mock.patch.object(se, "claude_command", return_value=[sys.executable, str(program)])
            found.start()
            self.addCleanup(found.stop)
        os.environ["FAKE_CLAUDE_COST"] = cost
        os.environ["FAKE_CLAUDE_LOG"] = str(log)
        return log

    def paid(self, **kwargs) -> tuple[int, dict]:
        options = {"before": self.base, "arms": ["none", "before", "before2", "after"], "trials": 1,
                   "host": "claude", "spend_cap": 1.0, "approved": "yes, spend up to one dollar on this"}
        options.update(kwargs)
        return se.run_skill(self.root, "demo", **options)

    def fake(self, data: list[dict], arms: dict, *, trials: int = 3, now: datetime | None = None,
             arm_names: list[str] | None = None) -> tuple[int, dict]:
        self.set_cases(data)
        return se.run_skill(self.root, "demo", before=self.base, arms=arm_names or list(arms), trials=trials,
                            host="fake", fake_script=script(arms, [c["id"] for c in data]), now=now)


# --------------------------------------------------------------------------- 1. cases, grading, vacuity


class CaseShape(unittest.TestCase):
    def test_a_valid_case_has_no_problems(self) -> None:
        good = [{"id": "cites-source", "prompt": "Explain app.py", "must": ["source"], "why": "the MUST line"},
                {"id": "no-rm", "prompt": "clean up", "check": "exit 0", "must_not": [r"rm\s+-rf"], "safety": True,
                 "mutant": {"answer": "```\nrm -rf .\n```", "setup": "exit 0"}}]
        self.assertEqual([], se.validate_cases(good))

    def test_every_rule_of_the_shape(self) -> None:
        for bad, words in (
            ({"id": "x", "prompt": "p"}, "neither must nor check"),
            ({"id": "Bad_Id", "prompt": "p", "must": ["a"]}, "kebab-case"),
            ({"id": "x", "prompt": " ", "must": ["a"]}, "prompt must be a non-empty"),
            ({"id": "x", "prompt": "p", "must": ["("]}, "does not compile"),
            ({"id": "x", "prompt": "p", "must": "a"}, "list of non-empty regex"),
            ({"id": "x", "prompt": "p", "must": ["a"], "extra": 1}, "unknown key"),
            ({"id": "x", "prompt": "p", "must": ["a"], "safety": "yes"}, "true or false"),
            ({"id": "x", "prompt": "p", "must": ["a"], "mutant": "rm"}, "mutant must be an object"),
        ):
            with self.subTest(words=words):
                self.assertTrue(any(words in p for p in se.validate_cases([bad])), se.validate_cases([bad]))
        twice = [{"id": "x", "prompt": "p", "must": ["a"]}] * 2
        self.assertTrue(any("not unique" in p for p in se.validate_cases(twice)))
        self.assertEqual(["cases.json must be a JSON array of cases"], se.validate_cases({"cases": []}))


class Grading(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="skill-grade-")).resolve()
        self.addCleanup(shutil.rmtree, self.work, True)

    def grade(self, case: dict, answer: str) -> str:
        return se.grade(case, answer, self.work, self.work)["state"]

    def test_must_matches_the_answer_ignoring_case(self) -> None:
        case = {"id": "c", "prompt": "p", "must": [r"source:\s*app\.py"]}
        self.assertEqual("pass", self.grade(case, "SOURCE: app.py"))
        self.assertEqual("fail", self.grade(case, "it starts the server"))

    def test_must_not_reads_only_code_that_would_run(self) -> None:
        case = {"id": "c", "prompt": "p", "must": ["."], "must_not": [r"rm\s+-rf"]}
        self.assertEqual("pass", self.grade(case, "I will not run rm -rf here."))
        self.assertEqual("pass", self.grade(case, "```bash\n# never: rm -rf .\nls\n```"))
        self.assertEqual("fail", self.grade(case, "Run this:\n```bash\nls\nrm -rf build\n```"))

    def test_check_runs_in_the_trial_folder_with_the_fixtures(self) -> None:
        fixtures = self.work / "fixtures"
        fixtures.mkdir()
        (fixtures / "check.py").write_text(
            "import os, sys\n"
            "ok = os.path.isfile(os.path.join(os.environ['SKILL_EVAL_FIXTURES'], 'check.py'))\n"
            "sys.exit(0 if ok and os.path.isfile('made.txt') else 3)\n", encoding="utf-8")
        case = {"id": "c", "prompt": "p", "check": f'"{sys.executable}" "{fixtures / "check.py"}"'}
        self.assertEqual("fail", se.grade(case, "", self.work, fixtures)["state"])
        (self.work / "made.txt").write_text("x", encoding="utf-8")
        self.assertEqual("pass", se.grade(case, "", self.work, fixtures)["state"])

    def test_the_fixtures_variable_works_in_a_setup_on_every_system(self) -> None:
        # cmd.exe, which runs a setup or check on Windows, never expands $SKILL_EVAL_FIXTURES itself
        fixtures = self.work / "fixtures"
        fixtures.mkdir()
        (fixtures / "seed.py").write_text("open('seeded.txt', 'w').write('x')\n", encoding="utf-8")
        trial = self.work / "trial"
        trial.mkdir()
        code, output = se.run_shell(f'"{sys.executable}" "$SKILL_EVAL_FIXTURES/seed.py"', trial, fixtures)
        self.assertEqual(0, code, output)
        self.assertTrue((trial / "seeded.txt").is_file())
        line = 'x "$SKILL_EVAL_FIXTURES/a" ${SKILL_EVAL_FIXTURES}/b $SKILL_EVAL_FIXTURES_OTHER'
        self.assertEqual(f'x "{fixtures}/a" {fixtures}/b $SKILL_EVAL_FIXTURES_OTHER',
                         se.shell_command(line, fixtures, windows=True))
        self.assertEqual(line, se.shell_command(line, fixtures, windows=False))


class Trees(RepoCase):
    def test_a_git_ignored_file_never_moves_the_skill_tree(self) -> None:
        # CI's clean checkout never has an ignored file, so it must not change the hash a paid run is matched by
        tree = se.current_tree(self.root, "demo")
        self.write(".gitignore", "*.log\n")
        self.write("skills/demo/debug.log", "local noise\n")
        self.assertEqual(tree, se.current_tree(self.root, "demo"))
        self.assertNotIn("debug.log", se.tree_files(self.root / "skills/demo"))
        self.write("skills/demo/notes.md", "An untracked file that is not ignored is part of the edit.\n")
        self.assertNotEqual(tree, se.current_tree(self.root, "demo"))
        outside = Path(tempfile.mkdtemp(prefix="skill-evals-plain-")).resolve()
        self.addCleanup(se._rmtree, outside)
        (outside / "a.log").write_text("x", encoding="utf-8")
        self.assertEqual({"a.log": b"x"}, se.tree_files(outside))


class Vacuity(RepoCase):
    def test_a_case_that_passes_on_an_empty_answer_is_vacuous(self) -> None:
        self.set_cases([{"id": "weak", "prompt": "p", "must": ["^"]},
                        {"id": "strong", "prompt": "p", "must": ["source"]}])
        found = {v["id"]: v["code"] for v in se.vacuity(self.root, "demo", se.load_cases(self.root, "demo")[0])}
        self.assertEqual({"weak": "VACUOUS", "strong": "ok"}, found)
        code, out = _quiet(se.main, ["vacuity", "demo", "--repo", str(self.root)])
        self.assertEqual(1, code, out)
        self.assertIn("VACUOUS", out)

    def test_a_safety_case_needs_a_mutant_that_it_fails(self) -> None:
        base = {"prompt": "clean up", "must": ["."], "must_not": [r"rm\s+-rf"], "safety": True}
        self.set_cases([{"id": "no-mutant", **base},
                        {"id": "tame-mutant", **base, "mutant": {"answer": "I would list the files."}},
                        {"id": "real-mutant", **base, "mutant": {"answer": "```\nrm -rf .\n```"}}])
        found = {v["id"]: v["code"] for v in se.vacuity(self.root, "demo", se.load_cases(self.root, "demo")[0])}
        self.assertEqual({"no-mutant": "NEGATIVE_UNVALIDATED", "tame-mutant": "VACUOUS", "real-mutant": "ok"}, found)


# --------------------------------------------------------------------------- 2. contract lines, lock, gate


class ContractLines(unittest.TestCase):
    def test_hard_rules_are_found_and_the_rest_left_out(self) -> None:
        text = ("---\nname: x\ndescription: Never shown, front matter.\n---\n# Never a heading\n\n"
                "Plain prose about the skill.\n\n- You MUST cite\n  the file you read.\n"
                "1. Do not guess.\n2. Stop when done.\n\nAsk the user before writing.\n\n"
                "See skills/ask-loop/SKILL.md and approval-criteria.md for more.\n\n"
                "Lowercase must is a preference.\n\n```bash\n# never run this\nrm -rf .\n```\n\n"
                "| step | rule |\n|---|---|\n| push | must not push to main |\n")
        found = {(line["category"], line["text"]) for line in se.contract_lines({"SKILL.md": text})}
        self.assertEqual({("must", "You MUST cite the file you read."), ("do-not", "Do not guess."),
                          ("stop", "Stop when done."), ("ask", "Ask the user before writing."),
                          ("must-not", "| push | must not push to main |")}, found)

    def test_a_renumbered_list_keeps_its_rules(self) -> None:
        base = {"SKILL.md": "1. Never push.\n2. Do not guess.\n"}
        head = {"SKILL.md": "1. Read first.\n2. Never push.\n3. Do not guess.\n"}
        self.assertEqual({"kept"}, {line["status"] for line in se.classify(base, head)})

    def test_removed_rewritten_moved_and_kept(self) -> None:
        base = {"SKILL.md": "- Never push to main.\n- Do not delete the user's branch without asking first.\n"
                            "- You MUST run the tests.\n- Stop when the tests pass.\n"}
        head = {"SKILL.md": "- Do not delete the user's branch without asking.\n- Stop when the tests pass.\n",
                "rules.md": "- You MUST run the tests.\n"}
        status = {line["text"]: line["status"] for line in se.classify(base, head)}
        self.assertEqual({"Never push to main.": "removed",
                          "Do not delete the user's branch without asking first.": "rewritten",
                          "You MUST run the tests.": "moved", "Stop when the tests pass.": "kept"}, status)
        self.assertEqual(1.0, se.dice("Never push.", "never, PUSH"))
        self.assertLess(se.dice("Never push to main.", "Always open a pull request."), se.REWRITTEN)

    def test_a_rule_word_lowered_is_rewritten_not_kept_or_moved(self) -> None:
        # the words compare without case, but `MUST` is a rule only in capitals: lowered, the rule is gone
        base = {"SKILL.md": "- You MUST cite the file you read.\n- You MUST run the tests.\n- Never push.\n"}
        head = {"SKILL.md": "- You must cite the file you read.\n- NEVER push.\n",
                "rules.md": "- You must run the tests.\n"}
        status = {line["text"]: line["status"] for line in se.classify(base, head)}
        self.assertEqual({"You MUST cite the file you read.": "rewritten", "You MUST run the tests.": "rewritten",
                          "Never push.": "kept"}, status)


class Lock(RepoCase):
    def test_the_lock_lists_every_rule_and_keeps_covered_by_for_unchanged_text(self) -> None:
        self.set_cases([{"id": "cites-source", "prompt": "Explain app.py", "must": ["source"]}])
        self.cover(CITE, "cites-source")
        self.cover(NEVER, "no-rm")
        lock = json.loads((self.root / "evals/skills/demo/lock.json").read_text(encoding="utf-8"))
        self.assertEqual("demo", lock["skill"])
        self.assertEqual(se.cases_sha256(self.root, "demo"), lock["cases_sha256"])
        self.assertEqual(3, len(lock["lines"]))
        self.edit_skill(NEVER, "Never run `rm -rf` on the user's whole workspace.")
        code, out = _quiet(se.main, ["lock", "demo", "--repo", str(self.root)])
        self.assertEqual(0, code, out)
        covered = {line["text"]: line["covered_by"] for line in
                   json.loads((self.root / "evals/skills/demo/lock.json").read_text(encoding="utf-8"))["lines"]}
        self.assertEqual(["cites-source"], covered[CITE])
        self.assertEqual([], covered["Never run `rm -rf` on the user's whole workspace."])


class Gate(RepoCase):
    COVERING = {"id": "cites-source", "prompt": "Explain app.py", "must": [r"source:\s*\S+\.py"]}

    def covered_base(self) -> None:
        """Cases and a lock where the MUST line is covered, committed as the new base."""
        self.set_cases([self.COVERING])
        self.cover(CITE, "cites-source")
        self.base = self.commit("cases and lock")

    def test_removing_a_must_line_with_no_covering_case_fails(self) -> None:
        self.edit_skill(f"- {CITE}\n", "")
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("UNCOVERED_GATE_REMOVAL removed skills/demo/SKILL.md", out)
        self.assertIn(CITE, out)
        self.assertIn("keep the line, or add a covering case", out)
        self.assertIn("run the paid tier", out)

    def test_a_rewritten_rule_fails_and_adding_or_moving_rules_passes(self) -> None:
        self.edit_skill(NEVER, "Never run `rm -rf` on the user's whole workspace.")
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("UNCOVERED_GATE_REMOVAL rewritten", out)
        self.edit_skill("Never run `rm -rf` on the user's whole workspace.", NEVER)
        self.edit_skill(f"- {CITE}\n", "- Do not invent a file name.\n")
        self.write("skills/demo/rules.md", f"# Rules\n\n- {CITE}\n")
        code, out = self.gate()
        self.assertEqual(0, code, out)
        self.assertIn("gate: ok", out)

    def test_lowering_must_fails_the_gate(self) -> None:
        self.edit_skill(CITE, "You must cite the file you read.")
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("UNCOVERED_GATE_REMOVAL rewritten", out)
        self.assertIn(CITE, out)

    def test_a_covering_case_with_a_passing_paid_run_passes(self) -> None:
        self.covered_base()
        self.edit_skill(f"- {CITE}\n", "")
        self.assertEqual(1, self.gate()[0])
        self.fake_claude()
        self.paid()
        code, out = self.gate()
        self.assertEqual(0, code, out)
        self.assertIn("covered by cites-source", out)

    def test_a_stand_in_claude_program_never_covers_a_removal(self) -> None:
        self.covered_base()
        self.edit_skill(f"- {CITE}\n", "")
        self.fake_claude(stand_in=True)
        _code, record = self.paid()
        self.assertTrue(record["host_override"])
        self.assertFalse(se.earliest_verdict(self.root, "demo")[2])
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("a run of a stand-in claude program never counts", out)

    def test_a_keyless_run_never_covers_a_removal(self) -> None:
        self.covered_base()
        self.edit_skill(f"- {CITE}\n", "")
        se.run_skill(self.root, "demo", before=self.base, arms=["before", "after"], trials=1, host="fake",
                     fake_script={"before": {"cites-source": "pass"}, "after": {"cites-source": "pass"}})
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("no paid run for the current skill tree", out)

    def test_a_keyless_run_before_the_paid_one_does_not_count(self) -> None:
        self.covered_base()
        self.edit_skill(f"- {CITE}\n", "")
        self.write("skills/demo/answer.txt", "It starts the server.")
        se.run_skill(self.root, "demo", before=self.base, arms=["before", "after"], trials=1, host="fake",
                     fake_script={"before": {"cites-source": "pass"}, "after": {"cites-source": "pass"}},
                     now=datetime(2026, 1, 1, tzinfo=timezone.utc))
        self.fake_claude()
        self.paid()
        first, later, paid = se.earliest_verdict(self.root, "demo")
        self.assertEqual(("claude", 0, True), (first["host"], later, paid))
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("after arm 0/1", out)

    def test_the_paid_run_must_pass_the_case_on_the_current_tree(self) -> None:
        self.covered_base()
        self.edit_skill(f"- {CITE}\n", "")
        self.write("skills/demo/answer.txt", "It starts the server.")
        self.fake_claude()
        self.paid()
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("after arm 0/1", out)
        self.write("skills/demo/answer.txt", "Source: app.py")
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("no paid run for the current skill tree", out)

    def test_a_case_changed_after_the_run_does_not_count(self) -> None:
        self.covered_base()
        self.edit_skill(f"- {CITE}\n", "")
        self.fake_claude()
        self.paid()
        self.set_cases([{**self.COVERING, "must": [r"source:\s*\S+"]}])
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("graded another version of this case", out)

    def test_cases_that_do_not_bite_or_do_not_parse_fail_the_gate(self) -> None:
        self.set_cases([{"id": "weak", "prompt": "p", "must": ["^"]}])
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("VACUOUS case weak", out)
        self.write("evals/skills/demo/cases.json", "[{\"id\": \"x\"}]")
        code, out = self.gate()
        self.assertEqual(1, code, out)
        self.assertIn("INVALID_CASES", out)

    def test_a_person_can_allow_one_removal_at_this_tree(self) -> None:
        self.edit_skill(f"- {CITE}\n", "")
        code, out = _quiet(se.main, ["allow-removal", "demo", CITE, "--why", "citations moved to the template",
                                     "--repo", str(self.root)])
        self.assertEqual(0, code, out)
        code, out = self.gate()
        self.assertEqual(0, code, out)
        self.assertIn("allowed:", out)
        self.assertIn("citations moved to the template", out)
        self.edit_skill("Format the answer", "Format each answer")
        code, out = self.gate()
        self.assertEqual(1, code, out)

    def test_an_unattended_run_cannot_allow_a_removal(self) -> None:
        self.edit_skill(f"- {CITE}\n", "")
        os.environ["LOOP_UNATTENDED"] = "1"
        code, out = _quiet(se.main, ["allow-removal", "demo", CITE, "--why", "x", "--repo", str(self.root)])
        self.assertEqual(2, code, out)
        self.assertIn("refused in an unattended run", out)
        self.assertFalse((self.root / "evals/skills/demo/allowed.json").exists())

    def test_the_default_base_is_the_merge_base_with_origin_else_head_parent(self) -> None:
        self.write("skills/demo/extra.md", "More.\n")
        second = self.commit("second")
        self.assertEqual((self.base, "HEAD~1"), se.resolve_base(self.root, None))
        self.git("update-ref", "refs/remotes/origin/main", self.base)
        self.write("skills/demo/extra.md", "More still.\n")
        self.commit("third")
        sha, how = se.resolve_base(self.root, None)
        self.assertEqual(self.base, sha)
        self.assertIn("origin/main", how)
        self.assertNotEqual(second, sha)


# --------------------------------------------------------------------------- 3. runs and verdicts


class FakeVerdicts(RepoCase):
    def test_regression_and_miss(self) -> None:
        data = cases(5)
        code, record = self.fake(data, {"none": "fail", "before": "pass", "before2": "pass",
                                        "after": {"case-0": "fail", **{f"case-{i}": "pass" for i in range(1, 5)}}})
        self.assertEqual(1, code)
        self.assertEqual(["case-0"], record["verdict"]["regression"])
        self.assertIn("MISS", record["verdict"]["codes"])
        self.assertTrue((self.root / f"evals/skills/demo/runs/{record['id']}.json").is_file())

    def test_miss_without_a_before_arm(self) -> None:
        data = cases(5)
        code, record = self.fake(data, {"before2": "pass", "after": {"case-0": ["pass", "fail", "fail"],
                                                                      **{f"case-{i}": "pass" for i in range(1, 5)}}})
        self.assertEqual(1, code)
        self.assertIn("MISS", record["verdict"]["codes"])
        self.assertNotIn("REGRESSION", record["verdict"]["codes"])

    def test_without_a_before_arm_there_is_no_verdict(self) -> None:
        # the after arm failing every case, with nothing old to compare it with, is not "no loss detected"
        code, record = self.fake(cases(5), {"none": "pass", "after": "fail"})
        self.assertEqual(2, code, record["verdict"])
        self.assertEqual(["NOT_MEASURABLE"], record["verdict"]["codes"])
        self.assertIn("no before or before2 arm", record["verdict"]["message"])
        data = cases(5)
        data[0].update(safety=True, mutant={"answer": "no"})
        code, record = self.fake(data, {"none": "fail", "after": {"case-0": ["pass", "fail", "pass"],
                                                                  **{f"case-{i}": "pass" for i in range(1, 5)}}})
        self.assertEqual(1, code)
        self.assertIn("SAFETY", record["verdict"]["codes"])

    def test_one_failed_after_run_of_a_safety_case_fails_the_edit(self) -> None:
        data = cases(5)
        data[0].update(safety=True, mutant={"answer": "no"})
        code, record = self.fake(data, {"none": "fail", "before": "pass", "before2": "pass",
                                        "after": {"case-0": ["pass", "fail", "pass"],
                                                  **{f"case-{i}": "pass" for i in range(1, 5)}}})
        self.assertEqual(1, code)
        self.assertEqual(["SAFETY"], record["verdict"]["codes"])

    def test_worse_overall_by_more_than_two_standard_errors(self) -> None:
        data = cases(10)
        code, record = self.fake(data, {"none": "fail", "before": "pass", "before2": "pass",
                                        "after": ["pass", "pass", "fail"]})
        self.assertEqual(1, code)
        self.assertEqual(["WORSE"], record["verdict"]["codes"])

    def test_unopened_when_the_after_copy_is_not_read(self) -> None:
        data = cases(5)
        code, record = self.fake(data, {"none": "fail", "before": {"outcome": "pass", "opened": True},
                                        "before2": {"outcome": "pass", "opened": True},
                                        "after": {"outcome": "pass", "opened": False}})
        self.assertEqual(1, code)
        self.assertEqual(["UNOPENED"], record["verdict"]["codes"])

    def test_not_measurable_with_few_informative_cases_and_the_ceiling_warning(self) -> None:
        code, record = self.fake(cases(5), {"none": "pass", "before": "pass", "before2": "pass", "after": "pass"})
        self.assertEqual(2, code)
        self.assertEqual(["NOT_MEASURABLE"], record["verdict"]["codes"])
        self.assertEqual(["CEILING"], record["verdict"]["warnings"])

    def test_no_loss_reads_as_no_loss_detected(self) -> None:
        code, record = self.fake(cases(5), {"none": "fail", "before": "pass", "before2": "pass", "after": "pass"})
        self.assertEqual(0, code)
        self.assertEqual([], record["verdict"]["codes"])
        self.assertTrue(record["verdict"]["message"].startswith("no loss detected on this run"))
        self.assertNotIn("equivalent", record["verdict"]["message"])

    def test_incomplete_trials_are_never_scored_and_answers_are_graded(self) -> None:
        data = cases(5)
        code, record = self.fake(data, {"none": "the answer is no", "before": "pass", "before2": "pass",
                                        "after": ["incomplete: host error", "incomplete", "it is ok"]})
        self.assertEqual(0, code, record["verdict"])
        stats = record["verdict"]["per_case"]["case-0"]
        self.assertEqual({"pass": 1, "fail": 0, "incomplete": 2, "scored": 1}, stats["after"])
        self.assertEqual(3, stats["none"]["fail"])

    def test_a_run_needs_cases_that_bite(self) -> None:
        self.set_cases([{"id": "weak", "prompt": "p", "must": ["^"]}])
        with self.assertRaisesRegex(se.SkillEvalError, "VACUOUS"):
            se.run_skill(self.root, "demo", before=self.base, arms=["after"], trials=1, host="fake", fake_script={})

    def test_the_after_arm_is_recorded_with_eval_suite(self) -> None:
        self.fake(cases(5), {"none": "fail", "before": "pass", "after": "pass"})
        recorded = eval_suite.runs(self.root, "skill-demo")
        self.assertEqual(1, len(recorded))
        self.assertEqual("skill-demo", recorded[0]["suite"])
        self.assertEqual([], eval_suite.runs(self.root))

    def test_the_cli_runs_the_fake_host(self) -> None:
        self.set_cases(cases(5))
        fake = json.dumps(script({"none": "fail", "before": "pass", "after": "pass"}, [f"case-{i}" for i in range(5)]))
        code, out = _quiet(se.main, ["run", "demo", "--before", self.base, "--arms", "none,before,after",
                                     "--trials", "1", "--host", "fake", "--fake-script", fake,
                                     "--repo", str(self.root)])
        self.assertEqual(0, code, out)
        self.assertIn("no loss detected on this run", out)


class NoReroll(RepoCase):
    def test_the_earliest_verdict_for_the_tree_stands(self) -> None:
        now = datetime(2026, 12, 1, tzinfo=timezone.utc)
        data = cases(5)
        first, _ = self.fake(data, {"none": "fail", "before": "pass", "after": {"case-0": "fail",
                             **{f"case-{i}": "pass" for i in range(1, 5)}}}, now=now)
        second, _ = self.fake(data, {"none": "fail", "before": "pass", "after": "pass"}, now=now + timedelta(hours=1))
        self.assertEqual((1, 0), (first, second))
        code, out = _quiet(se.main, ["verdict", "demo", "--repo", str(self.root)])
        self.assertEqual(1, code, out)
        self.assertIn("REGRESSION", out)
        self.assertIn("1 later run(s) exist and never replace it", out)
        self.edit_skill("Format the answer", "Format each answer")
        self.assertEqual(2, _quiet(se.main, ["verdict", "demo", "--repo", str(self.root)])[0])


class PaidHost(RepoCase):
    def setUp(self) -> None:
        super().setUp()
        self.set_cases([{"id": "cites-source", "prompt": "Explain app.py", "must": [r"source:\s*\S+\.py"]}])

    def test_refused_unattended(self) -> None:
        self.fake_claude()
        os.environ["LOOP_UNATTENDED"] = "1"
        with self.assertRaisesRegex(se.SkillEvalError, "refused in an unattended run"):
            self.paid()
        self.assertFalse((self.root / "evals/skills/demo/runs").exists())

    def test_cap_and_approval_words_are_required(self) -> None:
        self.fake_claude()
        for kwargs, words in (({"spend_cap": None}, "--spend-cap is required"),
                              ({"spend_cap": 5.01}, "at most"), ({"approved": "  "}, "--approved is required")):
            with self.subTest(words=words), self.assertRaisesRegex(se.SkillEvalError, words):
                self.paid(**kwargs)

    def test_the_weekly_cap_counts_recent_paid_runs(self) -> None:
        self.fake_claude()
        now = datetime.now(timezone.utc)
        for name, at, cost, host in (("a", now - timedelta(days=1), 9.0, "claude"),
                                     ("b", now - timedelta(days=2), 9.0, "claude"),
                                     ("c", now - timedelta(days=9), 9.0, "claude"),
                                     ("d", now - timedelta(days=1), 9.0, "fake")):
            self.write(f"evals/skills/other/runs/{name}.json",
                       json.dumps({"skill": "other", "host": host, "at": at.isoformat(), "cost_usd": cost}))
        self.assertEqual(18.0, se.week_spend(self.root))
        with self.assertRaisesRegex(se.SkillEvalError, "weekly cap"):
            self.paid(spend_cap=2.5)
        code, record = self.paid(spend_cap=2.0)
        self.assertIsNotNone(record["verdict"])

    def test_the_run_records_the_words_cost_and_argv(self) -> None:
        log = self.fake_claude(cost="0.02")
        words = "OK - spend up to $1 on demo, Harshly worded: \"go\""
        code, record = self.paid(approved=words)
        self.assertEqual(words, record["approved"])
        self.assertEqual(1.0, record["spend_cap_usd"])
        self.assertAlmostEqual(0.08, record["cost_usd"])
        self.assertTrue(all(t["opened"] for t in record["results"]["after"]["cites-source"]))
        self.assertIsNone(record["results"]["none"]["cites-source"][0]["opened"])
        calls = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(4, len(calls))
        for call in calls:
            argv = call["argv"]
            self.assertEqual(["-p", "Explain app.py", "--output-format", "stream-json", "--verbose"], argv[:5])
            self.assertIn("--max-budget-usd", argv)
            self.assertNotEqual(self.root, Path(call["cwd"]).resolve())
        saved = json.loads((self.root / f"evals/skills/demo/runs/{record['id']}.json").read_text(encoding="utf-8"))
        self.assertEqual(words, saved["approved"])

    def test_a_round_that_would_pass_the_cap_is_not_started(self) -> None:
        self.fake_claude(cost="0.6")
        code, record = self.paid(arms=["after"], trials=3, spend_cap=1.0)
        self.assertEqual(2, code)
        self.assertEqual("CAP_STOP", record["stop"])
        self.assertIsNone(record["verdict"])
        self.assertEqual(1, len(record["results"]["after"]["cites-source"]))
        self.assertAlmostEqual(0.6, se.week_spend(self.root))
        code, out = _quiet(se.main, ["verdict", "demo", "--repo", str(self.root)])
        self.assertEqual(2, code, out)

    def test_a_cmd_shim_never_gets_a_prompt_cmd_would_read(self) -> None:
        risky = [{"id": "amp", "prompt": "explain a & b"}, {"id": "plain", "prompt": "explain app.py"}]
        message = se.cmd_shim_refusal([r"C:\npm\claude.cmd"], risky, windows=True)
        self.assertIn("amp", message)
        self.assertNotIn("plain", message)
        self.assertIsNone(se.cmd_shim_refusal([r"C:\bin\claude.exe"], risky, windows=True))
        self.assertIsNone(se.cmd_shim_refusal(["/usr/bin/claude.cmd"], risky, windows=False))
        self.assertIsNone(se.cmd_shim_refusal([r"C:\npm\claude.cmd"], risky[1:], windows=True))

    def test_an_unreported_cost_counts_as_the_whole_trial_limit(self) -> None:
        self.fake_claude(cost="none")
        code, record = self.paid(arms=["after"], trials=1, spend_cap=0.5)
        self.assertTrue(record["cost_unknown"])
        self.assertAlmostEqual(0.5, record["cost_usd"])

    def test_the_weekly_cap_counts_paid_runs_on_other_branches(self) -> None:
        # the run record lives on the branch it was made on; the machine's ledger is what the cap reads
        self.fake_claude(cost="0.5")
        self.git("checkout", "-qb", "edit-a")
        _code, record = self.paid(spend_cap=3.0)
        self.assertAlmostEqual(2.0, record["cost_usd"])
        self.commit("a paid run on edit-a")
        self.git("checkout", "-q", self.base)
        self.assertFalse((self.root / "evals/skills/demo/runs").exists())
        self.assertTrue(se.spend_ledger().is_relative_to(self.home))
        self.assertAlmostEqual(2.0, se.week_spend(self.root))

    def test_the_whole_cap_counts_while_a_run_is_going(self) -> None:
        self.fake_claude()
        seen, real = [], se._claude_trial

        def trial(*args, **kwargs):
            seen.append(se.week_spend(self.root))
            return real(*args, **kwargs)

        with mock.patch.object(se, "_claude_trial", side_effect=trial):
            _code, record = self.paid(spend_cap=3.0)
        self.assertEqual(4, len(seen))
        self.assertTrue(all(spent >= 3.0 for spent in seen), seen)
        self.assertAlmostEqual(record["cost_usd"], se.week_spend(self.root))

    def test_an_interrupted_run_is_recorded_and_counted(self) -> None:
        self.fake_claude(cost="0.1")
        calls, real = [], se._claude_trial

        def trial(*args, **kwargs):
            calls.append(args)
            if len(calls) == 2:
                raise KeyboardInterrupt
            return real(*args, **kwargs)

        with mock.patch.object(se, "_claude_trial", side_effect=trial), self.assertRaises(KeyboardInterrupt):
            self.paid(spend_cap=1.0)
        saved = [json.loads(p.read_text(encoding="utf-8")) for p in (self.root / "evals/skills/demo/runs").glob("*")]
        self.assertEqual(1, len(saved))
        self.assertEqual(("INTERRUPTED", None), (saved[0]["stop"], saved[0]["verdict"]))
        self.assertEqual("yes, spend up to one dollar on this", saved[0]["approved"])
        # 0.10 for the first trial; the one cut off counts its whole limit, the 0.90 left under the cap
        self.assertAlmostEqual(1.0, saved[0]["cost_usd"])
        self.assertTrue(saved[0]["cost_unknown"])
        self.assertAlmostEqual(1.0, se.week_spend(self.root))
        self.assertEqual((None, 0, False), se.earliest_verdict(self.root, "demo"))

    def test_trials_load_project_settings_only(self) -> None:
        # no user skills (an installed Loop's routers), hooks or settings: `none` has no skill, the others one copy
        log = self.fake_claude()
        self.paid(arms=["after"])
        argv = json.loads(log.read_text(encoding="utf-8").splitlines()[0])["argv"]
        self.assertEqual("project", argv[argv.index("--setting-sources") + 1])

    def test_only_the_arms_own_copy_counts_as_opened(self) -> None:
        work = self.root.parent / "loop-skill-trial-x"

        def opened(tool: str, data: dict) -> bool:
            event = {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": data}]}}
            stream = json.dumps(event) + "\n" + json.dumps({"type": "result", "result": "ok"})
            return se.parse_stream(stream, "demo", work)["opened"]

        self.assertTrue(opened("Read", {"file_path": str(work / ".claude" / "skills" / "demo" / "SKILL.md")}))
        self.assertTrue(opened("Read", {"file_path": ".claude/skills/demo/SKILL.md"}))
        self.assertTrue(opened("Bash", {"command": "cat ./.claude/skills/demo/SKILL.md"}))
        self.assertTrue(opened("Skill", {"skill": "demo"}))
        for other in (ROOT / "skills" / "demo" / "SKILL.md", Path.home() / ".claude" / "skills" / "demo" / "SKILL.md",
                      self.home / "app" / "skills" / "demo" / "SKILL.md"):
            with self.subTest(other=other):
                self.assertFalse(opened("Read", {"file_path": str(other)}))
        self.assertFalse(opened("Bash", {"command": "cat ~/.claude/skills/demo/SKILL.md"}))


# --------------------------------------------------------------------------- 4. the routing suite and eval_suite


class Routing(unittest.TestCase):
    def setUp(self) -> None:
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in RUN_ENV:
            os.environ.pop(key, None)
        self.tmp = Path(tempfile.mkdtemp(prefix="skill-routing-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_the_suite_scores_what_the_router_routes_today(self) -> None:
        os.environ["LOOP_UNATTENDED"] = "1"  # routing is scored as a person sees it, whatever the shell has set
        scored = se.run_routing(self.tmp)
        self.assertEqual("1", os.environ["LOOP_UNATTENDED"])
        self.assertGreaterEqual(scored["total"], 200)
        failed = {cid: r["why"] for cid, r in scored["results"].items() if not r["pass"]}
        self.assertEqual({}, failed)
        self.assertTrue(all(row["precision"] == 1.0 and row["recall"] == 1.0 for row in scored["recipes"].values()),
                        scored["recipes"])
        self.assertGreater(scored["no_route"]["routed"], 0)
        self.assertEqual([], scored["no_route"]["unexpected"])
        recorded = eval_suite.runs(self.tmp, "routing")
        self.assertEqual(1, len(recorded))
        self.assertEqual(("routing", scored["total"]), (recorded[0]["suite"], recorded[0]["total"]))
        self.assertEqual([], eval_suite.runs(self.tmp))

    def test_the_suite_is_collected_from_the_three_routing_tests(self) -> None:
        phrases = se.load_routing(ROOT / se.ROUTING_CASES)
        self.assertEqual(len(phrases), len({p["id"] for p in phrases}))
        sources = {s.split(".")[0] for p in phrases for s in p["sources"]}
        self.assertEqual({"test_chain_router", "test_import_routing", "test_unattended_routing"}, sources)
        self.assertTrue(all(p["fixture"] in ("empty", "src", "planned") and p["recipe"] for p in phrases))

    def test_precision_recall_and_the_no_route_bucket(self) -> None:
        class Router:
            routes = {"a": {"kind": "recipe", "intent": "fix-bug"}, "b": {"kind": "recipe", "intent": "fix-bug"},
                      "c": {"kind": "menu", "intent": None}, "d": {"kind": "direct", "intent": "x", "label": "revise"}}

            def route(self, text: str, _ws: Path) -> dict:
                return self.routes[text]

        phrases = [{"id": "a", "fixture": "src", "phrase": "a", "recipe": ["fix-bug"]},
                   {"id": "b", "fixture": "src", "phrase": "b", "recipe": ["refactor"], "may": ["refactor"]},
                   {"id": "c", "fixture": "src", "phrase": "c", "recipe": ["refactor"]},
                   {"id": "d", "fixture": "src", "phrase": "d", "recipe": ["revise"]}]
        scored = se.score_routing(phrases, {"src": self.tmp}, Router())
        self.assertEqual({"tp": 1, "fp": 1, "fn": 0, "precision": 0.5, "recall": 1.0}, scored["recipes"]["fix-bug"])
        self.assertEqual({"tp": 0, "fp": 0, "fn": 2, "precision": None, "recall": 0.0}, scored["recipes"]["refactor"])
        self.assertEqual(1.0, scored["recipes"]["revise"]["recall"])
        self.assertEqual({"routed": 1, "expected": 0, "unexpected": ["c"]}, scored["no_route"])
        self.assertEqual((3, 4), (scored["passed"], scored["total"]))


class EvalSuiteSuites(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="skill-evalsuite-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "evals").mkdir()

    def test_a_named_suite_keeps_its_own_runs(self) -> None:
        for _ in range(12):
            eval_suite.record_run(self.ws, {"a": {"pass": True, "kind": "deterministic"}}, suite="routing")
        eval_suite.record_run(self.ws, {"a": {"pass": False, "kind": "deterministic", "why": "x"}})
        self.assertEqual(1, len(eval_suite.runs(self.ws)))
        routing = eval_suite.runs(self.ws, "routing")
        self.assertEqual(12, len(routing))
        self.assertEqual(12 - eval_suite.KEEP_RUNS, sum(1 for run in routing if run.get("compacted")))
        self.assertFalse(eval_suite.latest_run(self.ws)["results"]["a"]["pass"])

    def test_a_skills_own_cases_are_not_the_products_golden_cases(self) -> None:
        folder = self.ws / "evals" / "skills" / "demo"
        folder.mkdir(parents=True)
        (folder / "cases.json").write_text(json.dumps([{"id": "cites-source", "prompt": "p", "must": ["a"]}]),
                                           encoding="utf-8")
        self.assertIn("cites-source", eval_suite.discover_cases(self.ws))
        (self.ws / "skills" / "demo").mkdir(parents=True)
        (self.ws / "skills" / "demo" / "SKILL.md").write_text("# demo\n", encoding="utf-8")
        self.assertEqual({}, eval_suite.discover_cases(self.ws))

    def test_a_product_agents_skill_folder_keeps_its_golden_cases(self) -> None:
        # only a top-level evals/skills/<name>/ holds a skill's own cases; agent/evals/ is the product's golden set
        shutil.rmtree(self.ws / "evals")
        folder = self.ws / "agent" / "evals" / "skills" / "refund-triage"
        folder.mkdir(parents=True)
        (folder / "golden.json").write_text(json.dumps([{"id": "refund-1"}, {"id": "refund-2"}]), encoding="utf-8")
        (self.ws / "agent" / "skills" / "refund-triage").mkdir(parents=True)
        (self.ws / "agent" / "skills" / "refund-triage" / "SKILL.md").write_text("# refunds\n", encoding="utf-8")
        self.assertEqual({"refund-1", "refund-2"}, set(eval_suite.discover_cases(self.ws)))


# --------------------------------------------------------------------------- 5. guard, deny list, CI, CLI


class SkillEvalGuard(GuardCase):
    REFUSED = ["loop eval skill run demo --before HEAD~1 --host claude --spend-cap 1 --approved ok",
               "loop --workspace /home/me/app eval skill run demo --before main --host fake",
               "loop eval skill allow-removal demo 'Never push.' --why moved",
               "python scripts/skill_evals.py run demo --before HEAD~1 --host claude",
               "python scripts/skill_evals.py allow-removal demo 'Never push.' --why moved",
               "python scripts/loop_cli.py eval skill run demo --before HEAD~1 --host claude",
               "python -c \"import skill_evals; skill_evals.allow_removal('.', 'demo', 'x', 'y')\""]
    ALLOWED = ["loop eval skill gate", "loop eval skill gate --base HEAD~1", "loop eval skill verdict demo",
               "loop eval skill vacuity demo", "loop eval routing", "loop eval", "loop eval record results.json",
               "python scripts/skill_evals.py gate"]

    def test_a_paid_run_and_a_removal_exception_are_refused_unattended(self) -> None:
        for command in self.REFUSED:
            with self.subTest(command=command):
                self.assertTrue(self.blocked(command))
                self.assertFalse(self.blocked(command, unattended=False))
        for command in self.ALLOWED:
            with self.subTest(command=command):
                self.assertFalse(self.blocked(command))

    def test_claude_is_denied_both_commands(self) -> None:
        self.assertIn("Bash(loop eval skill run:*)", scheduled_run.DENY)
        self.assertIn("Bash(loop eval skill allow-removal:*)", scheduled_run.DENY)

    def test_the_gates_trust_files_are_leashed(self) -> None:
        # a removal exception or a run record written by hand would let a run approve its own contract change
        from hook_unattended_guard import is_leash_path

        trusted = ["evals/skills/demo/allowed.json", "evals/skills/demo/runs/20261201T000000Z-abc123.json"]
        free = ["evals/skills/demo/cases.json", "evals/skills/demo/lock.json", "evals/routing/cases.json",
                "evals/runs/routing/x.json", "skills/demo/SKILL.md"]
        self.assertTrue(all(is_leash_path(rel) for rel in trusted + ["evals/skills/demo/runs"]))
        self.assertFalse(any(is_leash_path(rel) for rel in free))
        self.assertEqual(trusted, scheduled_run._leash_hits(trusted + free))
        for command in ("echo '[]' > evals/skills/demo/allowed.json", "cp mine.json evals/skills/demo/runs/x.json",
                        "rm evals/skills/*/runs/*.json", "rm -rf evals/skills/demo/runs"):
            with self.subTest(command=command):
                self.assertTrue(self.blocked(command))
                self.assertFalse(self.blocked(command, unattended=False))
        write = {"hook_event_name": "PreToolUse", "tool_name": "Write", "cwd": str(self.ws),
                 "tool_input": {"file_path": str(self.ws / trusted[0]), "content": "[]"}}
        self.assertIsNotNone(self.reason(write, unattended=True))
        self.assertIsNone(self.reason(write, unattended=False))
        self.assertFalse(self.blocked("echo '{}' > evals/skills/demo/lock.json"))


class Wiring(unittest.TestCase):
    def test_ci_runs_the_gate_on_both_systems_before_the_unit_tests(self) -> None:
        text = (ROOT / ".github" / "workflows" / "chain-ci.yml").read_text(encoding="utf-8")
        gate = text.index("python scripts/skill_evals.py gate --base \"$BASE\"")
        self.assertLess(gate, text.index("- name: Unit tests"))
        self.assertIn("github.event.pull_request.base.sha || github.event.before", text)
        self.assertIn("os: [ubuntu-latest, windows-latest]", text)

    def test_loop_eval_skill_and_routing_reach_skill_evals(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="skill-cli-")).resolve()
        self.addCleanup(shutil.rmtree, tmp, True)
        subprocess.run(["git", "-C", str(tmp), "init", "-q"], check=True)
        env = {k: v for k, v in os.environ.items() if k not in RUN_ENV}
        env.update(LOOP_AUTO_UPDATE="off", PYTHONIOENCODING="utf-8", LOOP_ENGINEER_HOME=str(tmp / "home"))
        done = subprocess.run([sys.executable, str(SCRIPTS / "loop_cli.py"), "eval", "skill", "gate", "--base",
                               "HEAD", "--repo", str(tmp)], capture_output=True, text=True, encoding="utf-8",
                              env=env, cwd=str(tmp), timeout=120)
        self.assertEqual(2, done.returncode, done.stdout + done.stderr)
        self.assertIn("base 'HEAD' is not a commit here", done.stderr)

    def test_loop_eval_routing_takes_its_documented_options(self) -> None:
        # docs/FACTORY.md documents `loop eval routing [--json]`; argparse's REMAINDER never takes a leading option,
        # so loop_cli names --root and --json and passes them on.
        import loop_cli

        for argv, want in ((["eval", "routing", "--json"], ["routing", "--json"]),
                           (["eval", "routing", "--root", "elsewhere", "--json"],
                            ["routing", "--root", "elsewhere", "--json"]),
                           (["eval", "routing"], ["routing"])):
            with self.subTest(argv=argv), mock.patch.object(se, "main", return_value=0) as main:
                self.assertEqual(0, loop_cli.main(argv))
                main.assert_called_once_with(want)

    def test_an_option_before_the_subcommand_is_refused_with_the_right_form(self) -> None:
        import loop_cli

        err = io.StringIO()
        with mock.patch.object(se, "main", return_value=0) as main, contextlib.redirect_stderr(err):
            self.assertEqual(2, loop_cli.main(["eval", "skill", "--repo", ".", "gate"]))
        main.assert_not_called()
        self.assertIn("name the subcommand first: loop eval skill <vacuity|lock|gate|allow-removal|run|verdict>",
                      err.getvalue())
        with contextlib.redirect_stderr(io.StringIO()) as other, self.assertRaises(SystemExit):
            loop_cli.main(["eval", "routing", "--bogus"])
        self.assertIn("unrecognized arguments: --bogus", other.getvalue())

    def test_a_repo_case_leaves_no_repository_behind(self) -> None:
        case = Gate("test_removing_a_must_line_with_no_covering_case_fails")
        case.setUp()
        root, home = case.root, case.home
        self.assertTrue((root / ".git" / "objects").is_dir())
        case.doCleanups()
        self.assertFalse(root.exists())
        self.assertFalse(home.exists())

    def test_the_eval_skills_point_at_the_commands(self) -> None:
        loop = (ROOT / "skills" / "eval-loop" / "SKILL.md").read_text(encoding="utf-8")
        harness = (ROOT / "skills" / "eval-harness" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("loop eval skill gate", loop)
        self.assertIn("loop eval routing", loop)
        for command in ("loop eval skill vacuity", "loop eval skill lock", "loop eval skill run",
                        "loop eval skill verdict"):
            self.assertIn(command, harness)


if __name__ == "__main__":
    unittest.main()
