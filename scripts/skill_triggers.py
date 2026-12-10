#!/usr/bin/env python3
"""Which skills sit in every session's context, and when the rest are loaded.

Every installed skill router puts its `description` in front of the model on every
session, in every harness that lists skills. At 128 skills that was ~3,300 words of
routing text before any work began - and the size of the menu is itself a failure
mode. Gains from skills halve past three per task, and heavyweight skills made 13 of
87 tasks worse (SkillsBench, arXiv:2602.12670). With same-capability siblings in a
library, retrievers surface the wrong sibling 35-37% of the time at rank 3
(arXiv:2606.10388).

No skill is removed. `manifests/skill_triggers.json` splits them in two:

- **core** - installed with a full description in every harness: the entry points and
  the skills most runs need.
- **library** - everything else, loaded when something names it: a phase file, the
  session manifest (which matches each library skill's `signals` against the user's
  words and the active task), or `loop skills find "<need>"`. How a library router is
  installed depends on what the harness supports - `library_mode` in
  `harnesses/<name>.json`.

Matching is deterministic (`AGENTS.md` #4): word-boundary signal hits and word overlap,
never a model judgement.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "manifests/skill_triggers.json"
MAX_MANIFEST_PICKS = 4
DESCRIPTION_WORD_CAP = 25

STOP = {
    "the", "and", "for", "with", "this", "that", "when", "use", "from", "into", "what",
    "how", "run", "need", "want", "our", "are", "not", "can", "its", "one", "all", "any",
    "user", "skill", "skills", "loop", "invoke", "types", "asks", "workflow", "before",
    "after", "each", "every", "then", "than", "your", "you", "make", "like", "does",
}


def load(root: Path = ROOT) -> dict:
    path = root / MANIFEST
    if not path.is_file():
        return {"version": 1, "core": [], "library": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def skill_names(root: Path = ROOT) -> list[str]:
    return sorted(p.parent.name for p in (root / "skills").glob("*/SKILL.md"))


def core_names(root: Path = ROOT) -> set[str]:
    return set(load(root).get("core", []))


def tier(name: str, root: Path = ROOT) -> str:
    return "core" if name in core_names(root) else "library"


def _description(root: Path, name: str) -> str:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from skill_meta import field

    return field(root / "skills" / name / "SKILL.md", "description")


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9][a-z0-9-]{2,}", text.lower())} - STOP


def hits(signals: list[str], text: str) -> list[str]:
    low = text.lower()
    return sorted({s for s in signals if re.search(rf"(?<![\w-]){re.escape(s.lower())}(?![\w-])", low)})


def find(query: str, *, limit: int = 5, root: Path = ROOT) -> list[dict]:
    """Rank every skill against a need stated in plain words."""
    data = load(root)
    core = set(data.get("core", []))
    wanted = _words(query)
    results = []
    for name in skill_names(root):
        signals = data.get("library", {}).get(name, {}).get("signals", [])
        matched = hits(signals, query)
        desc = _description(root, name)
        overlap = wanted & _words(f"{desc} {name.replace('-', ' ')}")
        score = 3 * len(matched) + len(overlap) + (5 if re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", query.lower()) else 0)
        if score:
            results.append({
                "name": name,
                "tier": "core" if name in core else "library",
                "score": score,
                "matched": matched or sorted(overlap),
                "path": f"skills/{name}/SKILL.md",
                "description": desc,
            })
    results.sort(key=lambda r: (-r["score"], r["name"]))
    return results[:limit]


def _workspace_text(workspace: Path, extra: str) -> str:
    chunks = [extra or ""]
    build = workspace / "plan" / "BUILD_CONTEXT.md"
    if build.is_file():
        text = build.read_text(encoding="utf-8", errors="ignore")
        # The active task only - the constraints block below it quotes every blocking
        # doubt, and matching on those would load skills for other work.
        chunks.append(text.split("## Constraints", 1)[0][:6000])
    try:
        from feature_paths import read_active_feature

        feature = read_active_feature(workspace)
        if feature:
            chunks.append(str(feature.get("title", "")))
    except Exception as _degraded_exc:  # noqa: BLE001 - no feature model is a normal workspace
        _degraded_note("skill_triggers._workspace_text", _degraded_exc)
        pass
    return "\n".join(chunks)


def match_workspace(workspace: Path, *, extra: str = "", root: Path = ROOT) -> list[tuple[str, list[str]]]:
    """Library skills whose signals appear in the user's words or the active task."""
    data = load(root)
    text = _workspace_text(workspace, extra)
    if not text.strip():
        return []
    picks = []
    for name, entry in sorted(data.get("library", {}).items()):
        matched = hits(entry.get("signals", []), text)
        if matched:
            picks.append((name, matched))
    picks.sort(key=lambda p: (-len(p[1]), p[0]))
    return picks[:MAX_MANIFEST_PICKS]


