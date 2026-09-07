#!/usr/bin/env python3
"""List the Loop Engineer chain's skills with class, capability, and reachability.

Emits a Markdown table by default; --json for tooling. The output is the
single source of truth for "what does the chain have?" — the user can
ask /skill-list and get an answer without grepping the directory.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


def _load_json(path: Path, *, default: dict[str, Any] | None = None) -> dict[str, Any]:
    if not path.exists():
        return default if default is not None else {}
    return json.loads(path.read_text(encoding="utf-8"))


def _build_owners(capabilities: dict[str, Any]) -> dict[str, str]:
    """skill -> owning capability.

    This also built a command->capability map from a `commands` registry field that no
    longer exists, and every caller discarded it: `skill_owner, _ = _build_owners(...)`.
    """
    return {
        skl: cap["id"]
        for cap in capabilities.get("capabilities", [])
        for skl in cap.get("skills", [])
    }


def _activation_paths(root: Path) -> dict[str, list[str]]:
    """For each skill, the sources that can activate it.

    This read every skill file once per skill - 128 skills meant 16,259 reads and
    16,898 globs, and `loop skill-list` took 8.4 seconds for a listing. It also still
    globbed `commands/`, which no longer exists, so that inner loop did nothing but
    walk a missing directory.

    The corpus is read once and scanned in memory instead: O(n) reads for O(n^2)
    comparisons that were never the expensive part.
    """
    ag = root / "AGENTS.md"
    ag_text = ag.read_text(encoding="utf-8", errors="ignore") if ag.exists() else ""

    corpus = {
        path.parent.name: path.read_text(encoding="utf-8", errors="ignore")
        for path in (root / "skills").glob("*/SKILL.md")
    }

    sources: dict[str, list[str]] = {}
    for skill in corpus:
        needle = f"skills/{skill}/SKILL.md"
        found: list[str] = ["AGENTS.md"] if needle in ag_text else []
        found += [
            f"skills/{other}/SKILL.md"
            for other, text in corpus.items()
            if other != skill and needle in text
        ]
        sources[skill] = found
    return sources


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=str(ROOT))
    parser.add_argument("--class", dest="class_filter", default=None, help="Filter by class (e.g. assurance)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve()

    policy = _load_json(root / "manifests" / "skill_policy.json")
    capabilities = _load_json(root / "manifests" / "capabilities.json")
    assignments = policy.get("assignments", {})

    skills = sorted(p.parent.name for p in (root / "skills").glob("*/SKILL.md") if p.parent.name != "SKILL.md")
    skill_owner = _build_owners(capabilities)
    sources = _activation_paths(root)

    if args.class_filter:
        skills = [s for s in skills if assignments.get(s) == args.class_filter]

    rows = [
        {
            "skill": skl,
            "class": assignments.get(skl, "?"),
            "capability": skill_owner.get(skl, "unowned"),
            "activation_paths": sources.get(skl, []),
        }
        for skl in skills
    ]

    if args.json:
        print(json.dumps({"version": 1, "count": len(rows), "skills": rows}, indent=2))
    else:
        lines = [
            "# Loop Engineer — Skill List",
            "",
            f"Total skills: **{len(rows)}**",
            "",
            "| Skill | Class | Capability | Activation paths |",
            "|---|---|---|---|",
        ]
        for row in rows:
            paths = ", ".join(row["activation_paths"]) if row["activation_paths"] else "—"
            lines.append(f"| `{row['skill']}` | {row['class']} | {row['capability']} | {paths} |")
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())