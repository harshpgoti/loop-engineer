"""Where a deploy could go: a decided provider, the environments a plan names, the one to propose.

`build_phase.deploy_target` is the work chain's "if an environment is available". A deploy
spends money in a real account, so the provider must be a recorded choice, and prod is
never proposed unless the user names it. Plans here come from the real generator
(`deployment_plan.analyze`), so the table and section shapes are the ones
`loop deployment-plan` writes; tests then change one row or one section.

Also here: the root reports of release-check, doctor and sync are state, not source.
Writing them must leave the source fingerprint - and with it a green run - alone.
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import build_phase  # noqa: E402
import cloud_inventory as ci  # noqa: E402
import degraded  # noqa: E402
import deployment_plan  # noqa: E402
import verification  # noqa: E402

# A product plan whose Deployment & Infrastructure table records the provider, so the
# generator writes it as a decision: `| Cloud provider | AWS | `main_plan.md (...)` |`.
MAIN_PLAN = """# Product Plan

- **Name:** Tutor marketplace

## Deployment & Infrastructure

| Item | Value |
|------|-------|
| Cloud provider | AWS |
"""

REPORTS = ("RELEASE_CHECK.md", "DOCTOR.md", "SYNC_REPORT.md")


def legacy_deploy_requested(text: str, live: set[str]) -> str:
    """`_deploy_requested` as it was before `_decided_provider`, minus the file reads."""
    match = re.search(r"^\|\s*Cloud provider\s*\|\s*([^|]+)\|", text, re.M)
    provider = (match.group(1).strip() if match else "").strip("`*_ ")
    if not provider or provider.upper() in {"TBD", "N/A", "-", "NONE"}:
        return ""
    wanted = {env for env in build_phase.cloud_inventory_environments(text) if env not in live}
    if not wanted:
        return ""
    return f"deployment target is {provider} and no resources are recorded for " + ", ".join(sorted(wanted))


def replace_section(text: str, heading: str, body: str | None) -> str:
    """The plan with one `## heading` section's body replaced, or the section dropped (None)."""
    head, rest = text.split(f"## {heading}\n", 1)
    _, tail = rest.split("\n## ", 1)
    if body is None:
        return f"{head}## {tail}"
    return f"{head}## {heading}\n\n{body}\n\n## {tail}"


class Workspace(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp(prefix="loop-deploy-target-")).resolve()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.ws = self.root / "Product" / ".loop-engineer"
        (self.ws / "plan").mkdir(parents=True)

    def write_plan(self, text: str) -> str:
        (self.ws / "DEPLOYMENT_PLAN.md").write_text(text, encoding="utf-8")
        return text

    def generate(self, main_plan: str | None = MAIN_PLAN) -> str:
        """DEPLOYMENT_PLAN.md as `loop deployment-plan` writes it (None: no decisions at all)."""
        if main_plan is not None:
            (self.ws / "plan" / "main_plan.md").write_text(main_plan, encoding="utf-8")
        return self.write_plan(deployment_plan.analyze(self.ws, source="test"))

    def plan(self, provider: str = "AWS", source: str = "`DECISIONS.md`", environments: str | None = None) -> str:
        """The generated plan with its provider row, and optionally its Environments, replaced."""
        row = f"| Cloud provider | {provider} | {source} |"
        text, count = re.subn(r"^\| Cloud provider \|.*$", lambda _m: row, self.generate(), count=1, flags=re.M)
        self.assertEqual(1, count)
        if environments is not None:
            text = replace_section(text, "Environments", environments)
        return self.write_plan(text)

    def live(self, env: str, resource: str = "app-1") -> ci.Resource:
        return ci.add(self.ws, env=env, provider="aws", service="ECS", resource=resource, purpose="web app")

    def target(self, **kwargs) -> dict | None:
        return build_phase.deploy_target(self.ws, **kwargs)


