"""Removing an agent's routers sticks: an install that names no agent (auto-update, `loop update`, an upgrade,
`loop setup`) leaves that agent out until the person names it again with `loop skills install --host <agent>`.

Drives install_skills.main() as `loop skills ...` does, in a temporary home.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import install_skills  # noqa: E402


class RouterRemovalSticks(unittest.TestCase):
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

    def routers(self, rel: str) -> int:
        root = self.home / rel
        return sum(1 for p in root.iterdir() if p.name.startswith("loop-")) if root.is_dir() else 0

    def recorded(self) -> list[str]:
        path = self.tmp / "loop-home" / "data" / install_skills.REMOVED_FILE
        return json.loads(path.read_text(encoding="utf-8"))["hosts"] if path.exists() else []

    def test_a_removed_agent_stays_removed_until_named_again(self):
        self.skills("--host", "claude", "--host", "cursor")
        self.assertGreater(self.routers(".claude/skills"), 0)
        self.assertGreater(self.routers(".cursor/skills"), 0)

        self.skills("--uninstall", "--host", "claude")
        self.assertEqual(0, self.routers(".claude/skills"))
        self.assertEqual(["claude"], self.recorded())

        out = self.skills()  # what auto-update, `loop update` and setup run
        self.assertIn("Skipped claude", out)
        self.assertEqual(0, self.routers(".claude/skills"))
        self.assertGreater(self.routers(".cursor/skills"), 0)

        self.skills("--host", "claude")
        self.assertGreater(self.routers(".claude/skills"), 0)
        self.assertEqual([], self.recorded())

    def test_a_dry_run_records_nothing(self):
        self.skills("--host", "claude")
        self.skills("--uninstall", "--host", "claude", "--dry-run")
        self.assertEqual([], self.recorded())
        self.assertGreater(self.routers(".claude/skills"), 0)


if __name__ == "__main__":
    unittest.main()
