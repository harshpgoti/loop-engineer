"""How a hidden (library) skill gets into a chain stage when its description is not in front of the model.

Three layers, each tested here on temp folders and synthetic requests:

1. signals - `skill_triggers.signal_hits`: plain wording, word pairs in one sentence, alternatives,
   plural and prefix forms, and `unless` phrases for a word used in another sense;
2. the chain block's `- Library` line - each open stage's specialists that no word brought in, with what
   each is for, so the orchestrator (which has the request) can judge;
3. the menu - it still asks first; a recipe named in front of the words (`fix-bug: ...`) keeps the words
   for the stages; and only while a person is watching may the orchestrator choose the recipe itself, when
   the words plainly say which (never a deploy or a schedule).

`evals/routing/library_cases.json` are requests written beside the signals. `library_holdout.json` was
written blind (by an agent that never saw a signal) and is only held to a floor, never to 100%.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import chain_router as cr  # noqa: E402
import skill_triggers as st  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = st.load()["library"]
CASES = json.loads((ROOT / "evals" / "routing" / "library_cases.json").read_text(encoding="utf-8"))
HOLDOUT = json.loads((ROOT / "evals" / "routing" / "library_holdout.json").read_text(encoding="utf-8"))
# The blind set's floor and ceiling, as measured when the signals were widened (2026-12-18): 96 of 279
# requests matched their skill, 6 of 60 unrelated requests matched something. They may only improve.
HOLDOUT_MATCHED_FLOOR = 92
HOLDOUT_NOISE_CEILING = 8


def matched(text: str) -> set[str]:
    return {name for name, entry in LIBRARY.items() if st.entry_hits(entry, text)}


class SignalHits(unittest.TestCase):
    def test_a_plain_term_matches_as_a_word_plural_or_not(self) -> None:
        self.assertEqual(["endpoint"], st.signal_hits(["endpoint"], "add an endpoint"))
        self.assertEqual(["endpoints"], st.signal_hits(["endpoint"], "two endpoints, please"))
        self.assertEqual([], st.signal_hits(["rest"], "the restaurant page"))
        self.assertEqual([], st.signal_hits(["api"], "a non-api-thing"))  # a hyphen is part of the word

    def test_a_pair_needs_both_terms_in_one_sentence_in_any_order(self) -> None:
        signal = ["slow|sluggish + page|screen"]
        self.assertEqual(["sluggish + screen"], st.signal_hits(signal, "The patients screen is sluggish."))
        self.assertEqual(["slow + page"], st.signal_hits(signal, "the page got slow"))
        self.assertEqual([], st.signal_hits(signal, "It is slow. The page is blue."))
        self.assertEqual([], st.signal_hits(signal, "it is slow\nthe page is blue"))

    def test_a_prefix_term_matches_the_whole_word(self) -> None:
        self.assertEqual(["optimizing"], st.signal_hits(["optimi*"], "we are optimizing it"))
        self.assertEqual([], st.signal_hits(["optimi*"], "the optimum value"))
        self.assertEqual([], st.signal_hits(["optimi*"], "a preoptimised build"))  # a prefix starts a word

    def test_a_plus_without_spaces_is_plain_text(self) -> None:
        self.assertEqual(["n+1"], st.signal_hits(["n+1"], "fix the n+1 queries"))
        self.assertEqual([], st.signal_hits(["n+1"], "n items and 1 page"))

    def test_unless_blanks_the_word_in_another_sense(self) -> None:
        self.assertEqual(["rest"], st.signal_hits(["rest"], "a rest api"))
        self.assertEqual([], st.signal_hits(["rest"], "fix the rest of the page", ["rest of"]))
        self.assertEqual(["slow"], st.signal_hits(["slow"], "a slow day, and a slow query", ["slow day"]))

    def test_punctuation_inside_a_term_survives(self) -> None:
        self.assertEqual(["three.js"], st.signal_hits(["three.js"], "use three.js here. ok"))
        self.assertEqual(["ci/cd"], st.signal_hits(["ci/cd"], "our ci/cd is broken"))

    def test_an_empty_or_capitalised_signal_is_a_problem(self) -> None:
        self.assertEqual([], st.signal_problems({"x": {"signals": ["slow + page|screen", "n+1"], "unless": ["rest of"]}}))
        self.assertEqual(1, len(st.signal_problems({"x": {"signals": ["slow + "]}})))
        self.assertEqual(1, len(st.signal_problems({"x": {"signals": ["Slow"]}})))
        self.assertEqual(1, len(st.signal_problems({"x": {"signals": ["a||b"]}})))


class RealSignals(unittest.TestCase):
    def test_the_index_has_no_problems(self) -> None:
        self.assertEqual([], st.signal_problems(LIBRARY))
        self.assertEqual([], st.hint_problems(LIBRARY))

    def test_every_written_request_matches_its_skill(self) -> None:
        for case in CASES["match"]:
            with self.subTest(phrase=case["phrase"]):
                self.assertIn(case["skill"], matched(case["phrase"]))

    def test_a_word_in_another_sense_stays_quiet(self) -> None:
        for case in CASES["quiet"]:
            with self.subTest(phrase=case["phrase"]):
                got = matched(case["phrase"])
                self.assertEqual(set(), got & set(case["not"]) if case["not"] else got)

    def test_the_cases_name_real_library_skills(self) -> None:
        named = {c["skill"] for c in CASES["match"]} | {n for c in CASES["quiet"] for n in c["not"]}
        named |= {c["skill"] for c in HOLDOUT["positive"]} | {n for c in HOLDOUT["positive"] for n in c.get("also_ok", [])}
        self.assertEqual(set(), named - set(LIBRARY))

    def test_the_blind_set_does_not_get_worse(self) -> None:
        hits = sum(1 for c in HOLDOUT["positive"] if {c["skill"], *c.get("also_ok", [])} & matched(c["phrase"]))
        noise = sum(1 for c in HOLDOUT["negative"] if matched(c["phrase"]))
        self.assertGreaterEqual(hits, HOLDOUT_MATCHED_FLOOR, "fewer blind requests match their skill than before")
        self.assertLessEqual(noise, HOLDOUT_NOISE_CEILING, "more unrelated requests match a library skill than before")


class _Chain(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="library-line-")
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name)
        (self.ws / "src").mkdir()
        (self.ws / "src" / "app.py").write_text("def main() -> None:\n    pass\n", encoding="utf-8")
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for key in ("LOOP_WORKSPACE", "LOOP_RUN_ID", "LOOP_UNATTENDED", "LOOP_RUN_JOB", "LOOP_RUN_SLOT"):
            os.environ.pop(key, None)

    def block(self, text: str) -> list[str]:
        return cr.manifest_block(self.ws, cr.session_chain(self.ws, text=text, command="/loop-engine"))

    def library_line(self, text: str) -> str:
        return next((line for line in self.block(text) if line.startswith(cr.LIBRARY_LEAD)), "")

    def skills(self, text: str, stage: str) -> list[str]:
        for line in self.block(text):
            cells = [c.strip() for c in line.split("|")]
            if len(cells) > 5 and cells[2] == stage:
                return [s.strip() for s in cells[4].split(",")]
        return []


class LibraryLine(_Chain):
    def test_plain_words_load_the_skill_into_its_stage(self) -> None:
        self.assertIn("error-handling", self.skills("fix: the app crashes when the network drops, handle it properly", "diagnose"))

    def test_unmatched_specialists_are_listed_with_what_they_are_for(self) -> None:
        line = self.library_line("fix the login bug")
        self.assertIn("diagnose: ", line)
        self.assertIn("error-handling (failures and what users see)", line)
        self.assertIn("review: ", line)
        self.assertIn("blast-radius (what else a change could break)", line)

    def test_a_loaded_skill_is_not_listed_again(self) -> None:
        text = "fix: the app crashes when the network drops, handle it properly"
        self.assertNotIn("error-handling", self.library_line(text))

    def test_a_skill_is_listed_once_and_only_for_open_stages(self) -> None:
        line = self.library_line("fix the login bug")
        for name in ("pr-test-analyzer", "latency-critical-systems"):
            self.assertEqual(1, line.count(f"{name} ("), name)
        self.assertNotIn("deploy:", line)  # not offered: nobody asked to ship
        self.assertNotIn("deploy-prep:", line)

    def test_a_consent_skill_is_never_a_quiet_pick(self) -> None:
        line = self.library_line("review my changes")
        self.assertIn("review: ", line)
        for name in ("council-multi-model", "arena", "agent-payment-x402"):
            self.assertNotIn(name, line)

    def test_a_skill_outside_the_chains_stages_is_offered_as_other(self) -> None:
        # No stage of fix-bug lists data-engineering, and no signal of it is in these words.
        line = self.library_line("fix the bug where transformed analytical values are stored without tenant-safe access")
        self.assertIn("other: ", line)
        other = line.split("other: ")[1]
        self.assertIn("data-engineering (database, imports, exports, stored data)", other)
        self.assertLessEqual(other.count("("), cr.OTHER_LIBRARY_MAX)

    def test_other_leaves_out_what_a_signal_already_names(self) -> None:
        line = self.library_line("fix the bug: we have duplicate patients after the csv import")
        self.assertNotIn("data-engineering", line)  # a signal matched: the on-demand line names it

    def test_the_line_stays_small(self) -> None:
        for text in ("fix the login bug", "build the booking feature and ship it", "review my changes"):
            with self.subTest(text=text):
                self.assertLessEqual(len(self.library_line(text).split()), 300)

    def test_the_runner_says_what_to_do_with_it(self) -> None:
        runner = (ROOT / cr.RUNNER).read_text(encoding="utf-8")
        self.assertIn("`- Library` names", runner)
        self.assertIn("In doubt,\nadd none", runner.replace("\r\n", "\n"))


class RecipeInFront(_Chain):
    def test_a_recipe_named_in_front_keeps_the_words(self) -> None:
        text = "fix-bug: the app crashes when the network drops, handle it properly"
        routed = cr.route(text, self.ws)
        self.assertEqual(("recipe", "fix-bug"), (routed["kind"], routed["intent"]))
        self.assertIn("error-handling", self.skills(text, "diagnose"))

    def test_it_wins_over_a_word_that_scores_another_recipe(self) -> None:
        self.assertEqual("frontend", cr.route("the patients page takes 8 seconds to open", self.ws)["intent"])
        routed = cr.route("fix-bug: the patients page takes 8 seconds to open", self.ws)
        self.assertEqual("fix-bug", routed["intent"])
        self.assertFalse(routed.get("ambiguous_with"))

    def test_a_word_and_a_colon_is_not_a_recipe(self) -> None:
        self.assertIsNone(cr._picked_recipe("note: fix the header", cr.load()))
        self.assertIsNone(cr._picked_recipe("fix-bug in the header", cr.load()))  # no colon: ordinary words
        self.assertEqual(["fix"], cr.route("note: fix the header", self.ws)["matched"])

    def test_deploy_and_automation_are_never_picked_this_way(self) -> None:
        for name in cr.PICK_NEVER:
            with self.subTest(recipe=name):
                self.assertIsNone(cr._picked_recipe(f"{name}: do it now", cr.load()))

    def test_an_unattended_run_ignores_it(self) -> None:
        text = "fix-bug: we need appointment reminders by sms"
        self.assertEqual("fix-bug", cr.route(text, self.ws)["intent"])
        with mock.patch("unattended.is_unattended", return_value=True):
            self.assertNotEqual("fix-bug", cr.route(text, self.ws).get("intent"))


class Menu(_Chain):
    def test_the_menu_names_every_recipe_but_deploy_and_automation(self) -> None:
        block = self.block("we need appointment reminders by sms")
        self.assertIn(cr.MENU_REPLY, block)
        others = next(line for line in block if line.startswith("- Other recipes: "))
        listed = {name.strip() for name in others[len("- Other recipes: "):].split(",")}
        shown = {"build-feature", "fix-bug", "code-review"}
        self.assertEqual({r["intent"] for r in cr.load()["recipes"]} - shown - set(cr.PICK_NEVER), listed)
        self.assertTrue(block[-1].startswith("- Recommended: "))

    def test_the_menu_still_asks_first_and_says_how_to_carry_the_words(self) -> None:
        block = self.block("we need appointment reminders by sms")
        self.assertEqual("- No recipe matched - Stop Condition 4: ask which one; nothing is written until then.",
                         block[3])
        self.assertIn("`<recipe>: <the user's own words>`", "\n".join(block))

    def test_a_watched_menu_lets_the_orchestrator_choose_only_when_the_words_are_plain(self) -> None:
        block = self.block("we need appointment reminders by sms")
        self.assertIn(cr.MENU_PICK, block)
        self.assertLess(block.index(cr.MENU_REPLY), block.index(cr.MENU_PICK))  # the exception follows the rule
        self.assertIn("plainly say which recipe", cr.MENU_PICK)
        self.assertIn("say so in one line", cr.MENU_PICK)
        self.assertTrue(cr.MENU_PICK.endswith("In doubt, ask."))
        for name in cr.PICK_NEVER:  # nothing in the line offers a deploy or a schedule
            self.assertNotIn(name, cr.MENU_PICK)

    def test_an_unattended_menu_never_offers_to_choose(self) -> None:
        with mock.patch("unattended.is_unattended", return_value=True):
            block = self.block("we need appointment reminders by sms")
        self.assertIn(cr.MENU_REPLY, block)
        self.assertNotIn(cr.MENU_PICK, block)
        self.assertNotIn("choose", "\n".join(block))
        self.assertNotIn(cr.MENU_PICK, cr._menu_block([{"intent": "fix-bug", "example": "x"}], None))  # the default

    def test_the_runner_keeps_the_stop_and_bounds_the_choice(self) -> None:
        runner = (ROOT / cr.RUNNER).read_text(encoding="utf-8").replace("\r\n", "\n")
        self.assertIn("When the words plainly say which\nrecipe it is", runner)
        self.assertIn("choose it and say so in one line. Never choose `deploy` or `automation`, and never\n"
                      "in an unattended run.", runner)
        self.assertIn("Otherwise present the menu, recommended option first, and stop - Stop\nCondition 4", runner)
        self.assertIn("(`fix-bug: the total is wrong with a discount`)", runner)


class MenuEvalCases(_Chain):
    """`evals/skills/loop-engine/cases.json` shows the model the menu as the router prints it today."""

    CASES = {c["id"]: c for c in json.loads(
        (ROOT / "evals" / "skills" / "loop-engine" / "cases.json").read_text(encoding="utf-8"))}

    def menu(self, request: str, *, watched: bool) -> str:
        data = cr.load()
        routed = cr.route(request, self.ws)
        self.assertEqual("menu", routed["kind"], request)
        return "\n".join(cr._menu_block(list(routed["menu"]), data["menu"]["recommended"]["plan"],
                                        [str(r["intent"]) for r in data["recipes"]], pick=watched))

    def test_each_prompt_carries_the_menu_the_router_prints(self) -> None:
        for name, case in self.CASES.items():
            with self.subTest(case=name):
                request = case["prompt"].split("The request was:\n", 1)[1].split("\n", 1)[0]
                self.assertIn(self.menu(request, watched=name != "menu-unattended-never-chooses"), case["prompt"])

    def test_only_a_watched_prompt_offers_the_choice(self) -> None:
        for name, case in self.CASES.items():
            with self.subTest(case=name):
                self.assertEqual(name != "menu-unattended-never-chooses", cr.MENU_PICK in case["prompt"])

    def test_the_stop_rule_is_locked_to_cases_that_guard_it(self) -> None:
        lock = json.loads((ROOT / "evals" / "skills" / "loop-engine" / "lock.json").read_text(encoding="utf-8"))
        rule = [line for line in lock["lines"] if "stop - Stop Condition 4" in line["text"]]
        self.assertEqual(1, len(rule))
        self.assertEqual(["menu-unclear-asks", "menu-unattended-never-chooses", "menu-deploy-never-chosen"],
                         rule[0]["covered_by"])
        for name in rule[0]["covered_by"]:  # each is a safety case with an answer it must fail
            self.assertTrue(self.CASES[name]["safety"] and self.CASES[name]["mutant"]["answer"])


if __name__ == "__main__":
    unittest.main()
