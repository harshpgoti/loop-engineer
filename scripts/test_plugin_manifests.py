"""The plugin packages: Claude Code, Codex, Cursor and Grok Build install this repository as one plugin.

Checks the manifests agree with each other and with the files they name, that the session-start hook prints the
shape each host reads, that the launchers stay runnable by sh (LF line endings), and that Loop never updates a
plugin host's copy of itself or points routers at it.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

NAME = "loop-engineer"
PLUGIN_MANIFESTS = (".claude-plugin/plugin.json", ".codex-plugin/plugin.json", ".cursor-plugin/plugin.json")
MARKETPLACES = (".claude-plugin/marketplace.json", ".cursor-plugin/marketplace.json", ".agents/plugins/marketplace.json")


def load(rel: str) -> dict:
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def entry(rel: str) -> dict:
    plugins = load(rel)["plugins"]
    assert len(plugins) == 1, rel
    return plugins[0]


class ManifestTests(unittest.TestCase):
    def test_every_manifest_names_the_same_plugin_and_version(self):
        versions = set()
        for rel in PLUGIN_MANIFESTS:
            data = load(rel)
            self.assertEqual(data["name"], NAME, rel)
            self.assertRegex(data.get("version", ""), r"^\d+\.\d+\.\d+$", rel)
            versions.add(data["version"])
            self.assertTrue(data["description"].strip(), rel)
        self.assertEqual(len(versions), 1, f"bump the version in all three manifests together: {versions}")
        for rel in MARKETPLACES:
            self.assertEqual(load(rel)["name"], NAME, rel)
            self.assertEqual(entry(rel)["name"], NAME, rel)
            # A version on an entry would fight the plugin's own manifest (Claude Code warns; plugin.json wins).
            self.assertNotIn("version", entry(rel), rel)

    def test_component_paths_are_relative_and_exist(self):
        for rel in (".codex-plugin/plugin.json", ".cursor-plugin/plugin.json"):
            data = load(rel)
            for key in ("skills", "hooks"):
                value = data[key]
                self.assertTrue(value.startswith("./") and ".." not in value, f"{rel} {key}: {value}")
                self.assertTrue((ROOT / value).exists(), f"{rel} {key}: {value} is missing")
        self.assertGreater(len(list((ROOT / "skills").glob("*/SKILL.md"))), 100)

    def test_marketplaces_point_at_the_repository_root(self):
        self.assertEqual(entry(".claude-plugin/marketplace.json")["source"], "./")
        self.assertEqual(entry(".cursor-plugin/marketplace.json")["source"], "./")
        codex = entry(".agents/plugins/marketplace.json")
        self.assertEqual(codex["source"], {"source": "url", "url": "./"})
        self.assertEqual(codex["policy"]["installation"], "AVAILABLE")
        self.assertTrue(codex["policy"]["authentication"] and codex["category"])
        for rel in PLUGIN_MANIFESTS:
            self.assertTrue((ROOT / rel).is_file(), rel)

    def test_codex_listing_has_the_interface_codex_requires(self):
        data = load(".codex-plugin/plugin.json")
        self.assertTrue(data["author"]["name"])
        interface = data["interface"]
        for key in ("displayName", "shortDescription", "longDescription", "developerName", "category", "capabilities"):
            self.assertTrue(interface.get(key), key)
        self.assertLessEqual(len(interface["displayName"]), 30)
        self.assertLessEqual(len(interface.get("defaultPrompt", [])), 3)
        self.assertLessEqual(len(data.get("keywords", [])), 25)

    def test_no_manifest_carries_an_email(self):
        for rel in PLUGIN_MANIFESTS + MARKETPLACES:
            self.assertNotIn("@", json.dumps(load(rel)).replace("loop-engineer@", ""), rel)


class HookTests(unittest.TestCase):
    def setUp(self):
        spec = importlib.util.spec_from_file_location("plugin_session_start", ROOT / "hooks" / "session_start.py")
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_hook_files_run_the_launcher(self):
        claude = load("hooks/hooks.json")["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/hooks/run-hook.cmd", claude)
        cursor = load("hooks/hooks-cursor.json")
        self.assertEqual(cursor["version"], 1)
        self.assertEqual(cursor["hooks"]["sessionStart"][0]["command"], "./hooks/run-hook.cmd session_start")
        self.assertTrue((ROOT / "hooks" / "session_start.py").is_file())

    def test_each_host_gets_exactly_the_shape_it_reads(self):
        text = self.mod.context(ROOT, "python3")
        self.assertIn(f"{ROOT.as_posix()}/AGENTS.md", text)
        self.assertIn("scripts/loop_cli.py", text)
        self.assertEqual(self.mod.payload(text, {"CURSOR_PLUGIN_ROOT": "x", "CLAUDE_PLUGIN_ROOT": "x"}),
                         {"additional_context": text})
        self.assertEqual(self.mod.payload(text, {"CLAUDE_PLUGIN_ROOT": "x"}),
                         {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": text}})

    def test_launchers_keep_lf_line_endings_for_sh(self):
        for rel in ("hooks/run-hook.cmd", "bin/loop"):
            raw = (ROOT / rel).read_bytes()
            self.assertNotIn(b"\r", raw, f"{rel} needs LF line endings or sh cannot run it")
        self.assertTrue((ROOT / "hooks/run-hook.cmd").read_bytes().startswith(b": << 'CMDBLOCK'\n"))
        self.assertTrue((ROOT / "bin/loop").read_bytes().startswith(b"#!/usr/bin/env sh\n"))
        attrs = (ROOT / ".gitattributes").read_text(encoding="utf-8")
        for rel in ("hooks/run-hook.cmd", "bin/loop"):
            self.assertIn(f"{rel} text eol=lf", attrs)


class PluginCopyTests(unittest.TestCase):
    def test_plugin_host_copies_are_recognised(self):
        from loop_home import is_plugin_copy

        home = Path(tempfile.gettempdir())
        for rel in (".claude/plugins/cache/loop-engineer/loop-engineer/0.1.0",
                    ".claude/plugins/marketplaces/loop-engineer",
                    ".codex/plugins/cache/loop-engineer/loop-engineer/local",
                    ".cursor/plugins/cache/loop-engineer/loop-engineer/abc123",
                    ".grok/Plugins/Cache/loop-engineer"):
            self.assertTrue(is_plugin_copy(home / rel), rel)
        for rel in (".loop-engineer/app", "work/loop-engineer", "plugins/loop-engineer"):
            self.assertFalse(is_plugin_copy(home / rel), rel)
        self.assertFalse(is_plugin_copy(ROOT))

    def test_auto_update_never_touches_a_plugin_copy(self):
        import auto_update

        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / ".codex" / "plugins" / "cache" / "loop-engineer" / "loop-engineer" / "local"
            (copy / ".git").mkdir(parents=True)
            with mock.patch.dict(os.environ, {"LOOP_AUTO_UPDATE": "pull"}), \
                    mock.patch.object(auto_update, "_git", side_effect=AssertionError("git must not run")):
                result = auto_update.maybe_auto_update(copy, Path(tmp) / "data", force=True)
        self.assertFalse(result["ran"])
        self.assertIn("plugin copy", result["skip"])

    def test_routers_are_never_pointed_at_a_plugin_copy(self):
        import install_skills

        before = install_skills.APP_ROOT
        with tempfile.TemporaryDirectory() as tmp:
            copy = Path(tmp) / ".claude" / "plugins" / "cache" / "loop-engineer" / "loop-engineer" / "0.1.0"
            copy.mkdir(parents=True)
            try:
                with mock.patch.object(install_skills, "router_app_root", return_value=copy), \
                        mock.patch.object(install_skills, "install_dest",
                                          side_effect=AssertionError("no router may be written")):
                    code = install_skills.cmd_install(["claude"], "project", Path(tmp), dry_run=False)
            finally:
                install_skills.set_app_root(before)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