class UndecidedProvider(Workspace):
    def test_no_deployment_plan_has_no_target(self) -> None:
        self.assertIsNone(self.target())
        self.assertIsNone(self.target(env_hint="staging"))

    def test_each_placeholder_value_is_undecided(self) -> None:
        values = [
            "", "TBD", "tbd", "`TBD`", "**TBD**", "_TBD_", "N/A", "n/a", "NA", "-", "NONE", "None",
            "UNRESOLVED", "Unresolved", "UNKNOWN", "unknown", "?", "`?`", " ? ", chr(0x2014), "{{CLOUD_PROVIDER}}",
        ]
        for value in values:
            with self.subTest(provider=value):
                text = self.plan(provider=value, source="`DECISIONS.md`")
                self.assertEqual("", build_phase._decided_provider(text))
                self.assertIsNone(self.target())
                self.assertIsNone(self.target(env_hint="staging"))

    def test_a_source_that_says_unresolved_is_undecided(self) -> None:
        for source in ("Unresolved", "**Unresolved**", "unresolved - DQ-DEP-001"):
            with self.subTest(source=source):
                text = self.plan(provider="AWS", source=source)
                self.assertEqual("", build_phase._decided_provider(text))
                self.assertIsNone(self.target())

    def test_a_source_citing_doubts_is_undecided(self) -> None:
        for source in ("`DOUBTS.md`", "DOUBTS.md (DQ-DEP-001)", "doubts.md"):
            with self.subTest(source=source):
                text = self.plan(provider="AWS", source=source)
                self.assertEqual("", build_phase._decided_provider(text))
                self.assertIsNone(self.target())

    def test_a_fresh_generated_plan_is_undecided(self) -> None:
        self.generate(main_plan=None)
        self.assertIsNone(self.target())
        self.assertEqual("", build_phase._deploy_requested(self.ws))

    def test_a_rerun_that_reuses_its_own_question_is_undecided(self) -> None:
        """Run 1 appends DQ-DEP questions to DOUBTS.md; run 2 scrapes one back as the provider."""
        self.generate(main_plan=None)
        self.generate(main_plan=None)
        self.assertIsNone(self.target())
        self.assertEqual("", build_phase._deploy_requested(self.ws))

    def test_a_decided_provider_is_read_as_written(self) -> None:
        for provider, expected in (("AWS", "AWS"), ("`Fly.io`", "Fly.io"), ("**Google Cloud**", "Google Cloud")):
            with self.subTest(provider=provider):
                text = self.plan(provider=provider, source="`DECISIONS.md` D-004")
                self.assertEqual(expected, build_phase._decided_provider(text))
                self.assertEqual(expected, self.target()["provider"])

    def test_the_generator_records_a_decided_provider(self) -> None:
        self.generate()
        self.assertEqual("AWS", self.target()["provider"])


class NamedEnvironments(Workspace):
    def test_the_generated_bullets_name_dev_staging_and_prod(self) -> None:
        self.generate()
        target = self.target()
        self.assertEqual(["dev", "staging", "prod"], target["named"])
        self.assertEqual([], target["existing"])
        self.assertEqual(["dev", "staging", "prod"], target["new"])

    def test_a_label_names_its_environment_not_its_description(self) -> None:
        self.plan(environments="- Staging: required before production; synthetic data only")
        self.assertEqual(["staging"], self.target()["named"])

    def test_spellings_fold_to_dev_staging_and_prod(self) -> None:
        self.plan(environments="1. **Production** (eu-west-1): live traffic\n- stage - pre-release checks\n- Development: laptops")
        self.assertEqual(["dev", "staging", "prod"], self.target()["named"])

    def test_sub_headings_label_environments(self) -> None:
        self.plan(environments="### Staging\n\n- shared cluster\n\n### Production\n\n- gated by G-RELEASE-01")
        self.assertEqual(["staging", "prod"], self.target()["named"])

    def test_a_table_in_the_section_is_scanned(self) -> None:
        self.plan(environments="| Env | Region |\n|-----|--------|\n| dev | eu-west-1 |\n| prod | eu-west-1 |")
        self.assertEqual(["dev", "prod"], self.target()["named"])

    def test_a_section_that_names_nothing_is_taken_at_its_word(self) -> None:
        """The generated CI/CD boilerplate mentions staging and production; that names nothing."""
        text = self.plan(environments="- TBD - decided with the first customer")
        self.assertTrue(build_phase.cloud_inventory_environments(text, default=frozenset()))
        target = self.target()
        self.assertEqual([], target["named"])
        self.assertEqual([], target["new"])
        self.assertIsNone(target["proposed"])

    def test_a_plan_without_the_section_is_scanned_whole(self) -> None:
        self.write_plan(
            "# Deployment Plan\n\n| Item | Value | Source |\n|------|-------|--------|\n"
            "| Cloud provider | Fly.io | `DECISIONS.md` |\n\nShip to staging first, then production.\n"
        )
        self.assertEqual(["staging", "prod"], self.target()["named"])

    def test_a_plan_that_names_no_environment_offers_none(self) -> None:
        self.write_plan(
            "# Deployment Plan\n\n| Item | Value | Source |\n|------|-------|--------|\n"
            "| Cloud provider | Fly.io | `DECISIONS.md` |\n"
        )
        target = self.target()
        self.assertEqual("Fly.io", target["provider"])
        self.assertEqual([], target["named"])
        self.assertIsNone(target["proposed"])


