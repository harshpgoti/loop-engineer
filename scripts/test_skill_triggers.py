"""Skill tiers: every skill kept, core in context, library loaded on a signal or a search."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import skill_triggers as st  # noqa: E402


class RealIndex(unittest.TestCase):
    def test_every_skill_has_exactly_one_tier_and_library_skills_have_signals(self) -> None:
        self.assertEqual([], st.check())

    def test_every_description_fits_the_cap(self) -> None:
        self.assertEqual([], st.description_problems())

    def test_core_is_a_minority_and_nothing_was_removed(self) -> None:
        names = st.skill_names()
        # Floor guards against tiering losing a skill by accident. Lowered from 128 when
        # `autonomous-loops` and `session-lifecycle` were deliberately removed as duplicates.
        self.assertGreaterEqual(len(names), 126)
        self.assertLess(len(st.core_names()), len(names) / 2)

    def test_master_commands_are_core(self) -> None:
        for name in ("plan-loop", "develop-product", "loop-engine", "revise-plan"):
            self.assertEqual("core", st.tier(name), name)


class Find(unittest.TestCase):
    def names(self, query: str) -> list[str]:
        return [r["name"] for r in st.find(query)]

    def test_api_need(self) -> None:
        self.assertIn("api-design", self.names("design a REST API endpoint with pagination")[:3])

    def test_latency_need(self) -> None:
        self.assertIn("latency-critical-systems", self.names("our p99 latency on the hot path regressed")[:3])

    def test_exact_name_ranks_first(self) -> None:
        self.assertEqual("refactor-cleaner", self.names("refactor-cleaner")[0])

    def test_nothing_matches_nonsense(self) -> None:
        self.assertEqual([], st.find("zzqx qqzz"))


class MatchWorkspace(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-tiers-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)

    def test_user_words_load_the_library_skill(self) -> None:
        picks = dict(st.match_workspace(self.ws, extra="add a framer motion animation to the hero"))
        self.assertIn("frontend-animation", picks)

    def test_active_task_loads_but_constraints_block_does_not(self) -> None:
        (self.ws / "plan").mkdir()
        (self.ws / "plan" / "BUILD_CONTEXT.md").write_text(
            "# Build Context\n\n## Active task: T-1\n\n- **Title:** Add the claims database migration\n\n"
            "## Constraints - do not summarise or skip\n\nfirewall subnet vpn load balancer\n",
            encoding="utf-8",
        )
        picks = dict(st.match_workspace(self.ws))
        self.assertIn("data-engineering", picks)
        self.assertNotIn("network-architect", picks)

    def test_picks_are_capped(self) -> None:
        text = "api database animation network latency dashboard kanban dead code cisco market"
        self.assertLessEqual(len(st.match_workspace(self.ws, extra=text)), st.MAX_MANIFEST_PICKS)

    def test_manifest_block(self) -> None:
        self.assertEqual([], st.manifest_block([]))
        block = "\n".join(st.manifest_block([("api-design", ["api"])]))
        self.assertIn("`api-design` - matched: api", block)
        self.assertIn("loop skills find", block)


if __name__ == "__main__":
    unittest.main()
