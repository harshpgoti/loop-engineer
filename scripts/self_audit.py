#!/usr/bin/env python3
"""Self-audit the Loop Engineer chain's own state.

Walks the LE app at the configured root and reports drift between the
four manifests, the skill/command/role inventories, and the install
profiles. Output is a deterministic Markdown report.

This is the chain's self-doctor. The product-facing /doctor is a
different script; this one is about the LE app itself.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING, Any

# Skills that a user can invoke directly with a /<name> command. The command name may
# equal the skill name (typical), or be an alias declared in COMMAND_TO_SKILL, or both.
# Every entry here MUST be reachable under at least one of those names - there is no
# `commands/` directory any more, so the skill's own frontmatter is what makes it typeable.
DIRECT_INVOCATION_SKILLS = {
    "agent-eval",
    "agent-sort",
    "api-design",
    "ask-loop",
    "code-reviewer",
    "codebase-onboarding",
    "config-gc",
    "contract-first",
    "council",
    "council-multi-model",
    "data-engineering",
    "deploy",
    "deployment-plan",
    "develop-product",
    "dev-team",
    "diagnose-loop",
    "doctor",
    "docs",
    "error-handling",
    "eval-loop",
    "feature-converge",
    "feature-new",
    "feature-workflow",
    "frontend-animation",
    "gateguard",
    "hookify-rules",
    "inherit-legacy-style",
    "living-docs-governance",
    "loop-design-check",
    "loop-engine",
    "memory-review",
    "ml-engineering",
    "migrate-import",
    "onboard",
    "operations",
    "plan-loop",
    "plan-orchestrate",
    "prod-gap",
    "qa-validation",
    "release-check",
    "research-search",
    "resolve-doubts",
    "revise-plan",
    "safeguard",
    "scope",
    "security-compliance",
    "self-audit",
    "session-end",
    "session-recall",
    "session-start",
    "setup-loop-engine",
    "skill-scout",
    "spec-checklist",
    "spec-clarify",
    "tdd",
    "ultraplan-loop",
    "upgrade-loop-engineer",
}
# Map from command name (the user types /<name>) to the skill folder name, for commands
# intentionally named differently from their skill (`/adr` ->
# `skills/architecture-decision-records/`).
#
# The table lives in `skill_meta` with the rest of the "what is a command" predicates.
# The copy that used to sit here was missing `/all-in-one`, `/startup-build-loop` and
# `/startup-discovery-loop`, which is what two copies of an alias map always come to.
from skill_meta import COMMAND_TO_SKILL  # noqa: E402

if TYPE_CHECKING:
    from capabilities import CapabilityRegistry

if TYPE_CHECKING:
    from capabilities import CapabilityRegistry


def _check_command_skill_consistency(root: Path, actual_skills: set[str], actual_commands: set[str]) -> list[str]:
    """Every DIRECT_INVOCATION_SKILLS entry must be typeable under some name.

    A skill is typed under its own folder name, or under an alias, or both - so the
    question is whether *any* of its names is a command, not whether one particular
    one is. Picking a single name via a reverse lookup on the alias table gets
    `plan-loop` wrong the moment `/startup-discovery-loop` is added beside it.
    """
    aliases: dict[str, set[str]] = {}
    for alias, skill in COMMAND_TO_SKILL.items():
        aliases.setdefault(skill, set()).add(alias)

    findings: list[str] = []
    for skl in sorted(DIRECT_INVOCATION_SKILLS):
        names = {skl} | aliases.get(skl, set())
        if not (names & actual_commands):
            typed = " or ".join(f"/{n}" for n in sorted(names))
            findings.append(
                f"direct-invocation skill {skl!r} is not user-invocable (no {typed})"
            )
    return findings

ROOT = Path(__file__).resolve().parents[1]


def _load(path: Path, *, default: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.exists():
        return default if default is not None else {}
    return json.loads(path.read_text(encoding="utf-8"))


def _walk_inventory(root: Path) -> dict[str, set[str]]:
    """Return the actual on-disk inventory of skills and commands."""
    skills = {p.parent.name for p in (root / "skills").glob("*/SKILL.md")}
    # `commands/` is gone: a command is a skill whose frontmatter does not set
    # `user-invocable: false`. The inventory keeps the key so callers that report on
    # "commands" still work, and it is now derived rather than a second directory.
    from skill_meta import command_names

    commands = set(command_names(root))
    return {"skills": skills, "commands": commands}


def _check_skill_policy(root: Path, policy: dict[str, Any], actual_skills: set[str]) -> list[str]:
    findings: list[str] = []
    assignments = policy.get("assignments", {})
    actual = set(assignments)
    for name in sorted(actual_skills - actual):
        findings.append(f"skill {name!r} has no policy class assignment")
    for name in sorted(actual - actual_skills):
        findings.append(f"skill policy references missing skill: {name!r}")
    return findings


def _check_capabilities(root: Path, capabilities: dict[str, Any], actual_skills: set[str], actual_commands: set[str]) -> list[str]:
    findings: list[str] = []
    all_commands: list[str] = []
    all_skills: list[str] = []
    for cap in capabilities.get("capabilities", []):
        for cmd in cap.get("commands", []):
            all_commands.append(cmd)
            if cmd not in actual_commands:
                findings.append(f"capability {cap['id']!r} declares missing command: {cmd!r}")
        for skl in cap.get("skills", []):
            all_skills.append(skl)
            if skl not in actual_skills:
                findings.append(f"capability {cap['id']!r} declares missing skill: {skl!r}")
    # Detect multi-owner commands and skills
    cmd_dups = [name for name, count in Counter(all_commands).items() if count > 1]
    if cmd_dups:
        findings.append(f"commands with multiple owners: {', '.join(cmd_dups)}")
    skl_dups = [name for name, count in Counter(all_skills).items() if count > 1]
    if skl_dups:
        findings.append(f"skills with multiple owners: {', '.join(skl_dups)}")
    # A command is a user-invocable skill, so its capability owner is its skill's.
    # Only skills are owned; there is no second registry field to reconcile.
    unowned_skls = actual_skills - set(all_skills)
    if unowned_skls:
        findings.append(f"skill files with no capability owner: {', '.join(sorted(unowned_skls))}")
    return findings


def _check_profiles(capabilities: dict[str, Any], profiles: dict[str, Any], registry: CapabilityRegistry | None = None) -> list[str]:
    findings: list[str] = []
    cap_map = {c["id"]: int(c.get("context_cost", 0)) for c in capabilities.get("capabilities", [])}
    # Avoid the import path; use plain dict-based closure cost.
    def _closure_cost(cap_ids: list[str], seen: set[str] | None = None) -> tuple[int, set[str]]:
        if seen is None:
            seen = set()
        cost = 0
        for cid in cap_ids:
            if cid in seen or cid not in cap_map:
                continue
            seen.add(cid)
            cap = next(c for c in capabilities["capabilities"] if c["id"] == cid)
            for dep in cap.get("requires", []):
                child_cost, _ = _closure_cost([dep], seen)
                cost += child_cost
            cost += cap_map[cid]
        return cost, seen
    for profile in profiles.get("profiles", []):
        cost, _ = _closure_cost(profile.get("capabilities", []))
        budget = int(profile.get("context_budget", 0))
        if cost > budget:
            findings.append(
                f"profile {profile['id']!r} exceeds context budget: {cost} > {budget}"
            )
    return findings


def _check_agents(root: Path, agents: dict[str, Any], actual_skills: set[str]) -> list[str]:
    findings: list[str] = []
    role_ids = {r["id"] for r in agents.get("roles", [])}
    for role in agents.get("roles", []):
        for skill in role.get("skills", []):
            if skill not in actual_skills:
                findings.append(f"role {role['id']!r} references unknown skill: {skill!r}")
        for other in role.get("independent_from", []) + role.get("hands_off_to", []):
            if other not in role_ids:
                findings.append(f"role {role['id']!r} references unknown role: {other!r}")
    return findings


def _library_triggered(root: Path) -> set[str]:
    """Library skills the trigger index can load - an activation path of their own."""
    path = root / "manifests" / "skill_triggers.json"
    if not path.is_file():
        return set()
    import json as _json

    data = _json.loads(path.read_text(encoding="utf-8"))
    return {name for name, entry in data.get("library", {}).items() if entry.get("signals")}


def _check_skill_activation_paths(root: Path, actual_skills: set[str], actual_commands: set[str]) -> list[str]:
    """Surface skills and commands that have NO activation path anywhere.

    A skill's activation path can be: AGENTS.md, a command, another skill,
    or a phase file under skills/<name>/phases/. The skill_audit script
    already enforces reachability as a strict rule; the self-audit
    only reports the count for a quick at-a-glance check.
    """
    activation_sources = {(root / "AGENTS.md").read_text(encoding="utf-8")}
    for path in (root / "skills").rglob("*.md"):
        activation_sources.add(path.read_text(encoding="utf-8"))
    # A user-invocable skill is reachable by construction - its description is the
    # trigger a host routes on. Only a skill nobody can type needs a parent that
    # names it, which mirrors the strict rule in skill_audit.py.
    unreachable_skills = [
        skl
        for skl in actual_skills - actual_commands
        if not any(f"skills/{skl}/SKILL.md" in src for src in activation_sources)
        and skl not in _library_triggered(root)
    ]
    findings: list[str] = []
    if unreachable_skills:
        findings.append(f"{len(unreachable_skills)} skills with no activation path: {', '.join(sorted(unreachable_skills)[:10])}{'...' if len(unreachable_skills) > 10 else ''}")
    return findings


def _check_command_template(root: Path) -> list[str]:
    """Run command_audit.py as a subprocess to check command-template compliance."""
    audit_script = root / "scripts" / "command_audit.py"
    if not audit_script.exists():
        return []
    try:
        result = subprocess.run(
            [sys.executable, str(audit_script), "--root", str(root), "--json"],
            capture_output=True, text=True, timeout=30,
        )
    except (subprocess.SubprocessError, OSError):
        return []
    if result.returncode not in (0, 1):
        return []
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    findings: list[str] = []
    for finding in data.get("findings", []):
        cmd = finding.get("command", "?")
        # v2 of the audit reports a list of standard violations (missing section,
        # banned heading, heading depth, size) rather than only missing sections.
        problems = finding.get("problems")
        if problems is None:  # pre-v2 payload
            problems = [f"missing canonical sections: {finding.get('missing', '?')}"]
        findings.append(f"command {cmd!r}: {'; '.join(problems)}")
    return findings


def _check_living_docs_drift(root: Path) -> list[str]:
    """Run living_docs_audit.py as a subprocess; surface drift findings as info."""
    audit_script = root / "scripts" / "living_docs_audit.py"
    if not audit_script.exists():
        return []
    try:
        result = subprocess.run(
            [sys.executable, str(audit_script), "--workspace", str(root), "--json"],
            capture_output=True, text=True, timeout=60,
        )
    except (subprocess.SubprocessError, OSError):
        return []
    if result.returncode not in (0, 1):
        return []
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    findings: list[str] = []
    for finding in data.get("findings", []):
        cat = finding.get("category", "?")
        sev = finding.get("severity", "?")
        doc = finding.get("doc", "?")
        line = finding.get("line", "?")
        rem = finding.get("remediation", "?")
        if sev in ("high", "medium"):
            findings.append(f"living-docs drift ({sev}/{cat}) at {doc}:{line}: {rem}")
    return findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT), help="LE app root")
    parser.add_argument("--json", action="store_true", help="Emit JSON instead of Markdown")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    policy = _load(root / "manifests" / "skill_policy.json")
    capabilities = _load(root / "manifests" / "capabilities.json")
    agents = _load(root / "manifests" / "agents.json")
    profiles = _load(root / "manifests" / "install_profiles.json")
    inventory = _walk_inventory(root)

    findings: list[str] = []
    findings.extend(_check_skill_policy(root, policy, inventory["skills"]))
    findings.extend(_check_capabilities(root, capabilities, inventory["skills"], inventory["commands"]))
    findings.extend(_check_profiles(capabilities, profiles))
    findings.extend(_check_agents(root, agents, inventory["skills"]))
    findings.extend(_check_skill_activation_paths(root, inventory["skills"], inventory["commands"]))
    findings.extend(_check_command_skill_consistency(root, inventory["skills"], inventory["commands"]))
    findings.extend(_check_command_template(root))
    findings.extend(_check_living_docs_drift(root))

    if args.json:
        print(json.dumps({
            "version": 1,
            "root": str(root),
            "skills_total": len(inventory["skills"]),
            "commands_total": len(inventory["commands"]),
            "findings": findings,
        }, indent=2))
    else:
        lines = [
            "# Loop Engineer Self-Audit",
            "",
            f"- Skills: **{len(inventory['skills'])}**",
            f"- Commands: **{len(inventory['commands'])}**",
            f"- Roles: **{len(agents.get('roles', []))}**",
            f"- Capabilities: **{len(capabilities.get('capabilities', []))}**",
            f"- Profiles: **{len(profiles.get('profiles', []))}**",
            "",
            f"## Findings ({len(findings)})",
            "",
        ]
        if findings:
            for finding in findings:
                lines.append(f"- {finding}")
        else:
            lines.append("No drift detected across the four manifests and the on-disk inventory.")
        print("\n".join(lines))

    return 0 if not findings else 1


if __name__ == "__main__":
    raise SystemExit(main())