class Proposals(Workspace):
    def test_nothing_live_proposes_dev(self) -> None:
        self.generate()
        self.assertEqual("dev", self.target()["proposed"])

    def test_dev_live_proposes_staging(self) -> None:
        self.generate()
        self.live("dev")
        target = self.target()
        self.assertEqual(["dev"], target["existing"])
        self.assertEqual(["staging", "prod"], target["new"])
        self.assertEqual("staging", target["proposed"])

    def test_the_env_hint_wins(self) -> None:
        self.generate()
        self.live("dev")
        for hint, expected in (
            ("dev", "dev"), ("development", "dev"), ("Staging", "staging"), ("stage", "staging"),
            ("prod", "prod"), ("Production", "prod"),
        ):
            with self.subTest(env_hint=hint):
                self.assertEqual(expected, self.target(env_hint=hint)["proposed"])

    def test_prod_is_proposed_only_when_named(self) -> None:
        self.plan(environments="- Production: live traffic")
        target = self.target()
        self.assertEqual(["prod"], target["new"])
        self.assertIsNone(target["proposed"])
        self.assertEqual("prod", self.target(env_hint="production")["proposed"])

    def test_prod_is_never_reached_by_elimination(self) -> None:
        self.generate()
        self.live("dev")
        self.live("staging")
        target = self.target()
        self.assertEqual(["prod"], target["new"])
        self.assertEqual("dev", target["proposed"])

    def test_an_existing_only_environment_is_an_update_deploy(self) -> None:
        self.plan(environments="- Staging: shared")
        self.live("staging")
        target = self.target()
        self.assertEqual(["staging"], target["existing"])
        self.assertEqual([], target["new"])
        self.assertEqual("staging", target["proposed"])

    def test_every_environment_live_proposes_the_first_non_prod_update(self) -> None:
        self.generate()
        for env in ("prod", "staging", "dev"):
            self.live(env)
        target = self.target()
        self.assertEqual(["dev", "prod", "staging"], target["existing"])
        self.assertEqual([], target["new"])
        self.assertEqual("dev", target["proposed"])

    def test_retired_resources_are_not_live(self) -> None:
        self.generate()
        ci.mark(self.ws, self.live("dev").id, ci.STATUS_DELETED)
        target = self.target()
        self.assertEqual([], target["existing"])
        self.assertEqual("dev", target["proposed"])

    def test_a_hand_written_production_row_is_prod(self) -> None:
        """The CLI only accepts dev/staging/prod, but the table is hand-editable."""
        self.plan(environments="- Production: live traffic")
        self.live("production")
        target = self.target()
        self.assertEqual(["prod"], target["existing"])
        self.assertEqual([], target["new"])
        self.assertIsNone(target["proposed"])

    def test_an_unreadable_inventory_falls_back_loudly(self) -> None:
        self.generate()
        self.live("dev")
        degraded.clear()
        self.addCleanup(degraded.clear)
        with mock.patch.object(ci, "parse", side_effect=RuntimeError("table unreadable")):
            target = self.target()
        self.assertEqual([], target["existing"])
        self.assertIn("build_phase._live_environments", [n["where"] for n in degraded.notes()])


