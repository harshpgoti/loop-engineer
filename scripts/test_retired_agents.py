"""Loop dropped Factory, Gemini, Hermes, Kimi, Kiro, Pi and Slate.

They are gone from the registry, so no install writes to them any more. Routers an earlier
version left in their folders would keep pointing at this app with nothing to update them,
so an install or uninstall that names no agent (every update runs one) removes Loop's own
files there and leaves the agent's own skills alone.

Drives install_skills.main() as `loop skills ...` does, in a temporary home.
"""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import harness_adapters  # noqa: E402
import install_skills  # noqa: E402

RETIRED = {"factory", "gemini", "hermes", "kimi", "kiro", "pi", "slate"}
MARKER = install_skills.MARKER
LEFT_BEHIND = {".gemini/skills/loop-plan-loop", ".pi/agent/skills/loop-plan-loop", ".pi/agent/prompts/plan-loop.md"}
THEIR_OWN = (".gemini/skills/mine/SKILL.md", ".pi/agent/skills/mine/SKILL.md", ".pi/agent/prompts/mine.md")


class RetiredAgents(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        keys = ("HOME", "USERPROFILE", "LOOP_ENGINEER_HOME", "LOOP_HOME", "LOOP_AUTO_UPDATE")
        self.saved_env = {k: os.environ.get(k) for k in keys}
        os.environ["HOME"] = str(self.home)
        os.environ["USERPROFILE"] = str(self.home)
        os.environ["LOOP_ENGINEER_HOME"] = str(self.tmp / "loop-home")
        os.environ.pop("LOOP_HOME", None)
        os.environ["LOOP_AUTO_UPDATE"] = "off"
        self.saved_root = install_skills.APP_ROOT

    def tearDown(self) -> None:
        install_skills.set_app_root(self.saved_root)
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    def skills(self, *args: str) -> str:
        argv = ["install_skills.py", "--user", "--from-here", "--workspace", str(self.tmp), *args]
        with mock.patch.object(sys, "argv", argv), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(0, install_skills.main())
        return out.getvalue()

    def plant(self) -> None:
        """What an earlier Loop left in two of their folders, next to files the person made."""
        for rel in (".gemini/skills", ".pi/agent/skills"):
            router = self.home / rel / "loop-plan-loop"
            router.mkdir(parents=True)
            (router / "SKILL.md").write_text(
                f"---\nname: loop-plan-loop\n---\n<!-- {MARKER} name=loop-plan-loop -->\n", encoding="utf-8"
            )
            mine = self.home / rel / "mine"
            mine.mkdir()
            (mine / "SKILL.md").write_text("---\nname: mine\n---\nhand-made\n", encoding="utf-8")
        prompts = self.home / ".pi" / "agent" / "prompts"
        prompts.mkdir(parents=True)
        (prompts / "plan-loop.md").write_text(f"---\ndescription: plan\n---\n<!-- {MARKER} -->\n", encoding="utf-8")
        (prompts / "mine.md").write_text("# mine\n", encoding="utf-8")

    def left(self) -> set[str]:
        return {rel for rel in LEFT_BEHIND if (self.home / rel).exists()}

    def assert_their_own_files_kept(self) -> None:
        for rel in THEIR_OWN:
            self.assertTrue((self.home / rel).is_file(), rel)

    def test_the_seven_are_gone_from_the_registry(self):
        self.assertEqual(set(), RETIRED & set(harness_adapters.ADAPTERS))
        self.assertEqual(set(), RETIRED & set(harness_adapters.BINARY_NAMES))
        self.assertEqual(set(), RETIRED & set(install_skills.HOSTS))
        self.assertEqual(set(), RETIRED & set(install_skills.SLASH_COMMAND_HOSTS))
        self.assertFalse((ROOT / "PI.md").exists())
        self.assertEqual(RETIRED, set(install_skills.RETIRED_SKILL_DIRS))

    def test_an_update_removes_what_an_earlier_loop_left_there(self):
        self.plant()
        out = self.skills()  # what auto-update, `loop update` and setup run
        self.assertEqual(set(), self.left())
        self.assert_their_own_files_kept()
        self.assertIn("Loop no longer supports gemini", out)
        self.assertIn("Loop no longer supports pi", out)

    def test_naming_an_agent_leaves_their_folders_alone(self):
        self.plant()
        self.skills("--host", "claude")
        self.skills("--uninstall", "--host", "claude")
        self.assertEqual(LEFT_BEHIND, self.left())

    def test_a_full_uninstall_removes_them_and_a_dry_run_does_not(self):
        self.plant()
        self.skills("--uninstall", "--dry-run")
        self.assertEqual(LEFT_BEHIND, self.left())
        self.skills("--uninstall")
        self.assertEqual(set(), self.left())
        self.assert_their_own_files_kept()

    def test_removing_codex_clears_the_folder_it_no_longer_shares(self):
        """Codex shared `~/.agents/skills` with the retired agents, so `--uninstall --host codex`
        used to keep that folder for them. Codex is its only reader now, so the routers go."""
        self.skills("--host", "codex")
        shared = self.home / ".agents" / "skills"
        self.assertTrue(any(p.name.startswith("loop-") for p in shared.iterdir()))
        out = self.skills("--uninstall", "--host", "codex")
        self.assertEqual([], [p.name for p in shared.iterdir() if p.name.startswith("loop-")] if shared.is_dir() else [])
        self.assertNotIn("kept", out)


if __name__ == "__main__":
    unittest.main()
