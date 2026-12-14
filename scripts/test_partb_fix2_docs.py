"""Part B fix round 2, section X3: what the docs say about scheduled runs matches the code.

Each test reads the doc lines a fix changed and checks them against the code they describe: the run brief,
the dev config read from the main workspace, the leash and the CI warning, `schedule on` after a refused dry
run, the kill switch, the agent's credentials, the `commit --path` refusals, the unattended deploy note,
the routing decisions, and no approval gate for eval cases or constraint checks (B-DOC-03). A doc that
drifts from the code fails here. Synthetic data only; nothing touches the network.
"""
from __future__ import annotations

import contextlib
import io
import inspect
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
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as rules  # noqa: E402
import chain_router  # noqa: E402
import dev  # noqa: E402
import loop_cli  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import session_lifecycle  # noqa: E402
import verification  # noqa: E402

SCHEDULE = "docs/LOOP_SCHEDULE.md"
UNATTENDED = "skills/loop-engine/unattended.md"
STOP_ROLLBACK = "docs/shared/stop-rollback.md"
LOOP_SKILL = "skills/continuous-agent-loop/SKILL.md"
HOSTS = "skills/continuous-agent-loop/references/hosts.md"
CHAIN = "skills/loop-engine/chain.md"
TRIAGE = "skills/issue-triage/SKILL.md"
AUDIT = "skills/automation-audit-ops/SKILL.md"
DEPLOY_APPROVAL = "skills/deploy/approval-and-secrets.md"
# The docs a scheduled run, or a person setting one up, reads.
RUN_DOCS = (SCHEDULE, UNATTENDED, STOP_ROLLBACK, LOOP_SKILL, HOSTS, CHAIN, TRIAGE, AUDIT, DEPLOY_APPROVAL,
            "skills/commit/SKILL.md", "skills/test/SKILL.md", "skills/lint/SKILL.md", "skills/format/SKILL.md",
            "skills/autonomous-agent-harness/references/details.md", "README.md")
CI_SAMPLES = (".github/workflows/x.yml", ".github/actions/x/action.yml", ".gitlab-ci.yml", ".circleci/config.yml",
              "azure-pipelines.yml", "Jenkinsfile", ".buildkite/pipeline.yml")


def read(rel: str) -> str:
    return (ROOT / rel).read_text(encoding="utf-8").replace("\r\n", "\n")


def flat(rel: str) -> str:
    """The doc with its whitespace collapsed, so a phrase may wrap across lines."""
    return " ".join(read(rel).split())


def section(rel: str, heading: str) -> str:
    """One section, up to the next heading as high, whitespace collapsed."""
    lines = read(rel).splitlines()
    level = len(heading) - len(heading.lstrip("#"))
    body = []
    for line in lines[lines.index(heading) + 1:]:
        found = re.match(r"(#{1,6}) ", line)
        if found and len(found.group(1)) <= level:
            break
        body.append(line)
    return " ".join(" ".join(body).split())


def ticked(text: str) -> list[str]:
    """The code spans of a doc, fenced blocks left out so their backticks do not shift the pairs."""
    return re.findall(r"`([^`\n]+)`", re.sub(r"^```.*?^```", "", text, flags=re.S | re.M))


def covers(pattern: str, path: str) -> bool:
    """Whether a doc's path pattern (`dir/**`, `dir/`, `settings*.json`) names `path`, case ignored."""
    pattern = pattern.strip()
    regex = re.escape(pattern.rstrip("/")).replace(r"/\*\*", r"(?:/.*)?").replace(r"\*", r"[^/]*")
    if pattern.endswith("/"):
        regex += r"(?:/.*)?"
    return re.fullmatch(regex, path, re.I) is not None


def sample(pattern: str) -> str:
    """A concrete path a doc's pattern names."""
    return pattern.replace("/**", "/x/y.yml").replace("*", ".local").rstrip("/") + ("/x" if pattern.endswith("/") else "")


