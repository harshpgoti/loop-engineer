#!/usr/bin/env python3
"""One answer to "what is a skill, and can a user type it?".

When `commands/` was removed, the definition of a command became "a skill whose
frontmatter does not set `user-invocable: false`". That predicate got written six
times - in `chain_bench`, `chain_catalog`, `command_audit`, `living_docs_audit`,
`self_audit` and `skill_audit` - each with its own `split("---", 2)` and its own
index guard.

Six copies of the rule that decides what the catalog contains is how two audits come
to disagree about it. This is the copy.
"""

from __future__ import annotations

import re
from pathlib import Path

FRONTMATTER = re.compile(r"^---\n(.*?)\n---", re.S)

# Declared on a skill that Claude may load from its description but that never appears
# in the `/` menu - model-invoked knowledge rather than an entry point.
NOT_INVOCABLE = re.compile(r"^user-invocable:\s*false\s*$", re.M)


def frontmatter(source: Path | str) -> str:
    """The YAML block between the leading `---` fences, or "" when there is none."""
    if isinstance(source, Path):
        try:
            text = source.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""
    else:
        text = source
    match = FRONTMATTER.match(text)
    return match.group(1) if match else ""


def field(source: Path | str, name: str) -> str:
    """One scalar frontmatter field, unquoted. "" when absent."""
    match = re.search(rf"^{re.escape(name)}:\s*(.+?)\s*$", frontmatter(source), re.M)
    if not match:
        return ""
    return match.group(1).strip().strip('"').strip("'")


def is_user_invocable(source: Path | str) -> bool:
    """A skill is an entry point unless it says otherwise.

    Absent frontmatter counts as invocable: a skill that forgot to declare should show
    up in the menu and be noticed, rather than disappear from it silently.
    """
    return not NOT_INVOCABLE.search(frontmatter(source))


def skill_files(root: Path) -> list[Path]:
    """Every `skills/<name>/SKILL.md` under `root`, in name order."""
    return sorted((root / "skills").glob("*/SKILL.md"))


def command_skills(root: Path) -> list[Path]:
    """The skills a user can type - what `commands/` used to enumerate."""
    return [p for p in skill_files(root) if is_user_invocable(p)]


def command_names(root: Path) -> list[str]:
    return [p.parent.name for p in command_skills(root)]


# Documented aliases: the name a user types, mapped to the skill folder that serves it.
# `install_skills` writes a router per alias so skills-only tools resolve it too, and
# `self_audit` had grown its own partial copy of the same table. Two copies of the map
# that decides what `/adr` means is how one of them comes to be missing `/all-in-one`.
# This is the only copy: `install_skills.ALIASES` and `self_audit` import it.
COMMAND_TO_SKILL: dict[str, str] = {
    "startup-discovery-loop": "plan-loop",
    "startup-build-loop": "develop-product",
    "all-in-one": "loop-engine",
    # Same capability under two names with identical descriptions - the pair the
    # routing paper calls a confusion gap. One skill, and the old name still routes.
    "decision-ledger": "recursive-decision-ledger",
    "adr": "architecture-decision-records",
    "dynamic-workflow": "dynamic-workflow-mode",
}


def public_names(root: Path) -> dict[str, set[str]]:
    """Skill folder -> every `/name` a user could type to reach it.

    Both directions of the alias table are real, which is why this is a set and not one
    name. `/adr` is what the README documents and `architecture-decision-records` is not;
    `/plan-loop` is what it documents and `/startup-discovery-loop` is the alias. A check
    asking "is this command documented?" passes on any of the names.
    """
    aliases: dict[str, set[str]] = {}
    for alias, skill in COMMAND_TO_SKILL.items():
        aliases.setdefault(skill, set()).add(alias)
    return {p.parent.name: {p.parent.name} | aliases.get(p.parent.name, set())
            for p in command_skills(root)}
