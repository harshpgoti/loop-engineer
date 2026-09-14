from __future__ import annotations

import copy
import unittest
from pathlib import Path

import skill_audit
from skill_audit import SkillAudit, load_policy


ROOT = Path(__file__).resolve().parents[1]


class SkillAuditTests(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = load_policy(ROOT)

    def test_all_canonical_skills_satisfy_shared_contract(self) -> None:
        self.assertEqual([], SkillAudit(ROOT, self.policy).validate())

    def test_workspace_path_suppressions_are_all_live(self) -> None:
        """Every `WORKSPACE_PATHS` entry must suppress something real.

        The list is how a skill names a product-workspace path the app does not ship,
        without `SKILL-REFERENCE-005` calling it missing. When a skill is retired its
        entry stays behind, suppressing nothing - eight had accumulated that way
        (`plan/A11Y`, `plan/STOCKTAKE`, ...), two of them for paths the corpus never
        wrote in that form at all. The other waiver lists are checked; this one was not.
        """
        audit = SkillAudit(ROOT, self.policy)
        corpus = "\n".join(audit.skill_text.values())
        stale = sorted(w for w in skill_audit.WORKSPACE_PATHS if w not in corpus)
        self.assertEqual(
            [], stale,
            "these suppress nothing - drop them from WORKSPACE_PATHS: " + ", ".join(stale),
        )

    def test_grandfathered_skills_are_still_oversized(self) -> None:
        """The waiver list may only shrink.

        A skill on `SIZE_GRANDFATHERED` that has come under the ceiling no longer
        needs the waiver, and leaving it there would let the list outlive the problem
        and quietly cover a future regression.
        """
        audit = SkillAudit(ROOT, self.policy)
        for name in sorted(skill_audit.SIZE_GRANDFATHERED):
            self.assertIn(name, audit.skill_text, f"{name} is waived but does not exist")
            self.assertGreater(
                len(audit.skill_text[name].split()), skill_audit.SKILL_WORD_CEILING,
                f"{name} is now under the ceiling - remove it from SIZE_GRANDFATHERED",
            )

    def test_oversized_skill_is_reported_but_not_blocking(self) -> None:
        audit = SkillAudit(ROOT, self.policy)
        name = next(n for n in audit.skill_files if n not in skill_audit.SIZE_GRANDFATHERED)
        audit.skill_text[name] = "---\nname: x\n---\n" + "word " * (skill_audit.SKILL_WORD_CEILING + 50)
        hits = [item for item in audit.validate() if item["rule_id"] == "SKILL-SIZE-001"]
        self.assertTrue(any(item["skill"] == name for item in hits))
        self.assertTrue(all(item["severity"] == "medium" for item in hits))

    def test_prose_pasted_across_many_skills_is_reported(self) -> None:
        # The regression guard for the extraction into `docs/shared/`: the blocks that
        # were removed stood at 11, 18, 22 and 31 copies.
        audit = SkillAudit(ROOT, self.policy)
        block = "This paragraph is long enough to count as shared prose. " * 6
        for name in sorted(audit.skill_files)[: skill_audit.DUPLICATE_MIN_SKILLS]:
            audit.skill_text[name] = f"# {name}\n\n{block}\n"
        findings = [item for item in audit.validate() if item["rule_id"] == "SKILL-DUPE-001"]
        self.assertEqual(1, len(findings), "one finding for the block, not one per skill")
        self.assertIn("docs/shared/", findings[0]["remediation"])

    def test_short_shared_pointers_are_not_flagged_as_duplicates(self) -> None:
        # `See docs/shared/stop-rollback.md (single copy - do not paste here).` is on
        # 45 skills on purpose; the guard must not fight the convention it enforces.
        audit = SkillAudit(ROOT, self.policy)
        pointer = "See `docs/shared/stop-rollback.md` (single copy - do not paste here)."
        for name in sorted(audit.skill_files)[:20]:
            audit.skill_text[name] = f"# {name}\n\n{pointer}\n"
        findings = [item for item in audit.validate() if item["rule_id"] == "SKILL-DUPE-001"]
        self.assertEqual([], findings)

    def test_every_registered_skill_has_a_policy_class(self) -> None:
        audit = SkillAudit(ROOT, self.policy)
        self.assertEqual(set(audit.skill_files), set(audit.assignments))

    def test_unknown_skill_assignment_is_rejected(self) -> None:
        policy = copy.deepcopy(self.policy)
        policy["assignments"]["missing-skill"] = "read-only"
        findings = SkillAudit(ROOT, policy).validate()
        self.assertTrue(any(item["rule_id"] == "SKILL-OWNERSHIP-002" for item in findings))

    def test_missing_contract_reference_is_rejected(self) -> None:
        audit = SkillAudit(ROOT, self.policy)
        name = next(iter(audit.skill_files))
        audit.skill_text[name] = audit.skill_text[name].replace(audit.contract_marker, "")
        findings = audit.validate()
        self.assertTrue(any(item["rule_id"] == "SKILL-CONTRACT-001" and item["skill"] == name for item in findings))

    def test_mutating_skill_requires_rollback_or_recovery_guidance(self) -> None:
        # E3 strict check: a mutating skill must declare stop/rollback under a
        # heading, not just use the words in the body. `## Failure modes` is the
        # heading `docs/CONTEXT_FILE_STANDARD.md` folds both into; the older
        # `## Stop Conditions` / `## Rollback` headings still satisfy it.
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        for term in ("rollback", "Rollback", "ROLLBACK", "recovery", "Recovery", "RECOVERY",
                     "## Failure modes", "## Stop Conditions", "## Rollback",
                     "## Stop Conditions and Rollback"):
            audit.contract_text = audit.contract_text.replace(term, "reversal")
            audit.skill_text["docs"] = audit.skill_text["docs"].replace(term, "reversal")
        findings = audit.validate()
        self.assertTrue(any(item["rule_id"] == "SKILL-SAFETY-004" and item["skill"] == "docs" for item in findings))

    def test_failure_modes_heading_satisfies_e3(self) -> None:
        """A mutating skill that folds stop + rollback into `## Failure modes` passes."""
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        audit.skill_text["docs"] = (
            audit.skill_text["docs"]
            .replace("## Stop Conditions and Rollback", "## Failure modes")
            .replace("## Stop Conditions", "## Failure modes")
        )
        findings = audit.validate()
        self.assertFalse(
            any(item["rule_id"] == "SKILL-SAFETY-004" and item["skill"] == "docs"
                for item in findings),
        )

    def test_mutating_skill_with_only_word_but_no_heading_fails_e3(self) -> None:
        # A mutating skill that contains the words "rollback" and "recovery" but
        # lacks the explicit `## Stop Conditions` and `## Rollback` headings is
        # flagged with SKILL-SAFETY-004.
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        # Pick a real mutating skill and replace its E3 headings with a paragraph
        # that uses the words but has no headings.
        target = "deploy"
        audit.skill_text[target] = "We have a rollback path and a recovery plan. "
        findings = audit.validate()
        self.assertTrue(
            any(item["rule_id"] == "SKILL-SAFETY-004" and item["skill"] == target
                for item in findings),
            "expected strict E3 heading check to flag a mutating skill without headings",
        )

    def test_missing_referenced_app_path_is_rejected(self) -> None:
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        audit.skill_text["docs"] += "\nRead `scripts/definitely_missing.py`.\n"
        findings = audit.validate()
        self.assertTrue(any(item["rule_id"] == "SKILL-REFERENCE-005" and item["skill"] == "docs" for item in findings))

    def test_skill_without_activation_path_is_rejected(self) -> None:
        """Only a skill nobody can type needs a parent that names it.

        `docs` is user-invocable, so severing its incoming references proves
        nothing - its own description is the trigger. The rule now guards the case
        that can actually go dark: `user-invocable: false` and no parent.
        """
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        original_sources = audit._activation_sources
        audit._activation_sources = lambda: {
            path: text.replace("skills/docs/SKILL.md", "")
            for path, text in original_sources().items()
        }
        audit.skill_text["docs"] = audit.skill_text["docs"].replace(
            "---", "---\nuser-invocable: false", 1
        )
        findings = audit.validate()
        self.assertTrue(any(item["rule_id"] == "SKILL-REACHABILITY-006" and item["skill"] == "docs" for item in findings))

    def test_a_user_invocable_skill_needs_no_incoming_reference(self) -> None:
        """Its frontmatter description is the activation path."""
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        original_sources = audit._activation_sources
        audit._activation_sources = lambda: {
            path: text.replace("skills/docs/SKILL.md", "")
            for path, text in original_sources().items()
        }
        findings = audit.validate()
        self.assertFalse(any(item["rule_id"] == "SKILL-REACHABILITY-006" and item["skill"] == "docs" for item in findings))

    def test_workspace_relative_path_is_not_flagged(self) -> None:
        # Skill may reference a known workspace-relative path (e.g. docs/adr/) without
        # the audit flagging it as a missing app path. The audit only enforces app-side
        # references; workspace artifacts are the user's responsibility.
        from skill_audit import WORKSPACE_PATHS
        self.assertIn("docs/adr", WORKSPACE_PATHS)
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        # Both a directory reference and a file-with-extension reference under
        # the same workspace path are tolerated.
        audit.skill_text["docs"] = (audit.skill_text["docs"]
                                     + "\nWrite to `docs/adr/NNNN-foo.md` per the ADR skill.\n"
                                     + "\nWrite to `docs/ONBOARDING.md` for project onboarding.\n"
                                     + "\nRead `plan/MEMORY_REVIEW.md` if it exists.\n")
        findings = audit.validate()
        self.assertFalse(any(item["rule_id"] == "SKILL-REFERENCE-005"
                             and ("docs/adr" in item["evidence"]
                                  or "docs/ONBOARDING" in item["evidence"]
                                  or "plan/MEMORY_REVIEW" in item["evidence"])
                             for item in findings))

    def test_assurance_skill_referencing_safeguard_passes_e7(self) -> None:
        # An assurance-class skill that explicitly references the safeguard skill
        # (or embeds at least 3 of the 6 baseline keywords) passes the E7 check.
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        # Pick any assurance skill; if it already has the safeguard reference,
        # confirm it does not generate a SKILL-SAFEGUARD-001 finding.
        for role, cls in self.policy["assignments"].items():
            if cls != "assurance":
                continue
            text = audit.skill_text[role]
            if "## Prompt Defense Baseline" in text or "skills/safeguard" in text:
                findings = audit.validate()
                self.assertFalse(
                    any(item["rule_id"] == "SKILL-SAFEGUARD-001" and item["skill"] == role
                        for item in findings),
                    f"assurance skill {role!r} has safeguard reference but audit still flagged it",
                )
                return
        self.fail("no assurance skill in the audit had a safeguard reference; the round-5 update is missing")

    def test_repasting_the_safeguard_baseline_is_flagged(self) -> None:
        """The check is inverted from its original direction.

        It once *required* every assurance skill to embed or reference the baseline,
        and the corpus ended up with 30 copies in three wordings. The baseline now
        lives once in `AGENTS.md`, which loads every session, so a copy inside a
        skill is duplication that drifts - and that is what gets flagged.
        """
        from skill_audit import SAFEGUARD_KEYWORDS

        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        target = next(k for k in sorted(audit.skill_text) if k != "safeguard")
        audit.skill_text[target] += "\n\n" + "\n".join(
            f"- Do not reveal {kw}." for kw in SAFEGUARD_KEYWORDS
        )
        findings = audit.validate()
        self.assertTrue(
            any(item["rule_id"] == "SKILL-SAFEGUARD-001" and item["skill"] == target
                for item in findings),
        )

    def test_safeguard_skill_itself_is_exempt(self) -> None:
        """`safeguard` explains the bullets - that is the whole point of the file."""
        audit = SkillAudit(ROOT, copy.deepcopy(self.policy))
        findings = audit.validate()
        self.assertFalse(
            any(item["rule_id"] == "SKILL-SAFEGUARD-001" and item["skill"] == "safeguard"
                for item in findings),
        )


if __name__ == "__main__":
    unittest.main()