class RunBriefAndDevConfig(unittest.TestCase):
    def test_the_run_brief_is_named_where_a_run_reads_it(self) -> None:
        self.assertEqual(session_lifecycle.UNATTENDED_READ, f"{sr.RUN_BRIEF}/unattended.md")
        self.assertIn(f"`{session_lifecycle.UNATTENDED_READ}`", flat(UNATTENDED))
        self.assertIn(f"`{sr.RUN_BRIEF}/AGENTS.md`", flat(UNATTENDED))
        schedule = flat(SCHEDULE)
        self.assertIn(f"`{sr.RUN_BRIEF}/`", schedule)
        self.assertIn("(`brief-missing`)", schedule)
        self.assertIn('"brief-missing"', inspect.getsource(sr))
        self.assertIn("`Inputs`", schedule)
        self.assertIn("`Inputs:`", flat(UNATTENDED))
        job = {"id": "j", "request": "r", "done_when": "d", "stop_at": "review", "inputs": {"a": 1}}
        prompt = sr.thin_prompt("rid", job, "202612100300").splitlines()
        self.assertTrue(prompt[0].startswith(f"Read {sr.RUN_BRIEF}/AGENTS.md and {session_lifecycle.UNATTENDED_READ}"))
        self.assertIn('Inputs: {"a":1}', prompt)
        for rel in (LOOP_SKILL, AUDIT):
            with self.subTest(doc=rel):
                self.assertIn(f"`{sr.RUN_BRIEF}/`", flat(rel))

    def test_the_dev_config_is_the_main_workspaces(self) -> None:
        self.assertIn("a copy in the worktree (the agent's to edit) changes nothing",
                      " ".join(inspect.getdoc(verification.config_home).split()))
        for rel in (SCHEDULE, UNATTENDED, "skills/test/SKILL.md", "skills/lint/SKILL.md", "skills/format/SKILL.md"):
            with self.subTest(doc=rel):
                text = flat(rel)
                self.assertIn(f"`{sr.HOME_ENV}`", text)
                self.assertIn("changes nothing", text)
        self.assertIn("`test.command`", section(SCHEDULE, "## Scheduled runs: `plan/SCHEDULES.json`"))
        self.assertIn("(`no-test-command`)", flat(SCHEDULE))
        self.assertIn('"no-test-command"', inspect.getsource(sr))
        self.assertIn("`test.command`", flat(LOOP_SKILL))

    def test_the_gitignore_lines_are_the_ones_init_writes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.assertTrue(schedules._ignore_loop_state(Path(tmp)))  # noqa: SLF001
            lines = [line for line in (Path(tmp) / ".gitignore").read_text(encoding="utf-8").splitlines() if line]
        self.assertEqual(lines, [".loop/*", "!.loop/dev_config.json"])
        for rel in (SCHEDULE, LOOP_SKILL):
            with self.subTest(doc=rel):
                for line in lines:
                    self.assertIn(f"`{line}`", flat(rel))
                self.assertNotRegex(flat(rel), r"adds `\.loop/` to `?\.gitignore")
        self.assertIn(".loop/* except dev_config.json", read("skills/autonomous-agent-harness/references/details.md"))


