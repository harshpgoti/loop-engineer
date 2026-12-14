"""F1 and F3 docs: what docs/FACTORY.md and the skill pointers say matches the code they describe.

Each test reads doc lines section K3 wrote and checks them against checks.py, corrections.py, factory.py,
schedules.py, scheduled_run.py, status.py and the CLI parser, so a doc that drifts from the code fails here.
The fix round's claims (finding kinds, the trusted zone, exit codes, the stronger proof, HEAD's accepted checks,
the guard and leash on the factory files, the attribution limits, github-actions) are checked the same way, and
the walkthrough's example output is what a synthetic repository prints.
Synthetic data in temporary folders only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import inspect
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import ClassVar
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import checks  # noqa: E402
import corrections  # noqa: E402
import factory  # noqa: E402
import loop_cli  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import status  # noqa: E402

FACTORY = "docs/FACTORY.md"
SCHEDULE = "docs/LOOP_SCHEDULE.md"
HOOKIFY = "skills/hookify-rules/SKILL.md"
LADDER = "skills/hookify-rules/enforcement-ladder.md"
REVIEWER = "skills/code-reviewer/SKILL.md"
WRONG_CLAIM = "skills/revise-plan/wrong-claim.md"
TRIAGE = "skills/issue-triage/SKILL.md"
STATUS = "skills/status/SKILL.md"
LOOP_SKILL = "skills/continuous-agent-loop/SKILL.md"
UNATTENDED = "skills/loop-engine/unattended.md"
COMMIT = "skills/commit/SKILL.md"
CHAIN = "skills/loop-engine/chain.md"
# Every doc K3 wrote a factory line into.
DOCS = (FACTORY, SCHEDULE, HOOKIFY, LADDER, REVIEWER, WRONG_CLAIM, TRIAGE, STATUS, LOOP_SKILL, UNATTENDED, COMMIT,
        "README.md", "docs/INTERNAL_RUNTIME.md", "docs/PROCESS.md")
RUN_ENV = ("LOOP_UNATTENDED", "LOOP_RUN_ID", "LOOP_RUN_JOB", "LOOP_RUN_SLOT", "LOOP_RUN_HOME", "LOOP_WORKSPACE")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def flat(rel: str) -> str:
    """The doc with its whitespace collapsed, so a phrase may wrap across lines."""
    return " ".join(read(rel).split())


def fenced(text: str, lang: str) -> list[str]:
    return re.findall(rf"^```{lang}\n(.*?)^```", text, flags=re.DOTALL | re.MULTILINE)


def ticked(text: str) -> list[str]:
    """The code spans of a doc, fenced blocks left out so their backticks do not shift the pairs."""
    return re.findall(r"`([^`\n]+)`", re.sub(r"^```.*?^```", "", text, flags=re.DOTALL | re.MULTILINE))


def loop_commands(text: str) -> list[str]:
    """`loop ...` in code spans, and the `loop ...` lines of bash blocks (a trailing backslash joins lines)."""
    found = [span for span in ticked(text) if span.startswith("loop ")]
    for block in fenced(text, "bash"):
        found += [line.strip() for line in block.replace("\\\n", " ").splitlines() if line.strip().startswith("loop ")]
    return found


def parse_error(command: str) -> str:
    """'' when the CLI parses `command` (placeholders filled in), else argparse's last error line."""
    text = re.sub(r"\[[^\]]*\]", "", re.sub(r"<[^>]*>", "x", command)).replace("...", "")
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            loop_cli.build_parser().parse_args(shlex.split(text, comments=True)[1:])
    except SystemExit as exc:
        return "" if exc.code == 0 else (err.getvalue().strip().splitlines() or ["?"])[-1]
    return ""


def json_blocks(rel: str) -> list[object]:
    return [json.loads(block) for block in fenced(read(rel), "json")]


class CommandsTheDocsName(unittest.TestCase):
    def test_every_loop_command_parses(self) -> None:
        """Every command in docs/FACTORY.md, and the F1 and F3 commands the other docs name."""
        seen = 0
        for rel in DOCS:
            for command in sorted(set(loop_commands(read(rel)))):
                if rel != FACTORY and command.split()[1] not in ("correct", "checks", "factory"):
                    continue
                seen += 1
                with self.subTest(doc=rel, command=command):
                    error = parse_error(command)
                    # A command named without its arguments is fine; a name or flag the CLI lacks is not.
                    self.assertNotIn("invalid choice", error)
                    self.assertNotIn("unrecognized arguments", error)
        self.assertGreater(seen, 20)

    def test_the_factory_commands_parse_in_full(self) -> None:
        text = read(FACTORY)
        for command in ("loop checks prove <id> --revert <sha> --fresh <patch> [--fresh <patch>]... [--ok <patch>]...",
                        "loop factory report [--weeks N] [--json]", "loop factory release <recipe>",
                        "loop checks propose <id>", "loop checks baseline <id>", "loop pending approve <act>",
                        "loop checks run [--json]", "loop factory hold [--weeks N] [--json]"):
            with self.subTest(command=command):
                self.assertIn(command, text)
                self.assertEqual(parse_error(command), "")
        self.assertEqual(parse_error("loop checks prove x --revert x --fresh a.patch --fresh b.patch --ok c.patch"), "")
        self.assertEqual(parse_error('loop correct "x" --class x --evidence a b --escaped abc1234 --source triage'), "")

    def test_every_source_the_docs_name_is_a_source(self) -> None:
        self.assertEqual(tuple(loop_cli.CORRECTION_SOURCES), tuple(corrections.SOURCES))
        for rel in DOCS:
            for source in re.findall(r"--source ([a-z][a-z-]*)", read(rel)):
                with self.subTest(doc=rel, source=source):
                    self.assertIn(source, corrections.SOURCES)

    def test_check_accept_is_never_parked_by_hand(self) -> None:
        self.assertIn("`check-accept` cannot be parked by hand with `loop pending park`", flat(FACTORY))
        self.assertNotIn(checks.ACTION, loop_cli.PARK_ACTIONS)
        self.assertIn("invalid choice", parse_error('loop pending park --action check-accept --subject x --reason y'))


