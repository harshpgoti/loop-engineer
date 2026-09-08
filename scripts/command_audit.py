"""Audit the chain's commands against `docs/CONTEXT_FILE_STANDARD.md`.

A command is a skill that does not set `user-invocable: false` - there is no
`commands/` directory. Each one carries three required H2 sections:

- ## Required Reads
- ## Loop
- ## Output

and may add any of: When to use, Failure modes, Continuation, Approval Criteria,
Related Skills, Script, Command - optional sections are not enumerated here, because a
list that is never checked reads as policy while enforcing nothing.

Old names for the required three (`Workflow`, `Read First`, `Output (locked)`, ...) are
reported with the name to move to. They used to be accepted as aliases, which put this
audit at odds with the standard that lists them under "Headings this replaces".

Some headings are *banned*. `## How To Interpret`, `## Invocation`, `## Purpose`
and `## When to Activate` all restated the frontmatter `description`, which is
already in context on every session before any body loads. An earlier version of
this script *required* `## How To Interpret`, which is how the corpus grew to 222
trigger-restatement sections across 128 skills - 8,195 words the agent paid for
and learned nothing from. Requiring a section is how a section spreads, so the
banned list is enforced as strictly as the required one.

Also checked: exactly one H1, H2 count within the 6-8 the corpus study supports,
no H4 or deeper, and body length against the ceiling. Headings inside fenced code
blocks are ignored - report templates legitimately contain `##` lines.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_SECTIONS = ["Required Reads", "Loop", "Output"]

# Old names for the required three. These were accepted as aliases, which quietly put
# the audit at odds with the standard that lists them under "Headings this replaces":
# a skill could reintroduce `## Workflow` and pass. The corpus now has none of them, so
# they are reported by the name to move to rather than silently tolerated.
RENAMED_SECTIONS = {
    "Read First": "Required Reads",
    "Process": "Loop",
    "Workflow": "Loop",
    "Required method": "Loop",
    "Output (locked)": "Output",
    "Output Schema (locked)": "Output",
}

# Restate the frontmatter `description`; see the module docstring.
BANNED_SECTIONS = [
    "How To Interpret",
    "Invocation",
    "Purpose",
    "When to Activate",
    "Summary",
]

# `docs/CONTEXT_FILE_STANDARD.md` rule 4.
#
# Not the corpus study's 600. That number came from a survey of always-on context files
# (CLAUDE.md / AGENTS.md), and a SKILL.md is read once, by the run that needs it. Applied
# here the borrowed figure flagged two thirds of the corpus, and the only fix it left was
# splitting live procedures across sibling files - adding the hops the standard's rule 3
# exists to prevent.
#
# 1,000 is anchored to what the corpus reaches with the duplication gone: median 750,
# p75 895. It still bites on the tail, and it is far tighter than the 20,000-byte
# (~3,000-word) ceiling `skill_audit.py` had been enforcing alone.
BODY_WORD_CEILING = 1_000
MAX_H2 = 8

# The always-on layer: read every session whatever the task, so a word here is paid far
# more often than a word in a skill. These are 2511.12884's numbers directly, unlike the
# on-demand ceiling above.
ALWAYS_ON_CEILINGS = {
    "AGENTS.md": 900,
    "CLAUDE.md": 300,
    "CURSOR.md": 300,
    "CODEX.md": 300,
    "OPENCODE.md": 300,
    "GROK.md": 300,
    "PI.md": 300,
    "CLINE.md": 300,
}
# Skills whose procedure genuinely does not compress below the ceiling. The list
# may only shrink - `test_command_audit.py` fails when an entry drops under it.
SIZE_GRANDFATHERED = frozenset({
    "plan-loop",
    "autonomous-loops",
    "develop-product",
    "loop-engine",
    "scope",
})


def _command_skills(root: Path) -> list[Path]:
    """Skills a user can type - see `skill_meta`."""
    from skill_meta import command_skills

    return command_skills(root)


def headings(body: str) -> list[tuple[int, str]]:
    """(level, name) for every ATX heading outside a fenced code block."""
    out: list[tuple[int, str]] = []
    fence = False
    for line in body.splitlines():
        if re.match(r"^\s*```", line):
            fence = not fence
            continue
        if fence:
            continue
        m = re.match(r"^(#{1,6}) (.+?)\s*$", line)
        if m:
            out.append((len(m.group(1)), m.group(2)))
    return out


def split_front_matter(text: str) -> tuple[str, str]:
    m = re.match(r"^(---\n.*?\n---\n)(.*)$", text, re.S)
    return (m.group(1), m.group(2)) if m else ("", text)


def audit_one(path: Path) -> list[str]:
    """Every standard violation in one skill file."""
    name = path.parent.name
    text = path.read_text(encoding="utf-8")
    _, body = split_front_matter(text)
    heads = headings(body)
    h2 = [n for lvl, n in heads if lvl == 2]
    problems: list[str] = []

    renamed = {old: new for old, new in RENAMED_SECTIONS.items() if old in h2}
    for canon in REQUIRED_SECTIONS:
        if canon not in h2 and canon not in renamed.values():
            problems.append(f"missing `## {canon}`")
    for old, new in sorted(renamed.items()):
        problems.append(f"`## {old}` is the old name for `## {new}` - rename it")
    for banned in BANNED_SECTIONS:
        if banned in h2:
            problems.append(f"banned `## {banned}` (the frontmatter description is the trigger)")

    n_h1 = sum(1 for lvl, _ in heads if lvl == 1)
    if n_h1 != 1:
        problems.append(f"{n_h1} H1 headings (expected exactly 1)")
    if any(lvl >= 4 for lvl, _ in heads):
        problems.append("H4 or deeper heading")
    if len(h2) > MAX_H2:
        problems.append(f"{len(h2)} H2 sections (ceiling {MAX_H2})")

    words = len(body.split())
    if words > BODY_WORD_CEILING and name not in SIZE_GRANDFATHERED:
        problems.append(f"body is {words:,} words (ceiling {BODY_WORD_CEILING:,})")
    return problems


def audit_always_on(root: Path) -> list[dict[str, Any]]:
    """The files loaded every session, whatever the task.

    These were the one part of the standard nothing checked. `AGENTS.md` drifted to 980
    words - 9% over - and only a hand count caught it, which is exactly the file where
    drift is most expensive: every word is paid on every session, in every tool.
    """
    findings = []
    for rel, ceiling in ALWAYS_ON_CEILINGS.items():
        path = root / rel
        if not path.exists():
            continue
        words = len(path.read_text(encoding="utf-8").split())
        if words > ceiling:
            findings.append({
                "command": rel,
                "path": rel,
                "problems": [f"always-on file is {words:,} words (ceiling {ceiling:,})"],
            })
    return findings


def audit(root: Path) -> dict[str, Any]:
    findings = audit_always_on(root)
    commands = _command_skills(root)
    for path in sorted(commands):
        problems = audit_one(path)
        if problems:
            findings.append({
                "command": path.parent.name,
                "path": f"skills/{path.parent.name}/SKILL.md",
                "problems": problems,
            })
    return {
        "version": 2,
        "root": str(root),
        "standard": "docs/CONTEXT_FILE_STANDARD.md",
        "total_commands": len(commands),
        "findings": findings,
    }


def render_markdown(result: dict[str, Any]) -> str:
    lines = [
        "# Command-Template Audit",
        "",
        f"Standard: `{result['standard']}`",
        f"Total commands: **{result['total_commands']}**",
        f"Commands with findings: **{len(result['findings'])}**",
        "",
    ]
    if not result["findings"]:
        lines.append("Every command file matches the standard.")
        return "\n".join(lines)
    lines += ["| Command | Findings |", "|---|---|"]
    for f in result["findings"]:
        lines.append(f"| `{f['command']}` | {'; '.join(f['problems'])} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--check",
        action="store_true",
        help="explicit check mode: exit 1 on any finding (the default; kept for CI compatibility)",
    )
    args = parser.parse_args(argv)
    result = audit(Path(args.root).resolve())
    print(json.dumps(result, indent=2) if args.json else render_markdown(result))
    return 0 if not result["findings"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
