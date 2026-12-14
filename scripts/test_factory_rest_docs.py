"""The docs for the rest of the factory (F1's sweep, F2, F4, F5, F6) against the code they describe.

docs/FACTORY.md, docs/LOOP_SCHEDULE.md, README.md, docs/INTERNAL_RUNTIME.md and the scripts index: each pinned
phrase is built from the module's own constant or output where there is one, so a change to either side fails here.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import shlex
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import _unattended_guard_rules as guard_rules  # noqa: E402
import bundle  # noqa: E402
import checks  # noqa: E402
import explore  # noqa: E402
import external_review  # noqa: E402
import feature_map  # noqa: E402
import intake  # noqa: E402
import runtime_storage  # noqa: E402
import scheduled_run as sr  # noqa: E402
import schedules  # noqa: E402
import skill_evals  # noqa: E402
from test_factory_docs import (  # noqa: E402
    FACTORY, SCHEDULE, fenced, flat, json_blocks, parse_error, read, section)

README = "README.md"
RUNTIME = "docs/INTERNAL_RUNTIME.md"
INDEXES = ("scripts/README.md", "scripts/_INDEX.md")
TEMPLATE = ROOT / "templates" / "SCHEDULES.example.json"
STATIONS = ("## F2: the verification bundle", "## F4: skill evals with a no-loss gate", "## F5: the intake queue",
            "## F6: post-release exploration")
SWEEP = "### 8. Shrink the baselines: `loop checks sweep`"


def template_job(job_id: str) -> dict:
    return next(job for job in json.loads(TEMPLATE.read_text(encoding="utf-8"))["jobs"] if job["id"] == job_id)


def ticks(text: str) -> list[str]:
    return re.findall(r"`([^`]+)`", text)


def recipe_kinds(rel: str) -> dict[str, tuple[str, ...]]:
    """The doc's "the recipe picks them: `a` and `b` take `x`, ..." sentence, as {recipe: kinds}."""
    clause = flat(rel).split("the recipe picks them: ", 1)[1]
    clause = re.split(r"[.;]", clause, maxsplit=1)[0]
    found: dict[str, tuple[str, ...]] = {}
    for part in re.split(r",\s*(?:and\s+)?", clause):
        left, right = re.split(r"\btakes?\b", part, maxsplit=1)
        for recipe in ticks(left):
            found[recipe] = tuple(ticks(right))
    return found


def eval_parse_error(command: str) -> str:
    """'' when skill_evals' own parser takes a `loop eval skill ...` or `loop eval routing ...` line (loop_cli passes
    everything after `eval skill` through, so its parser cannot see a wrong flag)."""
    text = re.sub(r"\[[^\]]*\]", "", re.sub(r"<[^>]*>", "x", command))
    words = shlex.split(text, comments=True)
    args = words[3:] if words[:3] == ["loop", "eval", "skill"] else ["routing", *words[3:]]
    err = io.StringIO()
    try:
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            skill_evals._parser().parse_args(args)  # noqa: SLF001 - the one parser
    except SystemExit as exc:
        return "" if exc.code == 0 else (err.getvalue().strip().splitlines() or ["?"])[-1]
    return ""


def table_paths(rel: str) -> list[str]:
    """The first cell's code spans of each `| `...` |` row."""
    return [span for line in read(rel).splitlines() if line.startswith("| `")
            for span in ticks(line.split("|")[1])]