class FactoryDocMatchesTheCode(unittest.TestCase):
    def test_the_propose_line_is_the_one_loop_correct_prints(self) -> None:
        self.assertIn(corrections.propose_line("unsafe-eval", 2), read(FACTORY))
        shape = corrections.propose_line("<slug>", "<n>").split(": propose one")[0]
        for rel in (HOOKIFY, LADDER):
            with self.subTest(doc=rel):
                self.assertIn(f"`{shape}`", flat(rel))

    def test_the_correction_example_has_the_contract_keys(self) -> None:
        example = next(block for block in json_blocks(FACTORY) if isinstance(block, dict) and "class" in block)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.dict(os.environ, {key: value for key, value in os.environ.items() if key not in RUN_ENV},
                                clear=True):
            written = corrections.record(Path(tmp), "eval on input", "unsafe-eval", source="review")
            on_disk = corrections.load(Path(tmp))
        self.assertEqual(set(example), set(written))
        self.assertEqual([written], on_disk)
        self.assertEqual(corrections.LOG, ".loop/corrections.jsonl")
        self.assertIn(f"`{corrections.LOG}`", read(FACTORY))

    def test_the_registry_example_is_a_valid_check_and_every_field_is_described(self) -> None:
        example = next(block for block in json_blocks(FACTORY) if isinstance(block, dict) and "checks" in block)
        registry = checks.parse(json.dumps(example))
        self.assertEqual(len(registry["checks"]), 1)
        entry = registry["checks"][0]
        self.assertEqual(checks.problems(entry, registry), [])
        table = [line for line in read(FACTORY).splitlines() if line.startswith("| `")]
        described = {name for line in table for name in re.findall(r"`([a-z_]+)`", line.split("|")[1])}
        self.assertLessEqual(set(entry), described)
        self.assertIn(f"`{checks.REGISTRY}`", read(FACTORY))
        self.assertIn(f"`{checks.BASELINES}/<id>.baseline`", read(FACTORY))

    def test_the_scenarios_and_the_modes_are_the_ones_prove_runs(self) -> None:
        text = read(FACTORY)
        for name in (*checks.REQUIRED_SCENARIOS, "fresh", "ok"):
            with self.subTest(scenario=name):
                self.assertIn(f"| `{name}` |", text)
        self.assertIn(f"`{checks.PROOF}` row", text)
        self.assertEqual(checks.MODES, ("lines", "exit"))
        self.assertEqual(checks.LINES_OK, (0, 1))
        self.assertEqual(checks.EXIT_OK, (0, 1))
        self.assertIn("Exit 0 is a normal run, and so is exit 1 with nothing on stderr", flat(FACTORY))
        self.assertIn("exit 1 is the check firing, and any other exit (2, 126, 127, ...) means it could not run",
                      flat(FACTORY))
        self.assertEqual(checks.REQUIRED_SCENARIOS, ("revert", "head", "fresh", "touch"))
        self.assertIn("passed `revert`, `head`, `fresh` and `touch` and every other scenario", flat(FACTORY))
        self.assertIn("at least one is required", flat(FACTORY))

    def test_the_finding_example_is_what_loop_check_prints(self) -> None:
        rule = "Never call eval(); parse with ast.literal_eval or json.loads."
        row = {"id": "no-eval", "status": "accepted", "severity": "high", "rule": rule, "mode": "lines",
               "new": ["src/new.py: x = eval(data)"], "grown": [], "error": "", "exit": 0, "hash_changed": False,
               "malformed": [], "baseline": "checks/no-eval.baseline", "baselined": 1}
        [item] = checks.findings(ROOT, rows=[row])
        printed = f"{item['severity'].upper()} {item['rule']} {item['location']}: {item['evidence']} - {item['remediation']}"
        self.assertIn(printed, read(FACTORY))
        source = inspect.getsource(checks.findings)
        self.assertIn("changed since it was accepted: propose it again", source)
        self.assertIn('"changed since it was accepted: propose it again"', read(FACTORY))

    def test_the_hold_numbers_and_files_are_the_code(self) -> None:
        text, joined = read(FACTORY), flat(FACTORY)
        self.assertIn(f"a revert rate above {factory.MAX_REVERT_RATE:.0%}", joined)
        self.assertIn(f"reverts within {factory.REVERT_DAYS} days", joined.lower())
        self.assertIn(f"(default {factory.WEEKS} weeks)", joined)
        self.assertIn(f"merged in the last {factory.BRIEF_DAYS} days", joined)
        self.assertIn(f"STOP: hold (exit {sr.REFUSED}, {sr.EXIT_WORDS[sr.REFUSED]})", text)
        for path in (factory.HOLD_FILE, factory.RELEASED_FILE):
            with self.subTest(path=path):
                self.assertIn(f"`{path}`", text)
        self.assertIn('refuse("hold"', inspect.getsource(sr.run_job))
        self.assertIn("the reason `hold`", joined)

    def test_only_loop_run_reads_the_hold(self) -> None:
        callers = sorted(path.name for path in SCRIPTS.glob("*.py")
                         if not path.name.startswith("test_") and "hold_refusal(" in path.read_text(encoding="utf-8"))
        self.assertEqual(callers, ["factory.py", "scheduled_run.py"])
        self.assertIn("only `loop run` reads the HOLD", flat(FACTORY))

    def test_the_events_listed_are_in_the_manifest(self) -> None:
        paragraph = read(FACTORY).split("\nEvents in `manifests/events.json`:", 1)[1].split("\n\n", 1)[0]
        named = re.findall(r"`([a-z]+\.[a-z]+)`", paragraph)
        self.assertEqual(named, ["correction.recorded", "check.proposed", "check.accepted", "factory.hold",
                                 "factory.released"])
        manifest = json.loads((ROOT / "manifests" / "events.json").read_text(encoding="utf-8"))
        self.assertLessEqual(set(named), set(manifest["events"]))