class LeashAndCI(unittest.TestCase):
    def leash_cell(self) -> list[str]:
        # The leash spans rows: the Part B row, kept word for word, and the factory's records on their own row.
        rows = [line for line in read(UNATTENDED).splitlines() if "Edit the leash:" in line]
        self.assertTrue(rows)
        return [item for row in rows for item in ticked(row.split("Edit the leash:", 1)[1]) if " " not in item]

    def test_every_path_the_contract_lists_is_on_the_leash(self) -> None:
        for item in self.leash_cell():
            with self.subTest(item=item):
                self.assertTrue(rules.is_leash_path(sample(item)), sample(item))

    def test_every_file_the_guard_leashes_is_listed(self) -> None:
        listed = self.leash_cell()
        for path in rules.LEASH_SAMPLES:
            if path.startswith(".loop-engineer/") or not rules.is_leash_path(path):
                continue  # a bare folder is leash only for commands that move or delete it
            with self.subTest(path=path):
                self.assertTrue(any(covers(item, path) for item in listed), path)

    def test_the_ci_entry_points_are_documented_and_leashed(self) -> None:
        for path in CI_SAMPLES:
            self.assertTrue(rules.is_leash_path(path), path)
        for rel in (SCHEDULE, HOSTS, UNATTENDED):
            items = ticked(read(rel))
            for path in CI_SAMPLES:
                with self.subTest(doc=rel, path=path):
                    self.assertTrue(any(covers(item, path) for item in items), path)

    def test_the_push_trigger_warning_is_documented(self) -> None:
        spec = {"jobs": [{"id": "nightly-tests", "host": "github-actions", "delivery": "branch"}]}
        warning = " ".join(schedules.delivery_warnings(spec))
        for word in ("loop/auto/**", "branches-ignore"):
            self.assertIn(word, warning)
        self.assertEqual(schedules.delivery_warnings({"jobs": [{"id": "j", "host": "cron", "delivery": "branch"}]}), [])
        for rel in (SCHEDULE, HOSTS, AUDIT):
            with self.subTest(doc=rel):
                self.assertIn("`loop/auto/**`", flat(rel))
                self.assertIn("`loop schedule check`", flat(rel))
                self.assertIn("warn", flat(rel))
        for rel in (SCHEDULE, HOSTS):
            self.assertIn("`branches-ignore`", flat(rel))


class TurningOnAndOff(unittest.TestCase):
    def test_schedule_on_needs_a_clean_newest_dry_run(self) -> None:
        documented = re.search(r"`(- would refuse \(<code>\): \.\.\.)`", read(SCHEDULE))
        self.assertIsNotNone(documented)
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp) / "REPORT.md"
            report.write_text(f"STOP: dry-run\n\n{documented.group(1)}\n", encoding="utf-8")
            self.assertEqual(schedules.dry_run_refusals(report), [documented.group(1)])
        on = section(SCHEDULE, "## Turning a job on")
        self.assertIn("the newest one must be clean", on)
        self.assertIn("the job stays off (exit 2)", on)
        self.assertIn("no `would refuse` line", flat(LOOP_SKILL))

    def test_only_unsetting_lifts_loop_automation_off(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"LOOP_AUTOMATION": "off"}):
            self.assertFalse(schedules.kill_switch(tmp).exists())
            self.assertTrue(sr.automation_off(tmp))  # nothing `schedule on` removes would turn it back on
        kill = next(line for line in section(SCHEDULE, "## After a run").split("- ") if line.startswith("Kill switch"))
        self.assertIn("only unsetting it lifts that", kill)
        self.assertIn("`loop schedule on` removes it", kill)
        self.assertNotRegex(kill, r"`loop schedule on` (?:lifts|clears) (?:it|either|both|`LOOP_AUTOMATION)")
        self.assertIn("`LOOP_AUTOMATION=off`, which only unsetting lifts", flat(LOOP_SKILL))