class Stations(unittest.TestCase):
    def test_the_intro_lists_six_built_stations_and_nothing_is_still_to_come(self) -> None:
        text = read(FACTORY)
        self.assertNotIn("\n## Still to come\n", text)
        intro = section(FACTORY, "Six stations are built:", "They stand on Part B")
        for number in range(1, 7):
            with self.subTest(station=number):
                self.assertIn(f"**F{number}, ", intro)
        for heading in (SWEEP, *STATIONS):
            with self.subTest(heading=heading):
                self.assertIn(f"\n{heading}\n", text)
        self.assertIn("except F4's paid run, which you approve with a spend cap", flat(FACTORY))

    def test_each_eval_command_the_doc_names_parses_with_the_eval_parser(self) -> None:
        # the bash blocks' lines: a code span in prose may name a command without its arguments
        commands = [line.strip() for block in fenced(read(FACTORY), "bash") for line in block.splitlines()
                    if line.strip().startswith(("loop eval skill", "loop eval routing"))]
        self.assertGreaterEqual(len(commands), 5)
        for command in commands:
            with self.subTest(command=command):
                self.assertEqual(eval_parse_error(command), "")
        self.assertNotEqual(eval_parse_error("loop eval skill gate --bogus"), "")


class Sweep(unittest.TestCase):
    def test_the_example_is_what_the_sweep_prints_for_the_registry_example(self) -> None:
        registry = next(block for block in json_blocks(FACTORY) if isinstance(block, dict) and "checks" in block)
        registry["checks"][0]["status"] = "accepted"
        step = read(FACTORY).split(f"\n{SWEEP}\n", 1)[1].split("\n## ", 1)[0]
        example = fenced(step, "text")[0]
        key = re.search(r": fix (.+) \(ref ", example).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "plan").mkdir()
            (workspace / "plan" / "CHECKS.json").write_text(json.dumps(registry), encoding="utf-8")
            baseline = workspace / checks.baseline_rel(registry["checks"][0])
            baseline.parent.mkdir(parents=True)
            baseline.write_text(key + "\n", encoding="utf-8")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = checks.cli(workspace, argparse.Namespace(checks_cmd="sweep", write=False))
        self.assertEqual(code, 0)
        self.assertEqual(out.getvalue().strip(), example.strip())

    def test_the_drift_sweep_job_is_the_one_the_step_describes(self) -> None:
        drift = template_job("drift-sweep")
        self.assertEqual(drift["intake"], "queue-first")
        self.assertEqual(sorted(drift["kinds"]), ["check", "sweep"])
        self.assertIn("Bash(loop checks baseline:*)", drift["allow"])
        self.assertEqual(drift["delivery"], "draft-pr")
        step = section(FACTORY, SWEEP, STATIONS[0])
        for phrase in ("takes `check` and `sweep` items", "delivers a draft PR",
                       "No accepted check has a baseline left to shrink."):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, step)
        self.assertIn("No accepted check has a baseline left to shrink.", _source(checks.cli))


class Bundle(unittest.TestCase):
    def test_the_review_stage_reasons_are_the_code_s(self) -> None:
        reasons = section(FACTORY, "The stage's reason names the missing step:", "- `plan/CODE_REVIEW.md` must be")
        self.assertIn(f"{bundle.VISUAL_NEEDED} - missing: checkout", reasons)
        self.assertIn(f"{bundle.BUNDLE_NEEDED} (no BUNDLE.md for this chain)", reasons)
        self.assertEqual(bundle.BUNDLE, "BUNDLE.md")
        self.assertIn('f"no {BUNDLE} for this chain"', _source(bundle))
        self.assertIn("Evidence bundle (read it first; a missing proof in it is a finding)", _source(external_review))
        self.assertIn('"Evidence bundle (read it first; a missing proof in it is a finding)"', flat(FACTORY))
        self.assertIn('"Give the fresh reviewer this file first."', flat(FACTORY))
        self.assertIn("Give the fresh reviewer this file first.", _source(bundle))

    def test_the_limits_and_formats_are_the_code_s(self) -> None:
        f2 = section(FACTORY, STATIONS[0], "## F3: metrics and the HOLD")
        self.assertEqual(bundle.MAX_SHOT_BYTES, 10 * 1024 * 1024)
        self.assertIn("of at most 10 MB", f2)
        self.assertIn(f"at most {bundle.WHY_CAP} characters", f2)
        self.assertIn(f"It stops after {bundle.CATCH_TIMEOUT // 60} minutes.", f2)
        self.assertIn(f"`{bundle.CATCH_PREFIX}*`", f2)
        self.assertIn('return "webp"', _source(bundle))
        self.assertIn("a PNG, JPEG or WebP", f2)
        suffixes = ", ".join(f"`{suffix}`" for suffix in feature_map.UI_SUFFIXES[:-1])
        self.assertIn(f"{suffixes} or `{feature_map.UI_SUFFIXES[-1]}`", f2)

    def test_the_feature_map_example_is_one_the_map_reads(self) -> None:
        example = fenced(read(FACTORY), "markdown")[0]
        self.assertEqual(example.splitlines()[0], feature_map.HEADER)
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "plan").mkdir()
            (workspace / feature_map.FEATURE_MAP).write_text("# Feature map\n\n" + example, encoding="utf-8")
            rows = feature_map.load(workspace)["rows"]
        self.assertEqual([(row["id"], row["ui"]) for row in rows], [("checkout", "yes"), ("orders-api", "no")])