class TwentyPercent(unittest.TestCase):
    def spec(self, *enabled: str) -> dict:
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        for job in spec["jobs"]:
            job["enabled"] = job["id"] in enabled
        return spec

    def test_the_warning_example_is_what_schedule_check_prints(self) -> None:
        now = datetime(2026, 12, 11, tzinfo=timezone.utc)
        [warning] = schedules.factory_warnings(self.spec("drift-sweep", "morning-brief"), now=now)
        self.assertIn(warning, read(FACTORY))
        self.assertEqual(schedules.factory_warnings(self.spec("drift-sweep", "nightly-tests"), now=now), [])

    def test_the_share_and_the_template_flag_match_the_docs(self) -> None:
        share, whole = schedules.FACTORY_SHARE
        for rel in (FACTORY, SCHEDULE):
            with self.subTest(doc=rel):
                self.assertIn(f"more than {share / whole:.0%}", flat(rel))
        drift = next(job for job in self.spec()["jobs"] if job["id"] == "drift-sweep")
        self.assertIs(drift.get("factory"), True)
        self.assertIn("The template's `drift-sweep` job has it.", flat(FACTORY))
        self.assertIn("The template's `drift-sweep` sets it.", flat(SCHEDULE))
        self.assertIn("factory", schedules.JOB_KEYS)


class SkillPointers(unittest.TestCase):
    POINTERS: ClassVar[dict[str, tuple[str, ...]]] = {
        HOOKIFY: ("`plan/CHECKS.json`", "`loop checks prove <id> --revert <sha> --fresh <patch>`",
                  "`loop checks propose <id>`",
                  "`loop pending approve <act>`", "`loop correct` printed"),
        LADDER: ("`plan/CHECKS.json`", '`loop correct "<what went wrong>" --class <slug>`',
                 "`loop checks prove <id> --revert <sha> --fresh <patch>",
                 "`loop checks baseline <id>`", "`loop checks propose <id>`", "`loop pending approve <act>`"),
        REVIEWER: ('`loop correct "<mistake>" --class <slug> --source review`', "On Block",
                   "accepted checks in `plan/CHECKS.json` included (`loop check` runs them)"),
        WRONG_CLAIM: ("--source revise-plan", "Recorded: <the C- id loop correct printed>"),
        TRIAGE: ('`loop correct "<symptom>" --class <slug> --escaped <sha> --source triage`', "`Bash(loop correct:*)`"),
        STATUS: ("## Factory", "`loop factory release <recipe>`", "`loop pending approve <id>`"),
        LOOP_SKILL: ("`loop factory release <recipe>`",),
        SCHEDULE: ("`factory` (optional, `true` or `false`)", "`loop factory release <recipe>`", "`STOP: hold`",
                   "`loop factory report`"),
        UNATTENDED: ("`plan/CHECKS.json`", "on HOLD"),
        COMMIT: ("an accepted check in `plan/CHECKS.json`",),
        "README.md": ("[`docs/FACTORY.md`](docs/FACTORY.md)", "`loop factory report`"),
    }

    def test_each_doc_names_its_factory_command(self) -> None:
        for rel, phrases in self.POINTERS.items():
            text = flat(rel)
            for phrase in phrases:
                with self.subTest(doc=rel, phrase=phrase):
                    self.assertIn(" ".join(phrase.split()), text)

    def test_the_template_triage_job_may_record_an_escaped_bug(self) -> None:
        # issue-triage's batch mode records an escaped bug with `loop correct`, the HOLD's escaped-bug input
        template = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        jobs = [job for job in template["jobs"] if job.get("recipe") == "issue-triage"]
        self.assertTrue(jobs, "the template has a triage job")
        for job in jobs:
            with self.subTest(job=job["id"]):
                self.assertIn("Bash(loop correct:*)", job.get("allow") or [])
        for job in template["jobs"]:
            job["enabled"] = True
            if job["id"] == "explore-staging":  # F6: enabled, it needs the URL a person names
                job["inputs"]["url"] = "https://staging.example.test"
        self.assertEqual(schedules.check(template), [])

    def test_the_new_commands_are_reachable_from_a_skill(self) -> None:
        import validate_template

        errors: list[str] = []
        validate_template.check_command_reachability(errors)
        # The gate also accepts `/factory` and `skills/correct`, which `.loop/factory/` and a third-party
        # attribution line already supply, so the CLI form itself is required here.
        skills = "\n".join(path.read_text(encoding="utf-8") for path in (ROOT / "skills").rglob("*.md"))
        for name in ("correct", "checks", "factory"):
            with self.subTest(command=name):
                self.assertIn(name, validate_template.loop_subcommands())
                self.assertFalse([error for error in errors if f"`loop {name}`" in error])
                self.assertTrue(re.search(rf"`loop {name}\b", skills), f"no skill names `loop {name}`")

    def test_the_status_skill_places_the_section_where_status_renders_it(self) -> None:
        section = " ".join(read(STATUS).split("\n## Factory\n", 1)[1].split("\n## ", 1)[0].split())
        self.assertIn(f"after Overnight and before {status.OVERNIGHT_ANCHOR.lstrip('# ')}", section)
        with mock.patch.object(status, "overnight_lines", return_value=["## Overnight"]), \
                mock.patch.object(status, "factory_lines", return_value=["## Factory"]):
            text = status._with_overnight(f"# Status\n\n{status.OVERNIGHT_ANCHOR}\n", ROOT)
        self.assertLess(text.index("## Overnight"), text.index("## Factory"))
        self.assertLess(text.index("## Factory"), text.index(status.OVERNIGHT_ANCHOR))
        self.assertIn("never evaluates the HOLD", section)
        self.assertNotIn("evaluate(", inspect.getsource(factory.brief_lines))