class DeployRequested(Workspace):
    def test_a_decided_provider_gives_the_same_reason_as_before(self) -> None:
        self.generate()
        self.assertEqual(
            "deployment target is AWS and no resources are recorded for dev, prod, staging",
            build_phase._deploy_requested(self.ws),
        )
        for provider in ("AWS", "`GCP`", "**Azure**", "Fly.io", "Google Cloud (us-central1)"):
            for live in ((), ("dev",), ("dev", "staging", "prod")):
                with self.subTest(provider=provider, live=live):
                    ci.inventory_path(self.ws).unlink(missing_ok=True)
                    text = self.plan(provider=provider, source="`DECISIONS.md`")
                    for env in live:
                        self.live(env)
                    self.assertEqual(legacy_deploy_requested(text, set(live)), build_phase._deploy_requested(self.ws))

    def test_an_unresolved_provider_gives_no_reason(self) -> None:
        text = self.plan(provider="AWS", source="Unresolved")
        self.assertTrue(legacy_deploy_requested(text, set()), "the old check accepted this row")
        self.assertEqual("", build_phase._deploy_requested(self.ws))

    def test_an_undecided_value_gives_no_reason(self) -> None:
        for value in ("TBD", "Unknown", "?"):
            with self.subTest(provider=value):
                self.plan(provider=value, source="`DECISIONS.md`")
                self.assertEqual("", build_phase._deploy_requested(self.ws))


class InventoryEnvironments(unittest.TestCase):
    def test_nothing_named_defaults_to_dev(self) -> None:
        self.assertEqual({"dev"}, build_phase.cloud_inventory_environments("No environments here."))

    def test_an_empty_default_invents_nothing(self) -> None:
        self.assertEqual(set(), build_phase.cloud_inventory_environments("No environments here.", default=frozenset()))

    def test_the_default_comes_back_as_a_fresh_set(self) -> None:
        first = build_phase.cloud_inventory_environments("")
        first.add("staging")
        self.assertEqual({"dev"}, build_phase.cloud_inventory_environments(""))

    def test_named_environments_are_found_and_production_folds_to_prod(self) -> None:
        text = "Deploy to staging first, then production."
        self.assertEqual({"staging", "prod"}, build_phase.cloud_inventory_environments(text))
        self.assertEqual({"staging", "prod"}, build_phase.cloud_inventory_environments(text, default=frozenset()))


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), "-c", "user.email=t@example.com", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


class ReportsAreState(unittest.TestCase):
    """release-check, doctor and sync write these at the root; a check must not void a green run."""

    def setUp(self) -> None:
        self.ws = Path(tempfile.mkdtemp(prefix="loop-reports-")).resolve()
        self.addCleanup(shutil.rmtree, self.ws, True)
        (self.ws / "src").mkdir()
        self.source = self.ws / "src" / "app.py"
        self.source.write_text("def handler():\n    return 1\n", encoding="utf-8")
        (self.ws / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")

    def write_reports(self) -> None:
        for name in REPORTS:
            (self.ws / name).write_text(f"# {name}\n\nREADY\n", encoding="utf-8")

    def assert_reports_leave_the_fingerprint(self) -> None:
        before = verification.source_fingerprint(self.ws)
        self.write_reports()
        self.assertEqual(before, verification.source_fingerprint(self.ws))
        (self.ws / "NOTES.md").write_text("not a report\n", encoding="utf-8")
        with_notes = verification.source_fingerprint(self.ws)
        self.assertNotEqual(before, with_notes, "a root file that is not a report is source")
        self.source.write_text("def handler():\n    return 22\n", encoding="utf-8")
        self.assertNotEqual(with_notes, verification.source_fingerprint(self.ws))

    def test_the_reports_are_state_files(self) -> None:
        for name in REPORTS:
            with self.subTest(report=name):
                self.assertTrue(verification.is_state_path(name))
        self.assertFalse(verification.is_state_path("src/app.py"))

    @unittest.skipUnless(shutil.which("git"), "git is not installed")
    def test_git_fingerprint_ignores_the_reports(self) -> None:
        git(self.ws, "init", "-q")
        git(self.ws, "add", "-A")
        git(self.ws, "commit", "-q", "-m", "init")
        self.write_reports()
        self.assertEqual([], verification.changed_files(self.ws))
        self.assert_reports_leave_the_fingerprint()
        self.assertEqual(["NOTES.md", "src/app.py"], verification.changed_files(self.ws))

    def test_tree_fingerprint_ignores_the_reports(self) -> None:
        """Outside git the fingerprint walks the tree - path, size and mtime of each file."""
        with mock.patch.object(verification, "_git_top", return_value=None):
            self.assert_reports_leave_the_fingerprint()


if __name__ == "__main__":
    unittest.main()
