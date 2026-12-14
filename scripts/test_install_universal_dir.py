"""Codex moved its user skills to `~/.agents/skills`; the installer follows it there.

Codex scans the universal `~/.agents/skills` and, for backward compatibility only, the
deprecated `$CODEX_HOME/skills` (`codex-rs/ext/skills/src/host_roots.rs`). Its roots are
de-duplicated by path, not by skill name, so a router left in both is listed twice.

Writing `~/.agents/skills` at user scope has a second consequence. Every agent that
also scans it beside a dir of its own would then see two copies of each skill. Those
agents must share the one copy instead. An uninstall for one of them must not strand the
rest.

Codex is the only such agent in the registry today, so these tests add two stand-in rows -
`reader` (short library mode) and `indexer` (index mode) - to keep the sharing rules
tested for the next agent that reads the universal dir.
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

sys.path.insert(0, str(Path(__file__).resolve().parent))

import harness_adapters  # noqa: E402
import install_skills  # noqa: E402

MARKER = install_skills.MARKER


def _router(path: Path, name: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "SKILL.md").write_text(f"---\nname: {name}\n---\n<!-- {MARKER} name={name} -->\n", encoding="utf-8")


def _own_skill(path: Path, name: str) -> None:
    path.mkdir(parents=True, exist_ok=True)
    (path / "SKILL.md").write_text(f"---\nname: {name}\n---\nhand-made\n", encoding="utf-8")


class UniversalUserDir(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.saved_env = {k: os.environ.get(k) for k in ("HOME", "USERPROFILE", "LOOP_AUTO_UPDATE")}
        os.environ["HOME"] = str(self.home)
        os.environ["USERPROFILE"] = str(self.home)
        os.environ["LOOP_AUTO_UPDATE"] = "off"
        self.saved_root = install_skills.APP_ROOT
        stand_ins = {"reader": "short", "indexer": "index"}
        rows = {name: {"user": f"~/.{name}/skills", "project": ".agents/skills"} for name in stand_ins}
        adapters = {name: {"name": name, "skill_paths": rows[name], "library_mode": mode}
                    for name, mode in stand_ins.items()}
        for patch in (mock.patch.dict(install_skills.HOSTS, rows), mock.patch.dict(harness_adapters.ADAPTERS, adapters)):
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self) -> None:
        install_skills.set_app_root(self.saved_root)
        for key, value in self.saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers -------------------------------------------------------------

    def install(self, hosts: list[str] | None = None, *, dry_run: bool = False) -> str:
        with redirect_stdout(io.StringIO()) as out:
            code = install_skills.cmd_install(
                hosts or list(install_skills.HOSTS), "user", self.tmp, dry_run=dry_run, from_here=True
            )
        self.assertEqual(0, code)
        return out.getvalue()

    def uninstall(self, hosts: list[str] | None = None) -> str:
        with redirect_stdout(io.StringIO()) as out:
            install_skills.cmd_uninstall(hosts or list(install_skills.HOSTS), "user", self.tmp, dry_run=False)
        return out.getvalue()

    def routers(self, rel: str) -> set[str]:
        root = self.home / rel
        if not root.is_dir():
            return set()
        return {p.name for p in root.iterdir() if p.is_dir() and p.name.startswith("loop-") and (p / "SKILL.md").is_file()}

    def visible_dirs(self, host: str) -> list[Path]:
        """Every user-scope dir this agent scans, per the registry."""
        dirs = [install_skills._dest_for(host, "user", self.tmp)]
        if install_skills._reads_universal(host):
            dirs.append(install_skills._dest_for("universal", "user", self.tmp))
        legacy = install_skills.LEGACY_SKILL_DIRS.get(host)
        if legacy:
            dirs.append(install_skills._resolve(legacy["user"], self.tmp))
        return list(dict.fromkeys(dirs))

    # -- the registry ----------------------------------------------------------

    def test_codex_row_points_at_the_universal_dir_and_names_the_deprecated_one(self) -> None:
        self.assertEqual({"user": "~/.agents/skills", "project": ".agents/skills"}, install_skills.HOSTS["codex"])
        self.assertEqual("~/.codex/skills", install_skills.LEGACY_SKILL_DIRS["codex"]["user"])

    def test_project_scope_is_unchanged(self) -> None:
        dests = install_skills.destinations(list(install_skills.HOSTS), "project", self.tmp)
        self.assertEqual(self.tmp / ".agents" / "skills", dests["codex"])
        self.assertEqual(self.tmp / ".agents" / "skills", dests["reader"])
        self.assertEqual(self.tmp / ".claude" / "skills", dests["claude"])

    # -- install -----------------------------------------------------------------

    def test_codex_routers_land_in_agents_skills_and_survive_the_universal_sweep(self) -> None:
        self.install()
        shared = self.routers(".agents/skills")
        self.assertIn("loop-loop-engine", shared)
        self.assertTrue((self.home / ".agents" / "skills" / install_skills.MANIFEST_NAME).is_file())
        self.assertEqual(set(), self.routers(".codex/skills"))

    def test_every_agent_sees_each_router_exactly_once(self) -> None:
        self.install()
        for host in install_skills.HOSTS:
            if host == "universal":
                continue
            seen: dict[str, int] = {}
            for folder in self.visible_dirs(host):
                if folder.is_dir():
                    for entry in folder.iterdir():
                        if entry.name.startswith("loop-") and (entry / "SKILL.md").is_file():
                            seen[entry.name] = seen.get(entry.name, 0) + 1
            with self.subTest(host=host):
                self.assertIn("loop-loop-engine", seen, f"{host} sees no routers")
                doubled = sorted(name for name, n in seen.items() if n > 1)
                self.assertEqual([], doubled, f"{host} lists these twice")

    def test_old_codex_routers_are_pruned_and_everything_else_there_stays(self) -> None:
        legacy = self.home / ".codex" / "skills"
        _router(legacy / "loop-plan-loop", "loop-plan-loop")
        _router(legacy / "plan-loop", "plan-loop")  # bare-name wrapper from Loop v1/v2
        _own_skill(legacy / ".system" / "skill-creator", "skill-creator")  # Codex's bundled skills
        _own_skill(legacy / "my-skill", "my-skill")
        (legacy / install_skills.MANIFEST_NAME).write_text(
            '{"generator": "loop-engineer", "installed": ["loop-plan-loop"]}', encoding="utf-8"
        )
        out = self.install()
        self.assertFalse((legacy / "loop-plan-loop").exists())
        self.assertFalse((legacy / "plan-loop").exists())
        self.assertTrue((legacy / ".system" / "skill-creator" / "SKILL.md").is_file())
        self.assertTrue((legacy / "my-skill" / "SKILL.md").is_file())
        self.assertFalse((legacy / install_skills.MANIFEST_NAME).exists())
        self.assertIn("deprecated", out)

    def test_a_reader_shares_the_universal_copy_and_loses_its_own(self) -> None:
        own_dir = self.home / ".reader" / "skills"
        _router(own_dir / "loop-plan-loop", "loop-plan-loop")
        _own_skill(own_dir / "handmade", "handmade")
        self.install()
        self.assertEqual(set(), self.routers(".reader/skills"))
        self.assertTrue((own_dir / "handmade" / "SKILL.md").is_file())
        self.assertIn("loop-plan-loop", self.routers(".agents/skills"))
        self.assertEqual(set(), self.routers(".indexer/skills"))

    def test_a_non_reader_keeps_its_own_dir(self) -> None:
        self.install()
        self.assertIn("loop-loop-engine", self.routers(".claude/skills"))

    def test_shared_dir_keeps_library_routers_through_an_index_host_reinstall(self) -> None:
        library = [n for n in install_skills.command_names() if not install_skills.is_core(n)]
        if not library:
            self.skipTest("no library-tier commands in this checkout")
        self.install()
        name = f"{install_skills.DIR_PREFIX}{library[0]}"
        self.assertIn(name, self.routers(".agents/skills"))
        self.install(["indexer"])  # an index-mode host on its own
        self.assertIn(name, self.routers(".agents/skills"), "a Codex user can no longer type it")

    def test_one_reader_alone_on_a_fresh_machine_uses_its_own_dir(self) -> None:
        self.install(["reader"])
        self.assertIn("loop-loop-engine", self.routers(".reader/skills"))
        self.assertFalse((self.home / ".agents").exists())

    def test_dry_run_writes_nothing(self) -> None:
        self.install(dry_run=True)
        self.assertEqual([], list(self.home.iterdir()))

    # -- detection ---------------------------------------------------------------

    def test_detected_only_finds_codex_by_its_config_dir(self) -> None:
        picked = install_skills.host_selection(None, True, self.tmp, True)
        self.assertNotIn("codex", picked)
        (self.home / ".codex").mkdir()
        picked = install_skills.host_selection(None, True, self.tmp, True)
        self.assertIn("codex", picked)

    # -- uninstall -----------------------------------------------------------------

    def test_uninstalling_one_reader_keeps_the_copy_the_others_read(self) -> None:
        self.install()
        out = self.uninstall(["codex"])
        self.assertIn("loop-loop-engine", self.routers(".agents/skills"))
        self.assertIn("kept", out)

    def test_full_uninstall_clears_shared_legacy_and_own_dirs(self) -> None:
        self.install()
        legacy = self.home / ".codex" / "skills"
        _router(legacy / "loop-plan-loop", "loop-plan-loop")
        _own_skill(legacy / "my-skill", "my-skill")
        self.uninstall()
        leftovers = sorted(
            str(p.relative_to(self.home)) for p in self.home.rglob("SKILL.md") if MARKER in p.read_text(encoding="utf-8")
        )
        self.assertEqual([], leftovers)
        self.assertTrue((legacy / "my-skill" / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main(verbosity=2)