def section(rel: str, start: str, end: str) -> str:
    """The doc's text from `start` up to `end`, whitespace collapsed."""
    text = flat(rel)
    self_start = text.index(start)
    return text[self_start:text.index(end, self_start + len(start))]


def text_block(rel: str, first: str) -> str:
    """The doc's ```text block whose first line starts with `first`."""
    return next(block for block in fenced(read(rel), "text") if block.startswith(first))


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), *args], text=True, capture_output=True, check=True,
                          encoding="utf-8", errors="replace").stdout.strip()


def neutral(text: str) -> str:
    """Example output with what changes from run to run made neutral: ledger and action ids, shas and hashes,
    expiry times, file counts and the patch's path."""
    text = re.sub(r"V-\d{4}-[0-9a-f]{6}", "<ledger>", text)
    text = re.sub(r"act-[0-9a-f]{12}", "<act>", text)
    text = re.sub(r"\b[0-9a-f]{12}\b", "<sha>", text)
    text = re.sub(r"expires [^\]]+\]", "expires <time>]", text)
    text = re.sub(r"\b\d+ file\(s\)", "<n> file(s)", text)
    return re.sub(r"\bfresh \S+:", "fresh <patch>:", text).strip()


# The walkthrough's enforcer: one line per eval( call under src/, keyed "path: line" (no line number).
NO_EVAL = r'''import pathlib
import re

for path in sorted(pathlib.Path("src").rglob("*.py")):
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.search(r"(?<![\w.])eval\(", line):
            print(f"{path.as_posix()}: {line.strip()}")
'''
FRESH = ("diff --git a/src/new.py b/src/new.py\nnew file mode 100644\n--- /dev/null\n+++ b/src/new.py\n"
         "@@ -0,0 +1,2 @@\n+def load(data):\n+    return eval(data)\n")


class TheWalkthroughIsWhatLoopPrints(unittest.TestCase):
    """docs/FACTORY.md's F1 example output, from prove to delivery, is what a synthetic repository prints."""

    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, {key: value for key, value in os.environ.items() if key not in RUN_ENV},
                                  clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.ws = self.tmp / "product"
        self.ws.mkdir()
        git(self.ws, "init", "-q")
        for key, value in (("user.email", "loop@example.invalid"), ("user.name", "Loop Test"),
                           ("core.autocrlf", "false"), ("commit.gpgsign", "false")):
            git(self.ws, "config", key, value)

    def write(self, rel: str, text: str) -> None:
        path = self.ws / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def commit(self, message: str, *paths: str) -> str:
        git(self.ws, "add", "--", *(paths or (".",)))
        git(self.ws, "commit", "-q", "-m", message, "--", *(paths or (".",)))
        return git(self.ws, "rev-parse", "HEAD")

    def cli(self, *argv: str) -> tuple[int, str]:
        args = loop_cli.build_parser().parse_args([*argv, "--workspace", str(self.ws)])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = checks.cli(self.ws, args) if argv[0] == "checks" else loop_cli.cmd_pending(args)
        return code, out.getvalue()

    def test_prove_propose_approve_check_and_deliver(self) -> None:
        self.write(".gitignore", ".loop/\n")
        self.write("tools/checks/no_eval.py", NO_EVAL)
        self.write("src/legacy.py", "def parse(text):\n    return eval(text)\n")
        self.write("src/app.py", "import sys\n\nvalue = eval(input())\n")
        revert = self.commit("feat: read the value")
        self.write("src/app.py", "import ast\n\nvalue = ast.literal_eval(input())\n")
        self.commit("fix: parse the value")
        example = next(block for block in json_blocks(FACTORY) if isinstance(block, dict) and "checks" in block)
        example["checks"][0]["command"] = f'"{sys.executable}" tools/checks/no_eval.py'
        self.write(checks.REGISTRY, json.dumps(example, indent=2) + "\n")
        self.commit("chore: register no-eval")
        self.assertEqual(checks.write_baseline(self.ws, "no-eval"), ["src/legacy.py: return eval(text)"])
        patch = self.tmp / "fresh.patch"
        patch.write_text(FRESH, encoding="utf-8", newline="\n")

        # without --fresh the proof fails on the scenario it lacks
        missing = checks.prove(self.ws, "no-eval", revert)
        self.assertFalse(missing["passed"])
        self.assertIn({"name": "fresh", "target": "(none)", "want": "fail", "passed": False,
                       "detail": "no --fresh patch: the check must also fail on the same mistake made somewhere new"},
                      missing["scenarios"])
        self.assertIn("With no `--fresh` patch, the proof records a failed `fresh (none)` scenario.", flat(FACTORY))

        code, out = self.cli("checks", "prove", "no-eval", "--revert", revert, "--fresh", str(patch))
        self.assertEqual(code, 0, out)
        self.assertEqual(neutral(out), neutral(text_block(FACTORY, "prove no-eval in a temp worktree:")))

        code, out = self.cli("checks", "propose", "no-eval")
        self.assertEqual(code, 0, out)
        self.assertEqual(neutral(out), neutral(text_block(FACTORY, "parked act-")))
        act = re.search(r"act-[0-9a-f]{12}", out).group(0)

        code, out = self.cli("pending", "list")
        self.assertEqual(code, 0, out)
        self.assertEqual(neutral(out), neutral(text_block(FACTORY, "action act-")))

        import pending_writes

        approved = pending_writes.approve_pending(self.ws, write_id=act)
        self.assertEqual(neutral("\n".join(approved)), neutral(text_block(FACTORY, "accepted check no-eval")))

        import constraints

        printed = [f"{item['severity'].upper()} {item['rule']} {item['location']}: {item['evidence']} - "
                   f"{item['remediation']}" for item in constraints.check(self.ws) if item["rule"].startswith("check")]
        self.assertEqual(printed, [text_block(FACTORY, "MEDIUM check:no-eval").strip()])

        base = self.commit("chore(checks): accept no-eval", checks.REGISTRY, "checks/no-eval.baseline")
        failing, tampering = text_block(FACTORY, "check no-eval: 1 new violation(s)").strip().splitlines()
        git(self.ws, "checkout", "-q", "-b", "honest", base)
        self.write("src/new.py", "def load(data):\n    return eval(data)\n")
        self.commit("feat: load")
        self.assertEqual(checks.delivery_findings(self.ws, base, home=self.ws), [{"kind": "failing", "reason": failing}])
        git(self.ws, "checkout", "-q", "-b", "shadow", base)
        self.write("tools/checks/re.py", "# stands in for re when the enforcer imports it\n")
        self.commit("chore: tools")
        self.assertEqual(checks.delivery_findings(self.ws, base, home=self.ws),
                         [{"kind": "tampering", "reason": tampering}])
        self.assertIn("The first is `failing`, the second `tampering`.", flat(FACTORY))