class Credentials(unittest.TestCase):
    def test_the_env_names_are_the_runners(self) -> None:
        schedule = flat(SCHEDULE)
        for name in (sr.GIT_TOKEN_ENV, sr.AGENT_GH_ENV, sr.KEEP_ENV, schedules.AGENT_GH_SECRET):
            with self.subTest(name=name):
                self.assertIn(f"`{name}`", schedule)
        for name in (sr.GIT_TOKEN_ENV, sr.AGENT_GH_ENV, schedules.AGENT_GH_SECRET):
            self.assertRegex(flat(HOSTS), f"`{name}[`:]")
        self.assertIn(f"`{sr.AGENT_GH_ENV}`", flat(UNATTENDED))
        self.assertIn(f"`{schedules.AGENT_GH_SECRET}`", flat(TRIAGE))
        for dropped in ("GH_TOKEN", "GITHUB_TOKEN", "SSH_AUTH_SOCK", "GIT_ASKPASS"):
            self.assertIn(dropped, sr.AGENT_DROP)

    def test_the_render_is_what_the_docs_describe(self) -> None:
        template = schedules.expand(json.loads(schedules.TEMPLATE.read_text(encoding="utf-8")))
        job = next(job for job in template["jobs"] if job["id"] == "nightly-triage")
        text = schedules.render(job, "github-actions", Path(tempfile.gettempdir()),
                                now=datetime(2026, 12, 10, 3, 0, tzinfo=timezone.utc))
        for line in ("persist-credentials: false", "LOOP_RUN_GIT_TOKEN: ${{ github.token }}",
                     "LOOP_AUTOMATION: ${{ vars.LOOP_AUTOMATION }}", "actions/cache",
                     f"{sr.AGENT_GH_ENV}: ${{{{ secrets.{schedules.AGENT_GH_SECRET} }}}}", schedules.AGENT_GH_COMMENT):
            self.assertIn(line, text)
        for rel in (SCHEDULE, HOSTS):
            with self.subTest(doc=rel):
                doc = flat(rel)
                for phrase in ("`persist-credentials: false`", "`actions/cache`", "`LOOP_AUTOMATION`",
                               "fine-grained, read-only", "issues and pull requests read"):
                    self.assertIn(phrase, doc)

    def test_stop_rollback_says_what_still_holds(self) -> None:
        doc = flat(STOP_ROLLBACK)
        self.assertNotIn("a run gets no push or deploy credentials", doc)
        self.assertIn("branch protection on every branch a run could reach", doc)
        self.assertIn("`python -c`", doc)
        not_covered = doc[doc.index("**Not covered:**"):]
        for writer in ("`cp`", "`mv`", "`rm`"):  # the guard keeps these inside the worktree now
            self.assertNotIn(writer, not_covered.split(".")[0])
        for rel in (UNATTENDED, STOP_ROLLBACK):
            with self.subTest(doc=rel):
                text = flat(rel)
                for phrase in ("`git config`", "`xargs`", "`worktree add`", "`sed -i`"):
                    self.assertIn(phrase, text)
        self.assertIn("`pip install`", flat(UNATTENDED))
        self.assertIn("another coding agent", flat(UNATTENDED))


