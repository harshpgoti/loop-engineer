"""Second-provider config, context-usage probe, and executable constraints."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import constraints  # noqa: E402
import probe  # noqa: E402
import providers  # noqa: E402
import trace_log  # noqa: E402


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class Temp(unittest.TestCase):
    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-ppc-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        patcher = mock.patch.dict(os.environ, {"LOOP_NO_GH": "1", "LOOP_REVIEW_PROVIDER": "", "LOOP_COUNCIL_PROVIDER": ""})
        patcher.start()
        self.addCleanup(patcher.stop)


class Providers(Temp):
    def test_config_file_and_relationship(self) -> None:
        (self.ws / "loop.local.yml").write_text(
            "# local\nreview:\n  provider: openai\n  command: codex exec --sandbox read-only\ncouncil:\n  provider: anthropic\n",
            encoding="utf-8",
        )
        self.assertEqual("openai", providers.provider(self.ws, "review")["provider"])
        self.assertEqual("cross-provider", providers.relationship(self.ws, "review", "claude"))
        self.assertEqual("same-provider", providers.relationship(self.ws, "council", "claude"))
        self.assertEqual("unverified", providers.relationship(self.ws, "review", "cursor"))
        self.assertIn("codex exec", "\n".join(providers.manifest_lines(self.ws, "claude")))

    def test_env_wins_and_absent_is_reported(self) -> None:
        with mock.patch.object(providers, "ROOT", self.ws):
            self.assertEqual("not configured", providers.relationship(self.ws, "council"))
            with mock.patch.dict(os.environ, {"LOOP_COUNCIL_PROVIDER": "Google"}):
                self.assertEqual("google", providers.provider(self.ws, "council")["provider"])


class Probe(Temp):
    def test_unused_lines_and_hot_directories(self) -> None:
        (self.ws / "CONTEXT.md").write_text(
            "# Context\n\nRun tests with `uv run pytest`.\nMigrations live in `db/migrations`.\n", encoding="utf-8"
        )
        trace_log.span(self.ws, "execute_tool", {"gen_ai.tool.name": "Bash", "loop.command": "uv run pytest -q"})
        for name in ("a.py", "b.py", "c.py"):
            trace_log.span(self.ws, "execute_tool", {"gen_ai.tool.name": "Read", "loop.file_path": f"src/billing/{name}"})
        result = probe.report(self.ws)
        unused = [row["text"] for row in result["unused"]]
        self.assertTrue(any("db/migrations" in t for t in unused))
        self.assertFalse(any("uv run pytest" in t for t in unused))
        self.assertEqual("src/billing", result["hot_directories"][0]["directory"])
        self.assertFalse(result["enough_trace"])


class Constraints(Temp):
    def setUp(self) -> None:
        super().setUp()
        (self.ws / "src").mkdir()
        (self.ws / "src" / "app.py").write_text("x = 1\n", encoding="utf-8")
        (self.ws / "src" / "repo.py").write_text("x = 1\n", encoding="utf-8")
        git(self.ws, "init", "-q")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "init")

    def rules(self) -> dict:
        return {f["rule"]: f for f in constraints.check(self.ws)}

    def test_secret_value_in_a_changed_file_is_high(self) -> None:
        (self.ws / "src" / "app.py").write_text("KEY = 'AKIAABCDEFGHIJKLMNOP'\n", encoding="utf-8")
        found = self.rules()
        self.assertEqual("high", found["AGENTS#6-secrets"]["severity"])
        self.assertIn("src/app.py:1", found["AGENTS#6-secrets"]["location"])

    def test_untested_unverified_source_change_is_reported(self) -> None:
        (self.ws / "src" / "app.py").write_text("x = 2\n", encoding="utf-8")
        found = self.rules()
        self.assertIn("AGENTS#10-tests", found)
        self.assertIn("AGENTS#10-verified", found)

    def test_tenant_scope_rule_when_configured(self) -> None:
        (self.ws / ".loop").mkdir()
        (self.ws / ".loop" / "dev_config.json").write_text(json.dumps({"constraints": {"tenant_scope": {
            "paths": ["src/repo.py"], "query": r"select\(", "required": "tenant_id"}}}), encoding="utf-8")
        (self.ws / "src" / "repo.py").write_text("rows = db.select(Claim)\n", encoding="utf-8")
        self.assertIn("AGENTS#7-tenant-scope", self.rules())
        (self.ws / "src" / "repo.py").write_text("rows = db.select(Claim).where(tenant_id=tid)\n", encoding="utf-8")
        self.assertNotIn("AGENTS#7-tenant-scope", self.rules())

    def test_clean_tree_has_no_findings(self) -> None:
        self.assertEqual([], constraints.check(self.ws))


if __name__ == "__main__":
    unittest.main()
