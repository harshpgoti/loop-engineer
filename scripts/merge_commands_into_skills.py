#!/usr/bin/env python3
"""Fold `commands/<name>.md` into `skills/<name>/SKILL.md`, one document per capability.

Claude Code unified slash commands and skills: a skill is a superset of a command,
and where both exist under one name the skill wins. Every one of the 15 harnesses in
`harnesses/` reads skills; only three still declare a legacy command path. So the
command layer is an indirection the hosts no longer need, and keeping it costs three
reads per invocation (`AGENTS.md` -> `commands/<name>.md` -> `skills/<name>/SKILL.md`)
plus a third copy of the registry in AGENTS.md's Portable Commands table.

It also drifts. `commands/plan-loop.md` carried two steps numbered `9a` and two read
entries numbered `9.`, because two lists describing one procedure were edited
independently. One document cannot disagree with itself.

The merge is deliberately mechanical and lossless:

- The **skill body is the base**. It is the canonical procedure and it stays in order.
- A command section with **no counterpart** in the skill is appended verbatim.
- A command section **whose heading the skill already has** is appended under that
  heading only when its text is not already covered there - the two are usually a
  terse summary and its detailed spec, so the check is a normalized containment test
  rather than equality.
- Nothing is ever rewritten or summarized, matching the rule `state_budget.py` holds
  for state files: content moves whole or not at all.

Command-only names (no `skills/<name>/` yet) become a new skill built from the
command, so no capability is lost.

    python scripts/merge_commands_into_skills.py --dry-run
    python scripts/merge_commands_into_skills.py --apply
"""

from __future__ import annotations

import argparse
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMANDS = ROOT / "commands"
SKILLS = ROOT / "skills"

# Sections whose whole purpose was to point at the other file. Once there is one
# document they say nothing: "read commands/x.md then skills/x/SKILL.md" is the
# indirection this migration removes.
DROP_SECTIONS = {"public invocation", "wired from", "wired into"}

# Command headings that mean something different from the skill heading of the same
# name, renamed so the merged document does not stack two unrelated sections.
RENAME = {
    "required reads": "Required Reads",
    "how to interpret": "How To Interpret",
}

FRONTMATTER = re.compile(r"^---\n(.*?)\n---\n", re.S)


def sections(text: str) -> tuple[str, list[tuple[str, str]]]:
    """(preamble, [(heading, body)]) split on `## `."""
    body = FRONTMATTER.sub("", text, count=1)
    out: list[tuple[str, str]] = []
    pre: list[str] = []
    head: str | None = None
    buf: list[str] = []
    for line in body.splitlines(keepends=True):
        m = re.match(r"^## (.+?)\s*$", line)
        if m:
            if head is not None:
                out.append((head, "".join(buf)))
            head, buf = m.group(1).strip(), []
            continue
        (buf if head is not None else pre).append(line)
    if head is not None:
        out.append((head, "".join(buf)))
    return "".join(pre), out


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", s.lower())).strip()


def covered(command_body: str, skill_body: str) -> bool:
    """Is the command's section already said by the skill's section of that name?

    Whole-string containment first, then a per-sentence check, because the command
    version is typically the skill version compressed to one line.
    """
    c, s = norm(command_body), norm(skill_body)
    if not c or c in s:
        return True
    parts = [p for p in re.split(r"(?<=[.;])\s+", c) if len(p.split()) >= 4]
    return bool(parts) and all(p in s for p in parts)


def merge_one(name: str) -> dict:
    cmd_path = COMMANDS / f"{name}.md"
    skill_path = SKILLS / name / "SKILL.md"
    cmd_text = cmd_path.read_text(encoding="utf-8")
    cmd_pre, cmd_secs = sections(cmd_text)

    if not skill_path.is_file():
        return {"name": name, "action": "create", "text": _new_skill(name, cmd_text), "path": skill_path}

    skill_text = skill_path.read_text(encoding="utf-8")
    fm = FRONTMATTER.match(skill_text)
    _, skill_secs = sections(skill_text)
    skill_by_head = {h.lower(): b for h, b in skill_secs}

    appended: list[str] = []
    merged_into: list[str] = []
    lines = [skill_text.rstrip("\n")]

    # The command's preamble - its title line and the prose under it - is content,
    # not chrome. An earlier version of this tool parsed sections and silently
    # dropped everything above the first `##`, losing the one-line statement of what
    # the command is for on all 80 merged files. It is carried as an explicit
    # section whenever the skill does not already say it.
    pre_body = re.sub(r"^#\s.*\n", "", cmd_pre, count=1).strip()
    if pre_body and not covered(pre_body, skill_text):
        appended.append("Invocation")
        lines.append(f"\n\n## Invocation\n\n{pre_body}")

    for head, body in cmd_secs:
        key = head.lower()
        if key in DROP_SECTIONS:
            continue
        target = RENAME.get(key, head)
        if key in skill_by_head:
            if covered(body, skill_by_head[key]):
                continue
            merged_into.append(head)
            lines.append(f"\n\n<!-- merged from commands/{name}.md -->\n\n### {head} (invocation)\n{body.rstrip()}")
        else:
            appended.append(target)
            lines.append(f"\n\n## {target}\n{body.rstrip()}")

    return {
        "name": name,
        "action": "merge",
        "path": skill_path,
        "text": "\n".join(lines).rstrip() + "\n",
        "appended": appended,
        "merged_into": merged_into,
        "has_frontmatter": bool(fm),
    }


def _first_prose(text: str) -> str:
    seen_heading = False
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#"):
            seen_heading = True
            continue
        if seen_heading:
            return line.replace('"', "'")
    return f"Run the {text.splitlines()[0].lstrip('# /')} workflow."


def _new_skill(name: str, cmd_text: str) -> str:
    """A command with no skill becomes one, keeping its whole body."""
    desc = _first_prose(cmd_text)
    trigger = f" Invoke when the user types /{name} or asks for this workflow."
    body = FRONTMATTER.sub("", cmd_text, count=1).strip()
    body = re.sub(r"^#\s*/?" + re.escape(name) + r"\s*$", f"# {name}", body, count=1, flags=re.M)
    if "Inherits `docs/SKILL_CONTRACT.md`" not in body:
        body = re.sub(r"^(# .+\n)", r"\1\nInherits `docs/SKILL_CONTRACT.md`.\n", body, count=1)
    return f'---\nname: {name}\ndescription: "{desc}{trigger}"\n---\n\n{body}\n'


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fold commands into skills.")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    apply = args.apply and not args.dry_run

    names = sorted(p.stem for p in COMMANDS.glob("*.md"))
    created = merged = 0
    for name in names:
        result = merge_one(name)
        if result["action"] == "create":
            created += 1
            note = "CREATE skill"
        else:
            merged += 1
            note = f"merge (+{len(result['appended'])} sections, {len(result['merged_into'])} nested)"
        print(f"  {name:<32} {note}")
        if apply:
            result["path"].parent.mkdir(parents=True, exist_ok=True)
            result["path"].write_text(result["text"], encoding="utf-8")

    print(f"\n{merged} merged, {created} created" + ("" if apply else "  (dry run - nothing written)"))
    if apply:
        backup = ROOT / ".loop" / "backups" / "commands"
        backup.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists():
            shutil.rmtree(backup)
        shutil.copytree(COMMANDS, backup)
        print(f"commands/ copied to {backup.relative_to(ROOT)} before removal")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