class CommitAndDeploy(unittest.TestCase):
    def test_the_commit_skill_names_each_pathspec_refusal(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            ws = Path(tmp)
            subprocess.run(["git", "init", "-q", str(ws)], check=True, capture_output=True)
            for path in (":/", "src/*.py", "a?.txt", "[ab].txt", "."):
                with self.subTest(path=path):
                    self.assertTrue(dev.pathspec_problem(path, ws))
            self.assertEqual(dev.pathspec_problem("src/app.py", ws), "")
        doc = flat("skills/commit/SKILL.md")
        for phrase in ("starts with `:`", "(`*`, `?` or `[`)", "the repository's top folder", "before staging anything"):
            self.assertIn(phrase, doc)

    def test_an_unattended_deploy_leaves_a_note_that_approves_nothing(self) -> None:
        code = inspect.getsource(chain_router._refuse_unattended)  # noqa: SLF001
        self.assertIn('action="other"', code)
        self.assertIn("this note approves nothing", code)
        for rel in (UNATTENDED, CHAIN, SCHEDULE, DEPLOY_APPROVAL):
            with self.subTest(doc=rel):
                text = flat(rel)
                self.assertIn("approves nothing", text)
                self.assertIn("`other`", text)
                self.assertIn("`loop verify stage deploy --env <env>`", text)
                self.assertNotIn("parks a deploy action, nothing runs", text)
                self.assertNotIn("verifying deploy parks the step for a person", text)


class Routing(unittest.TestCase):
    def test_schedule_phrases_route_as_the_readme_says(self) -> None:
        readme = flat("README.md")
        self.assertEqual(chain_router.route("every night run the tests")["label"], "automation")
        self.assertEqual(chain_router.route("every night")["kind"], "menu")
        self.assertIn('a bare "every night" gets the menu', readme)
        named = chain_router.route("every morning /blast-radius the main branch")
        self.assertEqual((named["kind"], named["ambiguous_with"]), ("named", "automation"))
        self.assertIn("`also matched: automation`", readme)
        until = chain_router.route("don't stop until the tests pass")
        self.assertEqual((until["label"], until["modifiers"]["until"]), ("fix-bug", "the tests pass"))
        self.assertIn('"don\'t stop until the tests pass" runs fix-bug until they pass', readme)
        self.assertIn("(`automation`, beside a named skill", flat(CHAIN))

    def test_triage_never_deploys_and_says_so(self) -> None:
        routed = chain_router.route("triage this bug report and ship it to prod")
        self.assertNotIn("deploy", routed["stages"])
        # FIX3 Y2: the note stays in modifiers.ignored; the manifest prints it once, on the Request line.
        self.assertTrue(any("run /deploy after" in note for note in routed["modifiers"]["ignored"]))
        # FIX3 Y3: so the docs name the Request line, not `- Ignored:`, for the ship words.
        for rel in (TRIAGE, CHAIN):
            with self.subTest(doc=rel):
                self.assertIn("`- Request:`", flat(rel))
                self.assertIn("`/deploy`", flat(rel))
        self.assertNotIn("`- Ignored:`", flat(TRIAGE))
        row = next(line for line in read("README.md").splitlines() if line.startswith("| [`issue-triage`]"))
        self.assertIn("`- Request:`", row)
        self.assertNotIn("`- Ignored:`", row)


class NoApprovalGate(unittest.TestCase):
    """B-DOC-03: a mined eval case and a constraint check are added and reported, never held for approval."""

    def test_case_mining_adds_and_reports_each_case(self) -> None:
        step = section("skills/eval-harness/case-mining.md", "## 3. Add it and report it; never add it silently")
        for phrase in ("Add each de-identified case to the suite", "its source window",
                       "Mining never edits a SKILL.md, a prompt or a threshold."):
            self.assertIn(phrase, step)
        whole = flat("skills/eval-harness/case-mining.md")
        for gate in ("pending-approval", "approves", "approval", "proposed.md", "before staging"):
            self.assertNotIn(gate, whole)
        self.assertNotIn("staged hard-fail", flat("skills/eval-harness/SKILL.md"))

    def test_a_constraint_comment_is_encoded_and_reported(self) -> None:
        protocol = flat("skills/code-simplifier/refactor-protocol.md")
        self.assertIn("A constraint comment is encoded as its cheapest check - a type, an assertion, a test or a "
                      "lint - and the check is reported.", protocol)
        self.assertNotIn("only after approval", protocol)
        # The test rule beside it stays: a test is never deleted to reach green.
        self.assertIn("is deleted only when the task's `files:` names it, and never to reach green", protocol)
        analyzer = flat("skills/comment-analyzer/SKILL.md")
        self.assertNotIn("for the maintainer to approve", analyzer)
        self.assertIn("for `code-simplifier` to encode and report", analyzer)


class NamesExist(unittest.TestCase):
    def test_every_loop_env_name_the_run_docs_use_is_read_by_a_script(self) -> None:
        source = " ".join(path.read_text(encoding="utf-8", errors="replace") for path in SCRIPTS.glob("*.py")
                          if not path.name.startswith("test_"))
        for rel in RUN_DOCS:
            for name in sorted(set(re.findall(r"\bLOOP_[A-Z][A-Z0-9_]*\b", read(rel)))):
                with self.subTest(doc=rel, name=name):
                    self.assertIn(name, source)

    def test_every_loop_command_the_run_docs_name_exists(self) -> None:
        for rel in RUN_DOCS:
            for command in sorted(set(re.findall(r"`(loop [a-z][^`]*)`", read(rel)))):
                text = re.sub(r"\[[^\]]*\]", "", re.sub(r"<[^>]*>", "x", command.replace("\\", " "))).replace("...", "")
                try:
                    argv = shlex.split(text)[1:]
                except ValueError:
                    continue
                err = io.StringIO()
                try:
                    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
                        loop_cli.build_parser().parse_args(argv)
                    continue
                except SystemExit as exc:
                    if exc.code == 0:
                        continue
                message = err.getvalue().strip().splitlines()[-1]
                with self.subTest(doc=rel, command=command):
                    # A command named without its arguments is fine; a name the CLI lacks is not.
                    self.assertNotIn("unrecognized arguments", message)
                    if "invalid choice" in message:
                        self.assertIn("invalid choice: 'x'", message)


if __name__ == "__main__":
    unittest.main()