def manifest_block(picks: list[tuple[str, list[str]]]) -> list[str]:
    if not picks:
        return []
    lines = ["", "## Library skills matched (read `skills/<name>/SKILL.md` when the work reaches it)", ""]
    for name, matched in picks:
        lines.append(f"- `{name}` - matched: {', '.join(matched)}")
    lines.append('- Anything else: `loop skills find "<need>"`.')
    return lines


def description_problems(root: Path = ROOT, cap: int = DESCRIPTION_WORD_CAP) -> list[tuple[str, int]]:
    """Skills whose frontmatter description is over the cap - paid on every listing."""
    out = []
    for name in skill_names(root):
        words = len(_description(root, name).split())
        if words > cap:
            out.append((name, words))
    return out


def check(root: Path = ROOT) -> list[str]:
    data = load(root)
    names = set(skill_names(root))
    core = set(data.get("core", []))
    library = set(data.get("library", {}))
    problems = [f"{n}: listed as both core and library" for n in sorted(core & library)]
    problems += [f"{n}: no skills/{n}/SKILL.md" for n in sorted((core | library) - names)]
    problems += [f"{n}: not assigned a tier in {MANIFEST}" for n in sorted(names - core - library)]
    problems += [
        f"{n}: library skill with no signals - nothing can match it"
        for n in sorted(library & names)
        if not data["library"][n].get("signals")
    ]
    # The work-chain recipes name skills as well. A stage listing a skill that is gone
    # is the same failure as an untiered one - routed to, and nothing loads - so the
    # chains.json coverage rule runs in the same gate. Roots without the file skip it.
    if (root / "manifests" / "chains.json").is_file():
        try:
            from chain_router import check as check_chains

            problems += check_chains(root)
        except Exception as exc:  # noqa: BLE001 - a check that cannot run is a failed check
            problems.append(f"manifests/chains.json: coverage check did not run ({type(exc).__name__}: {exc})")
    return problems


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Skill tiers: find a skill, match a workspace, check the index.")
    parser.add_argument("--workspace", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("find", help="Rank skills against a need stated in plain words.")
    f.add_argument("query", nargs="+")
    f.add_argument("--limit", type=int, default=5)
    f.add_argument("--json", action="store_true")
    m = sub.add_parser("match", help="Library skills the current workspace and text would load.")
    m.add_argument("--text", default="")
    sub.add_parser("check", help="Every skill has a tier; every library skill has signals.")
    t = sub.add_parser("tier", help="core or library.")
    t.add_argument("name")
    args = parser.parse_args(argv)

    if args.cmd == "find":
        results = find(" ".join(args.query), limit=args.limit)
        if args.json:
            print(json.dumps(results, indent=2))
        elif not results:
            print("No skill matches. `loop skill-list` shows every skill.")
        else:
            for r in results:
                print(f"{r['name']}\t{r['tier']}\t{r['path']}\t{', '.join(r['matched'])}")
        return 0
    if args.cmd == "match":
        for name, matched in match_workspace(resolve_workspace(args.workspace), extra=args.text):
            print(f"{name}\t{', '.join(matched)}")
        return 0
    if args.cmd == "tier":
        print(tier(args.name))
        return 0
    problems = check()
    for problem in problems:
        print(problem)
    over = description_problems()
    for name, words in over:
        print(f"{name}: description is {words} words (cap {DESCRIPTION_WORD_CAP})")
    if not problems and not over:
        print("Skill tiers OK.")
    return 1 if problems or over else 0


if __name__ == "__main__":
    raise SystemExit(main())