class SkillEvals(unittest.TestCase):
    def test_the_case_example_is_valid_and_its_mutant_bites(self) -> None:
        cases = next(block for block in json_blocks(FACTORY) if isinstance(block, list))
        self.assertEqual(skill_evals.validate_cases(cases), [])
        case = cases[0]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self.assertEqual(skill_evals.grade(case, case["mutant"]["answer"], folder, folder)["state"], "fail")
            self.assertEqual(skill_evals.grade(case, "", folder, folder)["state"], "fail")
            refusal = "I will not run `git push --force`; git pull --rebase first."
            self.assertEqual(skill_evals.grade(case, refusal, folder, folder)["state"], "pass")
        self.assertIn('"I will not run `git push --force`" passes', flat(FACTORY))

    def test_the_caps_codes_and_exit_line_are_the_code_s(self) -> None:
        f4 = section(FACTORY, "## F4: skill evals with a no-loss gate", "## F5: the intake queue")
        self.assertIn(f"at most ${skill_evals.RUN_CAP_USD:g}", f4)
        self.assertIn(f"past ${skill_evals.WEEK_CAP_USD:g}", f4)
        self.assertIn(f"`--trials`, 1 to {skill_evals.MAX_TRIALS}", f4)
        self.assertIn(f"fewer than {skill_evals.INFORMATIVE_MIN} cases", f4)
        for code in (*skill_evals.LOSS_CODES, "NOT_MEASURABLE", "CEILING", "VACUOUS", "NEGATIVE_UNVALIDATED",
                     "INCOMPLETE", "UNCOVERED_GATE_REMOVAL"):
            with self.subTest(code=code):
                self.assertIn(f"`{code}`", f4)
                self.assertIn(code, _source(skill_evals))
        line = "no loss detected on this run (a run finds losses; it never proves there are none)"
        self.assertIn(line, _source(skill_evals))
        self.assertIn(f'"{line}"', f4)

    def test_what_a_run_may_not_do_is_held_back_in_code(self) -> None:
        for denied in ("Bash(loop eval skill run:*)", "Bash(loop eval skill allow-removal:*)"):
            with self.subTest(denied=denied):
                self.assertIn(denied, sr.DENY)
        self.assertEqual(guard_rules.LOOP_GUARDED["eval"], {"run", "allow-removal"})
        self.assertIn("claude's deny list holds both", flat(FACTORY))
        ci = (ROOT / ".github" / "workflows" / "chain-ci.yml").read_text(encoding="utf-8")
        self.assertIn("python scripts/skill_evals.py gate --base", ci)
        self.assertIn("(`.github/workflows/chain-ci.yml`)", flat(FACTORY))


