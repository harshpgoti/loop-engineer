"""Tier-aware routers: nothing uninstalled that a user can type, nothing listed that a session does not need."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness_adapters  # noqa: E402
import install_skills  # noqa: E402


class Render(unittest.TestCase):
    def test_core_router_has_full_description_and_no_hide_flag(self) -> None:
        text = install_skills.render_router("plan-loop", mode="hidden")
        self.assertNotIn("disable-model-invocation", text)
        self.assertIn(install_skills.command_description("plan-loop"), text)
        self.assertNotIn("Invoke when the user types", text)

    def test_library_router_hidden_mode_keeps_slash_but_hides_description(self) -> None:
        text = install_skills.render_router("api-design", mode="hidden")
        self.assertIn("disable-model-invocation: true", text)
        self.assertIn("Loop library skill /api-design", text)
        self.assertIn("skills/api-design/SKILL.md", text)

    def test_library_router_short_mode(self) -> None:
        text = install_skills.render_router("api-design", mode="short")
        self.assertNotIn("disable-model-invocation", text)
        description = next(line for line in text.splitlines() if line.startswith("description:"))
        self.assertLessEqual(len(description.split()), 16)

    def test_default_mode_is_full_for_every_skill(self) -> None:
        self.assertNotIn("Loop library skill", install_skills.render_router("api-design"))


class Destinations(unittest.TestCase):
    def setUp(self) -> None:
        self.dest = Path(tempfile.mkdtemp(prefix="loop-tier-dest-"))
        self.addCleanup(shutil.rmtree, self.dest, True)
        self.names = install_skills.command_names()

    def test_index_mode_installs_core_and_core_aliases_only(self) -> None:
        install_skills.install_dest(self.dest, self.names, dry_run=False, mode="index")
        self.assertTrue((self.dest / "loop-plan-loop" / "SKILL.md").is_file())
        self.assertTrue((self.dest / "loop-adr" / "SKILL.md").is_file())
        self.assertFalse((self.dest / "loop-api-design").exists())
        self.assertFalse((self.dest / "loop-decision-ledger").exists())

    def test_switching_to_index_prunes_library_routers(self) -> None:
        install_skills.install_dest(self.dest, self.names, dry_run=False, mode="short")
        self.assertTrue((self.dest / "loop-api-design").exists())
        _, _, pruned = install_skills.install_dest(self.dest, self.names, dry_run=False, mode="index")
        self.assertGreater(pruned, 0)
        self.assertFalse((self.dest / "loop-api-design").exists())

    def test_hidden_mode_keeps_every_skill_typable(self) -> None:
        written, _, _ = install_skills.install_dest(self.dest, self.names, dry_run=False, mode="hidden")
        self.assertEqual(len(self.names) + len(install_skills.ALIASES), written)

    def test_slash_command_hosts_keep_every_command(self) -> None:
        written, _ = install_skills.install_commands(self.dest, self.names, dry_run=False, mode="short")
        self.assertEqual(len(self.names) + len(install_skills.ALIASES), written)
        self.assertIn("Loop library skill /api-design", (self.dest / "api-design.md").read_text(encoding="utf-8"))


class Modes(unittest.TestCase):
    def test_every_harness_declares_a_valid_mode(self) -> None:
        for name, adapter in harness_adapters.ADAPTERS.items():
            self.assertIn(adapter.get("library_mode"), harness_adapters.LIBRARY_MODES, name)

    def test_only_claude_hides_descriptions(self) -> None:
        hidden = [n for n in harness_adapters.ADAPTERS if harness_adapters.library_mode(n) == "hidden"]
        self.assertEqual(["claude"], hidden)

    def test_shared_directory_takes_the_mode_every_host_can_read(self) -> None:
        self.assertEqual("hidden", install_skills.combined_mode(["claude"]))
        self.assertEqual("index", install_skills.combined_mode(["gemini", "factory"]))
        self.assertEqual("short", install_skills.combined_mode(["codex", "gemini"]))


if __name__ == "__main__":
    unittest.main()
