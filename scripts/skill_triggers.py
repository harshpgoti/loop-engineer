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
never a model judgement. A hidden skill has no description in front of the model, so its
signals are the only thing that can bring it in: they are written in the words a person
uses for the work ("takes 8 seconds to open"), not only in the field's own terms
("p99"), and `evals/routing/library_cases.json` holds them to it.
"""

from __future__ import annotations

import argparse
from functools import lru_cache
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


_SENTENCE = re.compile(r"(?<=[.!?;])\s+|\n+")
_PLUS = re.compile(r"\s+\+\s+")


def _wordy(char: str) -> bool:
    return char.isalnum() or char in "_-"


def _found(sentence: str, term: str) -> tuple[int, int] | None:
    """Where the term stands in the sentence as words of its own, or None.

    Nothing wordy may touch it, a hyphen included, except a plural ending after it;
    `optimi*` is any word that starts so.
    """
    prefix = term.endswith("*")
    stem = term[:-1] if prefix else term
    start = sentence.find(stem) if stem else -1
    while start != -1:
        end = start + len(stem)
        if start == 0 or not _wordy(sentence[start - 1]):
            if prefix:
                while end < len(sentence) and _wordy(sentence[end]):
                    end += 1
                return start, end
            for tail in ("", "s", "es"):
                stop = end + len(tail)
                if sentence.startswith(tail, end) and (stop >= len(sentence) or not _wordy(sentence[stop])):
                    return start, stop
        start = sentence.find(stem, start + 1)
    return None


@lru_cache(maxsize=None)
def _parts(signal: str) -> tuple[tuple[str, ...], ...]:
    """A signal as its ` + ` parts, each a tuple of `|` alternatives."""
    parts = (tuple(t.strip() for t in part.split("|") if t.strip()) for part in _PLUS.split(signal.lower()))
    return tuple(p for p in parts if p)


def signal_hits(signals: list[str], text: str, unless: list[str] | None = None) -> list[str]:
    """The library signals that hold in the text, each shown as the words that matched.

    A signal is one term, or terms joined by ` + ` (spaces around it) that must all appear in
    one sentence, in any order ("slow + page"); a term may list alternatives with `|`
    ("slow|sluggish + page|screen"). A `+` without spaces is plain text ("n+1").
    `unless` phrases are blanked out first, so a common word in another sense ("the rest of
    the page") cannot fire a signal by itself.
    """
    low = text.lower()
    for phrase in unless or []:
        spot = _found(low, phrase.lower())
        while spot:
            low = low[:spot[0]] + " " * (spot[1] - spot[0]) + low[spot[1]:]
            spot = _found(low, phrase.lower())
    sentences = [s for s in _SENTENCE.split(low) if s.strip()]
    found = set()
    for signal in signals:
        parts = _parts(signal)
        for sentence in sentences if parts else []:
            words = []
            for alternatives in parts:
                spot = next((s for s in (_found(sentence, term) for term in alternatives) if s), None)
                if spot is None:
                    break
                words.append(sentence[spot[0]:spot[1]])
            else:
                found.add(" + ".join(words))
                break
    return sorted(found)


def entry_hits(entry: dict, text: str) -> list[str]:
    """signal_hits for one library entry of the manifest."""
    return signal_hits(list(entry.get("signals") or []), text, list(entry.get("unless") or []))


def signal_problems(library: dict) -> list[str]:
    """A signal nothing can match: an empty term, or capitals (the text is lower-cased first)."""
    problems = []
    for name, entry in sorted(library.items()):
        for signal in [*(entry.get("signals") or []), *(entry.get("unless") or [])]:
            terms = [t for part in _PLUS.split(str(signal)) for t in part.split("|")]
            if not all(t.strip().rstrip("*") for t in terms) or signal != str(signal).lower():
                problems.append(f"{name}: signal '{signal}' has an empty term or a capital letter")
    return problems


HINT_WORD_CAP = 10


def hint_problems(library: dict, cap: int = HINT_WORD_CAP) -> list[str]:
    """A library skill a chain could list with nothing to judge it by: no hint, or one too long to be one."""
    problems = []
    for name, entry in sorted(library.items()):
        words = len(str(entry.get("hint") or "").split())
        if not words:
            problems.append(f"{name}: library skill with no hint - a chain lists it by name alone")
        elif words > cap:
            problems.append(f"{name}: hint is {words} words, over {cap}")
    return problems


def find(query: str, *, limit: int = 5, root: Path = ROOT) -> list[dict]:
    """Rank every skill against a need stated in plain words."""
    data = load(root)
    core = set(data.get("core", []))
    wanted = _words(query)
    results = []
    for name in skill_names(root):
        matched = entry_hits(data.get("library", {}).get(name, {}), query)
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
    from task_context import routing_text

    chunks = [extra or "", routing_text(workspace)]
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
        matched = entry_hits(entry, text)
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


HIDDEN = "disable-model-invocation: true"


def tier_flag_problems(root: Path, core: set[str], library: set[str]) -> list[str]:
    """A plugin host lists each SKILL.md as it is, so the tier has to show in the frontmatter too: a library
    skill stays typable and `loop skills find` returns it, but its description costs no context."""
    from skill_meta import frontmatter

    hidden = {n for n in core | library
              if HIDDEN in frontmatter(root / "skills" / n / "SKILL.md").splitlines()}
    return ([f"{n}: library skill without `{HIDDEN}` in its frontmatter" for n in sorted(library - hidden)]
            + [f"{n}: core skill hidden by `{HIDDEN}`" for n in sorted(core & hidden)])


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
    problems += signal_problems(data.get("library", {}))
    problems += hint_problems({n: e for n, e in data.get("library", {}).items() if n in names})
    problems += tier_flag_problems(root, core & names, library & names)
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