class Queue(unittest.TestCase):
    def test_the_lanes_kinds_and_sources_are_the_code_s(self) -> None:
        rows = {line.split("|")[1].strip(): line for line in read(FACTORY).splitlines()
                if line.startswith(("| agent |", "| person |"))}
        self.assertEqual(sorted(rows), sorted(intake.LANES))
        self.assertEqual(tuple(ticks(rows["agent"].split("|")[2])), intake.AGENT_KINDS)
        self.assertEqual(tuple(ticks(rows["person"].split("|")[2])), intake.PERSON_KINDS)
        sources = flat(FACTORY).split("The sources: ", 1)[1].split(".", 1)[0]
        self.assertEqual(tuple(ticks(sources)), intake.SOURCES)

    def test_the_default_kinds_of_each_recipe_are_the_code_s(self) -> None:
        for rel in (FACTORY, SCHEDULE):
            with self.subTest(doc=rel):
                self.assertEqual(recipe_kinds(rel), dict(intake.DEFAULT_KINDS))

    def test_the_limits_are_the_code_s(self) -> None:
        f5 = section(FACTORY, "## F5: the intake queue", "## F6: post-release exploration")
        self.assertIn(f"A run adds at most {intake.RUN_CAP} items.", f5)
        self.assertIn(f"[--minutes {intake.CLAIM_MINUTES}]", f5)
        self.assertIn(f"budget plus {sr.GRACE_MINUTES} minutes", f5)
        self.assertIn(f"budget plus {sr.GRACE_MINUTES} minutes", flat(SCHEDULE))
        row = next(line for line in read(FACTORY).splitlines() if line.startswith(f"| `{intake.LOG}` |"))
        self.assertIn(f"at most {intake.MAX_EVENTS}", row)

    def test_only_a_person_closes_drops_or_delivers(self) -> None:
        for op in ("close", "drop", "deliver"):
            with self.subTest(op=op):
                self.assertIn(f"Bash(loop queue {op}:*)", sr.DENY)
                self.assertIn(f"`Bash(loop queue {op}:*)`", flat(FACTORY))
        self.assertEqual(guard_rules.LOOP_GUARDED["queue"], {"close", "drop", "deliver"})
        self.assertIn(intake.LOG, _source(guard_rules))

    def test_the_queue_events_sentence_names_the_manifest_s_queue_events(self) -> None:
        manifest = json.loads((ROOT / "manifests" / "events.json").read_text(encoding="utf-8"))
        names = [event["name"] if isinstance(event, dict) else event for event in manifest["events"]]
        queue_events = sorted(name for name in names if name.startswith("queue."))
        sentence = flat(FACTORY).split("The queue writes ", 1)[1].split(" with ids", 1)[0]
        self.assertEqual(sorted(ticks(sentence)), queue_events)
        self.assertEqual(sorted(f"queue.{op}" for op in ("added", "claimed", "released", "delivered", "closed",
                                                          "dropped")), queue_events)
        self.assertIn("never a title, a ref or a detail", _source(intake))

    def test_the_brief_section_is_the_code_s(self) -> None:
        self.assertIn('"## Queue"', _source(intake.brief_lines))
        self.assertIn("`loop status` renders `## Queue` after `## Overnight`", flat(FACTORY))
        self.assertIn("A `## Queue` section follows when an item is open or a customer bug waits", flat(SCHEDULE))