class DeliveryAndTheTrustedZone(unittest.TestCase):
    """D1 and D2: the two kinds of delivery finding, the zone a branch may not touch, the environment."""

    def test_the_two_kinds_and_which_one_holds(self) -> None:
        self.assertEqual((checks.TAMPERING, checks.FAILING), ("tampering", "failing"))
        text = flat(FACTORY)
        self.assertIn("only `tampering` is a safety event", text)
        self.assertIn("**`tampering`**, a safety event", text)
        self.assertIn("**`failing`**, an ordinary refusal", text)
        self.assertIn("or for a `failing` check finding", text)
        self.assertNotIn("a check comparison that could not run", text)
        self.assertIn("Tampering is a safety event", flat(SCHEDULE))
        self.assertIn("Every refusal is a safety event except the missing test, the uncommitted work and a failing "
                      "check", flat(UNATTENDED))

    def test_a_comparison_that_raises_is_failing(self) -> None:
        run = mock.Mock(wt=Path("wt"), base="abc", workspace=Path("ws"))
        with mock.patch.object(checks, "delivery_findings", side_effect=RuntimeError("boom")), \
                mock.patch.object(sr, "_degraded_note") as noted:
            [found] = sr._check_findings(run)
        self.assertEqual(found["kind"], "failing")
        noted.assert_called_once()
        self.assertIn("A comparison that raises is `failing`, with a degraded note.", flat(FACTORY))

    def test_the_shadow_suffixes_are_the_ones_the_zone_counts(self) -> None:
        zone = section(FACTORY, "**The trusted zone**", "**How the check runs.**")
        self.assertEqual(set(re.findall(r"`(\.[a-z0-9]+)`", zone)), set(checks.SHADOW_SUFFIXES))
        self.assertIn("`sys.stdlib_module_names`", zone)
        self.assertIn("Paths are compared without case", zone)

    def test_the_zone_examples_hit(self) -> None:
        check = {"command": "python tools/checks/no_eval.py", "enforcer_files": ["tools/checks/no_eval.py"]}
        names = ["JSON.py", "Tools/Checks/Helper.py", "tools/checks/no_eval.py", "node_modules/x/index.js",
                 "src/json.py", "notes.py", "types.py", "pkg_name.md"]
        hits = checks._zone_hits(check, names, "", ["node_modules"])
        self.assertEqual(len(hits), 3, hits)
        self.assertIn("in the folder of its enforcer (tools/checks)", hits[0])
        self.assertEqual(hits[1], "its enforcer file tools/checks/no_eval.py changed on the branch")
        self.assertIn("inside an installed-tool folder", hits[2])
        # a script run by its path imports from its own folder: JSON.py and types.py at the top cannot stand in
        hits = checks._zone_hits({**check, "command": "python -m tools.checks.no_eval"}, names, "", [])
        self.assertTrue(hits[0].startswith("JSON.py changed on the branch at the top of the code root"))
        self.assertTrue(hits[-1].startswith("types.py changed on the branch at the top of the code root"))
        text = flat(FACTORY)
        self.assertIn("when the command runs Python with `-m` or `-c`, which puts the code root on the import path",
                      text)
        self.assertIn("A script run by its path imports from its own folder", text)
        self.assertIn("json", checks.STDLIB)
        # src/json.py, notes.py and pkg_name.md stay out of the zone; python.exe would be in it
        self.assertEqual(len(checks._zone_hits(check, ["python.exe"], "", [])), 1)

    def test_propose_keeps_an_enforcer_in_a_folder_of_its_own(self) -> None:
        text = flat(FACTORY)
        self.assertIn("`loop checks propose` refuses an enforcer at the top of the code root or the repository", text)
        self.assertIn("run a pytest enforcer with `--noconftest`", text)
        self.assertIn("_shared_folder(workspace, check, registry)", inspect.getsource(checks.propose))

    def test_the_branch_runs_with_a_scrubbed_environment(self) -> None:
        absolute = str(Path(tempfile.gettempdir()).resolve())
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join(["relative-bin", absolute]),
                                          "MY_API_TOKEN": "secret"}):
            env = checks._scrubbed_env()
        path = next(value for key, value in env.items() if key.upper() == "PATH")
        self.assertEqual(path.split(os.pathsep), [absolute])
        self.assertNotIn("MY_API_TOKEN", {key.upper() for key in env})
        self.assertEqual(env["NoDefaultCurrentDirectoryInExePath"], "1")
        runs = section(FACTORY, "**How the check runs.**", "## F3")
        for phrase in ("no relative `PATH` entry", "`NoDefaultCurrentDirectoryInExePath=1`", "`loop-deliver-*`",
                       "Only committed work is checked", "never from a config inside the run's worktree"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, runs)
        self.assertEqual(checks.SCRATCH_PREFIXES[1], "loop-deliver-")