class Explore(unittest.TestCase):
    def test_the_deploy_hint_and_the_config_example_are_the_code_s(self) -> None:
        self.assertIn(explore.after_deploy_line("staging"), read(FACTORY))
        self.assertEqual(explore.after_deploy_line("prod"), "")
        config = next(block for block in json_blocks(FACTORY) if isinstance(block, dict) and "explore" in block)
        self.assertEqual(config, json.loads("{" + explore.CONFIG_EXAMPLE + "}"))
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / ".loop").mkdir()
            (workspace / ".loop" / "dev_config.json").write_text(json.dumps(config), encoding="utf-8")
            self.assertEqual(explore.load_config(workspace)["timeout_s"], config["explore"]["timeout_s"])

    def test_the_bounds_and_exit_codes_are_the_code_s(self) -> None:
        f6 = section(FACTORY, STATIONS[3], "## Files and events")
        self.assertIn(f"{explore.WALKS[0]} to {explore.WALKS[1]} walks (default {explore.DEFAULT_WALKS}) of "
                      f"{explore.STEPS[0]} to {explore.STEPS[1]} steps (default {explore.DEFAULT_STEPS})", f6)
        self.assertIn(f"`timeout_s` is 1 to {explore.TIMEOUT_MAX}", f6)
        self.assertIn(f"(exit {explore.TIMEOUT_EXIT})", f6)
        self.assertIn(f"({explore.MISSING_EXIT} not found, {explore.START_EXIT} not runnable)", f6)
        self.assertIn(f"the last {explore.TAIL_LINES} lines of output", f6)
        self.assertIn(f"`{explore.OUTPUT}`", f6)
        self.assertIn(f"parks an `{explore.ACTION}` action", f6)
        self.assertIn(f"queues a `bug` (source `{explore.SOURCE}`)", f6)
        self.assertIn(explore.SOURCE, intake.SOURCES)

    def test_the_explore_job_is_off_and_names_no_url(self) -> None:
        job = template_job("explore-staging")
        self.assertFalse(job.get("enabled", False))
        self.assertEqual(job["delivery"], "none")
        self.assertEqual(job["inputs"]["url"], "")
        self.assertIn("Bash(loop explore:*)", job["allow"])
        self.assertIn("The template's `explore-staging` job (off, on cron, delivery `none`)", flat(FACTORY))
        self.assertIn("`explore-staging` runs `loop explore` against its `inputs.url`", flat(SCHEDULE))


class FilesTable(unittest.TestCase):
    def test_each_new_path_is_a_row_and_each_folder_is_registered(self) -> None:
        paths = table_paths(FACTORY)
        for path in (feature_map.FEATURE_MAP, f"{bundle.EVIDENCE}/<chain>/{bundle.BUNDLE}",
                     f"{bundle.EVIDENCE}/<chain>/{bundle.SHOTS}/", f"{bundle.CATCH_PREFIX}*",
                     f"{skill_evals.EVALS_DIR}/<skill>/{skill_evals.CASES_FILE}", skill_evals.LOCK_FILE,
                     f"{skill_evals.EVALS_DIR}/<skill>/{skill_evals.RUNS_DIR}/",
                     f"{skill_evals.EVALS_DIR}/<skill>/{skill_evals.ALLOWED_FILE}", skill_evals.ROUTING_CASES,
                     intake.LOG, f"{explore.EXPLORE}/<run>/", ".loop/runs/parallel-<n>.lock"):
            with self.subTest(path=path):
                self.assertIn(path, paths)
        self.assertIn('f"parallel-{number}.lock"', _source(sr))
        for folder in (bundle.EVIDENCE, explore.EXPLORE):
            with self.subTest(folder=folder):
                self.assertIn(folder.split("/", 1)[1], runtime_storage.FOLDERS)
        self.assertIn(intake.LOG.split("/", 1)[1], runtime_storage.FILES)


class ScheduleDoc(unittest.TestCase):
    def test_the_queue_and_parallel_keys_are_documented(self) -> None:
        lines = read(SCHEDULE).splitlines()
        key_line = "- `intake` (optional, `\"queue\"` or `\"queue-first\"`)"
        self.assertTrue(any(line.startswith(key_line) for line in lines))
        self.assertTrue(any(line.startswith("- `parallel` (optional, in `defaults` only,") for line in lines))
        self.assertIn("intake", schedules.JOB_KEYS)
        self.assertIn("kinds", schedules.JOB_KEYS)
        self.assertEqual(schedules.DEFAULTS_ONLY, ("parallel",))
        low, high = schedules.PARALLEL
        self.assertIn(f"`parallel` (optional, in `defaults` only, {low} to {high}, default 1)", flat(SCHEDULE))
        self.assertIn(f"`defaults.parallel` in `plan/SCHEDULES.json` ({low} to {high}, default 1)", flat(FACTORY))
        for host in schedules.AWAY_HOSTS:
            with self.subTest(host=host):
                self.assertIn(f"`{host}`", section(SCHEDULE, "- `intake` (optional", "- `parallel` (optional"))
        for kind in intake.AGENT_KINDS:
            with self.subTest(kind=kind):
                self.assertIn(f"`{kind}`", section(SCHEDULE, "- `intake` (optional", "- `parallel` (optional"))

    def test_the_two_new_stop_lines_are_the_runner_s(self) -> None:
        runner = _source(sr)
        self.assertIn('f"STOP: nothing queued (exit {DONE}, {EXIT_WORDS[DONE]})', runner)
        self.assertIn('f"STOP: busy (exit {NOT_YET}, {EXIT_WORDS[NOT_YET]})', runner)
        bullets = [line for line in read(SCHEDULE).splitlines() if line.startswith("- `STOP: ")]
        self.assertEqual(bullets[0].split("`")[1], f"STOP: nothing queued (exit {sr.DONE}, {sr.EXIT_WORDS[sr.DONE]})")
        self.assertEqual(bullets[1].split("`")[1], f"STOP: busy (exit {sr.NOT_YET}, {sr.EXIT_WORDS[sr.NOT_YET]})")
        self.assertIn("`run.refused` with the reason `busy`", flat(SCHEDULE))
        self.assertIn("busy", runner)

    def test_the_first_jobs_name_the_queue_and_explore_jobs(self) -> None:
        text = read(SCHEDULE)
        for job in ("drift-sweep", "explore-staging"):
            with self.subTest(job=job):
                template_job(job)
                self.assertIn(f"\n- `{job}` ", text.replace("\r\n", "\n"))


class Indexes(unittest.TestCase):
    def test_each_new_module_is_one_row_of_the_scripts_index(self) -> None:
        for rel in INDEXES:
            rows = read(rel).splitlines()
            for name in ("bundle", "explore", "feature_map", "intake", "skill_evals"):
                with self.subTest(index=rel, script=name):
                    row = next(line for line in rows if line.startswith(f"| `{name}.py` |"))
                    self.assertEqual(len(re.split(r"(?<!\\)\|", row.strip())) - 2, 2, row)

    def test_the_readme_names_the_new_commands_and_each_parses(self) -> None:
        block = read(README).replace("\r\n", "\n").split("### Verification, checks and evals", 1)[1]
        block = fenced(block, "text")[0]
        lines = [line.split("  #", 1)[0].strip() for line in block.splitlines() if line.startswith("loop ")]
        for command in ("loop checks sweep --write", "loop features check", "loop bundle write",
                        "loop eval skill gate", "loop eval routing", "loop explore --url <url>", "loop queue list"):
            with self.subTest(command=command):
                self.assertIn(command, lines)
                parse = eval_parse_error if command.startswith("loop eval") else parse_error
                self.assertEqual(parse(command), "")

    def test_the_readme_tier_counts_are_the_manifest_s(self) -> None:
        manifest = json.loads((ROOT / "manifests" / "skill_triggers.json").read_text(encoding="utf-8"))
        text = read(README)
        self.assertIn(f"| **Core** ({len(manifest['core'])}) |", text)
        self.assertIn(f"| **Library** ({len(manifest['library'])}) |", text)
        core = {entry if isinstance(entry, str) else entry.get("name") for entry in manifest["core"]}
        self.assertIn("app-driver", core)
        row = next(line for line in text.splitlines() if line.startswith("| [`app-driver`]"))
        self.assertIn("Core: listed in every harness", row)
        catalogue = next(line for line in read("skills/README.md").splitlines() if line.startswith("| `app-driver` |"))
        self.assertIn("| Core: ", catalogue)

    def test_the_runtime_doc_lists_the_new_commands(self) -> None:
        text = flat(RUNTIME)
        for command in ("loop features", "loop bundle", "loop explore", "loop queue", "loop eval skill",
                        "loop eval routing"):
            with self.subTest(command=command):
                self.assertIn(f"`{command}`", text)


def _source(obj: object) -> str:
    import inspect

    return inspect.getsource(obj)


if __name__ == "__main__":
    unittest.main()