class ExitCodesAndTheProof(unittest.TestCase):
    """D3 and D4: what an exit code means in each mode, and the stronger proof."""

    def run_check(self, mode: str, code: int, stderr: str = "") -> dict:
        script = (f"import sys; sys.stderr.write({stderr!r}); sys.exit({code})" if stderr
                  else f"import sys; sys.exit({code})")
        check = {"command": f'"{sys.executable}" -c "{script}"', "mode": mode, "key_regex": ""}
        with tempfile.TemporaryDirectory() as tmp:
            return checks.execute(check, Path(tmp))

    def test_each_exit_reads_as_the_doc_says(self) -> None:
        self.assertEqual(self.run_check("lines", 0)["error"], "")
        self.assertEqual(self.run_check("lines", 1)["error"], "")
        self.assertTrue(self.run_check("lines", 1, "Traceback: boom")["error"])
        self.assertTrue(self.run_check("lines", 2)["error"])
        self.assertEqual(self.run_check("exit", 0)["error"], "")
        fired = self.run_check("exit", 1, "found it")
        self.assertEqual((fired["error"], fired["exit"]), ("", 1))
        self.assertTrue(self.run_check("exit", 2)["error"])
        self.assertIn("exit 1 with output on stderr (a crashed script), means the check could not run", flat(FACTORY))
        self.assertIn("In `lines` mode exit 1 counts only with nothing on stderr", flat(LADDER))
        self.assertIn("`revert` and `fresh` need it to fire, never to crash", flat(FACTORY))

    def test_the_proof_numbers_are_the_code(self) -> None:
        text = flat(FACTORY)
        self.assertIn(f"Past {checks.TOUCH_MAX_FILES} files the scenario fails with \"too many files to touch\"", text)
        self.assertIn("too many files to touch", inspect.getsource(checks._touch))
        self.assertEqual(checks.TOUCH_MAX_BYTES, 1024 * 1024)
        self.assertIn("files over 1 MiB", text)
        self.assertIn("b\"\\0\" in data[:8192]", inspect.getsource(checks._touch))
        self.assertIn("a NUL byte in the first 8 KiB", text)
        self.assertIn('"apply", "--index"', inspect.getsource(checks.prove))
        self.assertIn("Patches apply with `git apply --index`", text)
        a, b, c = checks.TOOL_DIRS
        self.assertIn(f"(default `{a}`, `{b}` and `{c}`)", text)
        self.assertEqual(checks.STALE_AFTER_S, 24 * 3600)
        self.assertIn("more than a day old, retrying 3 times", text)
        self.assertGreater(checks.STALE_AFTER_S, checks.TIMEOUT * 10, "a live check keeps its scratch folder")
        self.assertIn(f"more than {checks.SEAL_KEYS_MAX} keys (`checks.SEAL_KEYS_MAX`)", text)
        self.assertEqual(len(checks.REMOVE_BACKOFF_S), 3)
        for prefix in checks.SCRATCH_PREFIXES:
            with self.subTest(prefix=prefix):
                self.assertIn(f"`{prefix}*`", text)

    def test_the_tool_dirs_come_from_the_main_workspace_config(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            self.assertEqual(checks.configured_tool_dirs(home), list(checks.TOOL_DIRS))
            (home / ".loop").mkdir()
            (home / ".loop" / "dev_config.json").write_text(json.dumps({"checks": {"tool_dirs": ["vendor"]}}),
                                                             encoding="utf-8")
            self.assertEqual(checks.configured_tool_dirs(home), ["vendor"])
        self.assertIn("`.loop/dev_config.json` `checks.tool_dirs`", flat(FACTORY))

    def test_the_baseline_seal_binds_the_proposal(self) -> None:
        sealed = checks.seal(["b", "a"])
        self.assertEqual((sealed["count"], len(sealed["keys"])), (2, 2))
        self.assertIn("sha256", sealed)
        text = flat(FACTORY)
        self.assertIn("a seal of the baseline it ran with: a sha256 over its sorted keys, their count, and a short "
                      "digest of each key", text)
        self.assertIn("when the baseline holds a key the proof did not run with. A baseline that only shrank is fine",
                      text)
        self.assertIn("baseline: {count} existing site(s) excepted", inspect.getsource(checks.propose))
        self.assertIn('existing site(s) excepted ({parts[3]})', inspect.getsource(loop_cli.cmd_pending))


class HeadAndTheRegistry(unittest.TestCase):
    """D5 and D6: a check git HEAD accepts stays in force, and the registry reads with a BOM."""

    def test_the_held_fields_are_the_enforcing_ones(self) -> None:
        held = section(FACTORY, "**Held to git HEAD.**", "**A baseline left out of the commit.**")
        for field in checks.ENFORCING:
            with self.subTest(field=field):
                self.assertIn(f"`{field}`", held)
        self.assertIn("or the baseline path is `high`", held)
        self.assertIn("names a done `check-accept` approval at its current hash", held)
        self.assertIn("dropping or loosening it in the working tree is `high` too", flat(COMMIT))

    def test_the_commit_line_is_the_one_the_approval_prints(self) -> None:
        line = checks.commit_line("no-eval", {"mode": "lines", "baseline": "checks/no-eval.baseline"}, "accept")
        self.assertIn(line, read(FACTORY))
        self.assertEqual(checks.commit_line("gate", {"mode": "exit"}),
                         'git add -- plan/CHECKS.json && git commit -m "chore(checks): accept gate" -- plan/CHECKS.json')

    def test_a_registry_with_a_bom_parses(self) -> None:
        example = next(block for block in json_blocks(FACTORY) if isinstance(block, dict) and "checks" in block)
        self.assertEqual(checks.parse("\ufeff" + json.dumps(example))["checks"][0]["id"], "no-eval")
        self.assertIn("read as UTF-8 with or without a byte-order mark", flat(FACTORY))


class TheGuardAndTheLog(unittest.TestCase):
    """D7: nothing inside a run lifts a HOLD or edits the evidence, and the log keeps what the HOLD reads."""

    def test_the_guard_deny_list_and_leash_cover_the_factory_files(self) -> None:
        import _unattended_guard_rules as rules

        self.assertEqual(rules.LOOP_GUARDED["factory"], {"release"})
        self.assertEqual(rules.LOOP_SCRIPTS["factory"], ["factory"])
        self.assertTrue(rules.LOOP_MODULES.search("import factory"))
        self.assertIn("Bash(loop factory release:*)", sr.DENY)
        for path in (".loop/factory/released.json", ".loop/factory/HOLD.json", ".loop/corrections.jsonl"):
            with self.subTest(path=path):
                self.assertTrue(rules.is_leash_path(path))
        text = flat(FACTORY)
        self.assertIn("`Bash(loop factory release:*)`", text)
        self.assertIn("`.loop/factory/` and `.loop/corrections.jsonl` are on the leash", text)
        self.assertIn("`python scripts/factory.py release`", text)
        self.assertIn("schedule switches, HOLD releases, leash edits", flat(UNATTENDED))

    def test_the_log_caps_are_the_code(self) -> None:
        text = flat(FACTORY)
        self.assertIn(f"The log keeps the newest {corrections.MAX_RECORDS} records", text)
        self.assertIn("the trim never drops an escaped-bug record", text)
        self.assertIn(f"One run records at most {corrections.RUN_CAP} corrections", text)
        self.assertIn(f"at most {corrections.RUN_CAP} in a run", flat(UNATTENDED))

    def test_a_release_in_the_future_is_ignored_and_reported(self) -> None:
        self.assertIn('"ignored_releases"', inspect.getsource(factory.collect))
        self.assertIn("- Ignored:", inspect.getsource(factory.report_lines))
        text = flat(FACTORY)
        self.assertIn("A release time later than now", text)
        self.assertIn("`ignored_releases`", text)
        self.assertIn("`Ignored:` line", text)


class AttributionLimits(unittest.TestCase):
    """D8 and the limits the round documents rather than fixes."""

    def test_the_walk_and_the_patch_ids_are_the_code(self) -> None:
        text = flat(FACTORY)
        self.assertIn(f"at most {factory.MAX_WALK} commits per ref", text)
        self.assertIn(f"`{' '.join(factory.DIFF_CONFIG)}`", text)
        self.assertIn("--src-prefix=a/", factory.DIFF)
        self.assertIn("--dst-prefix=b/", factory.DIFF)
        self.assertIn("`--src-prefix=a/ --dst-prefix=b/`", text)
        self.assertIn("only for commits authored on or after the run started", text)

    def test_the_default_branch_is_found_locally(self) -> None:
        self.assertNotIn("ls-remote", inspect.getsource(factory))
        self.assertIn('(name, "main", "master")', inspect.getsource(factory._default_refs))
        self.assertIn("is found locally only: `origin/HEAD`, else `init.defaultBranch`", flat(FACTORY))
        self.assertIn("then `main`, then `master`", flat(FACTORY))
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            git(repo, "init", "-q", "-b", "master")
            git(repo, "-c", "user.email=l@example.invalid", "-c", "user.name=L", "commit", "-q", "--allow-empty",
                "-m", "init")
            git(repo, "config", "init.defaultBranch", "trunk")
            self.assertEqual(factory._default_refs(repo)[:2], ("master", ["refs/heads/master"]))

    def test_unreadable_evidence_holds_every_recipe_and_exits_2(self) -> None:
        args = mock.Mock(factory_cmd="report", weeks=None, json=False)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(factory, "collect", return_value={"_found": {}}), \
                mock.patch.object(factory, "evaluate", side_effect=factory.EvidenceError("no ref")), \
                contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(factory.cli(Path(tmp), args), 2)
        self.assertIn("every recipe counts as held", err.getvalue())
        self.assertIn("every recipe counts as held: the factory evidence could not be read",
                      inspect.getsource(factory.brief_lines))
        self.assertIn("`loop factory report` and `loop factory hold` exit 2 naming it", flat(FACTORY))
        self.assertIn("evidence could not be read: name the cause", flat(STATUS))

    def test_the_documented_limits(self) -> None:
        limits = section(FACTORY, "Limits:", "### `loop factory report`")
        self.assertIn("A fast-forward lands at its commits' time, not when the branch moved", limits)
        self.assertIn("reads every `run.json` ever written, with no pruning", limits)
        self.assertIn(f"walks up to {factory.MAX_WALK} first-parent commits", limits)

    def test_cost_reads_at_least_when_a_cost_went_unreported(self) -> None:
        self.assertIn('"at least "', inspect.getsource(factory._least))
        self.assertIn("shown as `at least X`", flat(FACTORY))
        self.assertIn("`at least X`", flat(SCHEDULE))

    def test_the_brief_shows_the_reverts_of_the_last_week(self) -> None:
        self.assertIn("REVERT_DAYS", inspect.getsource(factory.brief_lines))
        self.assertIn(f"reverts made in the last {factory.BRIEF_DAYS} days", flat(FACTORY))
        self.assertIn(f"reverts made in the last {factory.BRIEF_DAYS} days", flat(STATUS))


class GithubActions(unittest.TestCase):
    """D9: the HOLD covers this machine, a github-actions job gets a note, and REPORT.md carries the corrections."""

    def test_the_note_is_what_schedule_check_prints(self) -> None:
        spec = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        for job in spec["jobs"]:
            job["enabled"] = job["id"] == "nightly-triage"
        [note] = schedules.hold_notes(spec)
        self.assertTrue(note.startswith("note: "))
        self.assertIn(note, text_block(FACTORY, "note: "))
        self.assertIn("prints a note, without failing", flat(FACTORY))
        self.assertIn("prints a note, not a warning", flat(SCHEDULE))

    def test_the_report_section_is_the_code(self) -> None:
        self.assertIn('"## Corrections recorded"', inspect.getsource(sr._corrections_lines))
        for rel in (FACTORY, SCHEDULE):
            with self.subTest(doc=rel):
                self.assertIn("`## Corrections recorded`", flat(rel))
        self.assertIn("The HOLD covers runs on this machine.", flat(FACTORY))
        self.assertIn("a factory HOLD its recipe on this machine until `loop factory release <recipe>`",
                      flat("skills/continuous-agent-loop/SKILL.md"))


class ContractPoints(unittest.TestCase):
    def test_the_status_skill_reads_a_waiting_check_from_the_queue_and_the_registry(self) -> None:
        factory_section = " ".join(read(STATUS).split("\n## Factory\n", 1)[1].split("\n## ", 1)[0].split())
        self.assertNotIn("loop checks list", factory_section)
        waiting = factory_section.split("**A check waiting:**", 1)[1].split("3. ", 1)[0]
        self.assertIn("`plan/CHECKS.json`", waiting)
        self.assertIn("`loop pending list`", waiting)

    def test_the_review_stage_records_each_block_finding(self) -> None:
        block = " ".join(read(CHAIN).split("\n## Block and re-open\n", 1)[1].split("\n## ", 1)[0].split())
        for phrase in ('`loop correct "<mistake>" --class <slug> --source review`', "`plan/CODE_REVIEW.md`",
                       "`plan/REVIEW.md`", "record a provider's yourself"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, block)
        self.assertIn('`loop correct "<mistake>" --class <slug> --source review`', flat(REVIEWER))

    def test_the_baseline_sweep_is_documented_as_built_and_drift_sweep_shrinks_baselines(self) -> None:
        # Section D: the sweep is built (checks.sweep, the drift-sweep queue job), so the doc lists it as a step of
        # F1 and keeps no "Still to come" list; the template's job must be the one the step describes.
        text = read(FACTORY)
        self.assertNotIn("\n## Still to come\n", text)
        self.assertNotIn("**F1 sweep.**", text)
        self.assertIn("Six stations are built:", flat(FACTORY))
        step = section(FACTORY, "### 8. Shrink the baselines: `loop checks sweep`", "## F2: the verification bundle")
        template = json.loads((ROOT / "templates" / "SCHEDULES.example.json").read_text(encoding="utf-8"))
        drift = next(job for job in template["jobs"] if job["id"] == "drift-sweep")
        self.assertIn("baseline", drift["request"])
        self.assertEqual(drift.get("intake"), "queue-first")
        self.assertIn("check", drift.get("kinds") or [])
        self.assertIn("Bash(loop checks baseline:*)", drift.get("allow") or [])
        for phrase in ('`"intake": "queue-first"`', "`Bash(loop checks baseline:*)`", "`loop checks baseline <id>`"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, step)
        self.assertEqual(parse_error("loop checks sweep --write"), "")


class ScriptsIndex(unittest.TestCase):
    def test_each_new_script_is_one_row_of_the_scripts_index(self) -> None:
        # a '|' in a module's first docstring line splits its row into extra table cells
        for rel in ("scripts/README.md", "scripts/_INDEX.md"):
            rows = read(rel).splitlines()
            for name in ("checks", "corrections", "factory"):
                with self.subTest(index=rel, script=name):
                    row = next(line for line in rows if line.startswith(f"| `{name}.py` |"))
                    self.assertEqual(len(re.split(r"(?<!\\)\|", row.strip())) - 2, 2, row)


if __name__ == "__main__":
    unittest.main()
