#!/usr/bin/env python3
"""Profile what a Claude Code session cost in tokens, from its transcript.

    python scripts/token_profile.py <session.jsonl> [more.jsonl ...] [--json] [--out profile.json]
    python scripts/token_profile.py --compare before.json after.json

Every model request re-reads the whole conversation, so the cost of a run is roughly requests x context.
For each session this reports, for the main thread, its subagents and the two together: requests, total and
peak `cache_read_input_tokens`, `cache_creation_input_tokens`, `output_tokens`, peak context (everything one
request sent) and the first request's context. The same numbers are split by chain stage where the transcript
shows it, and the largest tool results are listed.

How it counts:
- One request is one `requestId` (the message id when a line has none), however many transcript lines its
  content is split over, and however many of the given files repeat it. Its usage is the largest value seen.
- Subagent transcripts are read from `<session>/subagents/*.jsonl` beside the session file.
- Stages: a `loop verify stage <stage>` call ends that stage, so the requests since the previous one belong
  to it; a request that closes two is `diagnose+test`. Requests up to the first `loop session-start` are `start`; after the last stage, `closeout`. A
  subagent whose agent type or description names a stage counts there, any other in the stage that was open
  when it ran. With no stage calls everything is `session`.
- Tool result size is characters; an image or other non-text block counts as 0.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

STAGES = ("implement", "diagnose", "test", "review", "security", "deploy-prep", "deploy")
STAGE_CALL = re.compile(r"\bverify\s+stage\s+([a-z][a-z-]*)")
START_CALL = re.compile(r"\bsession-start\b")
SUMS = ("requests", "cache_read_input_tokens", "cache_creation_input_tokens", "input_tokens", "output_tokens")
TOP = 10


def read_lines(path: Path) -> list[dict]:
    """The transcript's JSON lines; a torn or foreign line is skipped."""
    out = []
    with path.open(encoding="utf-8", errors="replace") as handle:
        for line in handle:
            try:
                data = json.loads(line)
            except ValueError:
                continue
            if isinstance(data, dict):
                out.append(data)
    return out


def _blocks(entry: dict) -> list[dict]:
    content = (entry.get("message") or {}).get("content")
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _result_size(content: object) -> int:
    if isinstance(content, str):
        return len(content)
    if isinstance(content, list):
        return sum(len(b.get("text") or "") for b in content if isinstance(b, dict))
    return 0


def _label(name: str, args: object) -> str:
    """The tool and the start of its main argument, with the home folder shortened."""
    args = args if isinstance(args, dict) else {}
    main = next((str(args[k]) for k in ("command", "file_path", "path", "pattern", "skill", "description", "url")
                 if args.get(k)), "")
    text = " ".join(main.split())
    for home in {str(Path.home()), Path.home().as_posix()}:
        text = text.replace(home, "~")
    return f"{name}: {text[:100]}" if text else name


def parse(lines: list[dict]) -> tuple[dict[str, dict], list[dict]]:
    """(requests by id in order, tool results) of one transcript file."""
    requests: dict[str, dict] = {}
    tools: dict[str, str] = {}
    results: list[dict] = []
    for entry in lines:
        message = entry.get("message") or {}
        if entry.get("type") == "assistant" and isinstance(message.get("usage"), dict):
            key = str(entry.get("requestId") or message.get("id") or entry.get("uuid") or "")
            if not key or message.get("model") == "<synthetic>":
                continue
            item = requests.setdefault(key, {"at": str(entry.get("timestamp") or ""), "calls": [],
                                             **{k: 0 for k in SUMS}, "requests": 1})
            for field in SUMS[1:]:
                value = message["usage"].get(field)
                item[field] = max(item[field], value if isinstance(value, int) else 0)
            for block in _blocks(entry):
                if block.get("type") == "tool_use":
                    tools[str(block.get("id"))] = _label(str(block.get("name")), block.get("input"))
                    item["calls"].append(json.dumps(block.get("input"), ensure_ascii=False))
        elif entry.get("type") == "user":
            for block in _blocks(entry):
                if block.get("type") == "tool_result":
                    results.append({"tool": tools.get(str(block.get("tool_use_id")), "unknown"),
                                    "chars": _result_size(block.get("content"))})
    return requests, results


def totals(requests: list[dict]) -> dict:
    context = [r["cache_read_input_tokens"] + r["cache_creation_input_tokens"] + r["input_tokens"] for r in requests]
    return {
        **{key: sum(r[key] for r in requests) for key in SUMS},
        "peak_cache_read_input_tokens": max((r["cache_read_input_tokens"] for r in requests), default=0),
        "peak_context_tokens": max(context, default=0),
        "first_context_tokens": context[0] if context else 0,
        "context_growth_tokens": max(context) - context[0] if context else 0,
    }


def split_stages(requests: list[dict]) -> list[tuple[str, str]]:
    """(stage, time it was first worked on) per request of the main thread, in order."""
    labels: list[str] = []
    open_from = 0
    seen_stage = False
    for index, request in enumerate(requests):
        text = "\n".join(request["calls"])
        stages = list(dict.fromkeys(STAGE_CALL.findall(text)))
        if stages:
            labels[open_from:] = ["+".join(stages)] * (index + 1 - open_from)
            open_from, seen_stage = index + 1, True
        elif not seen_stage and open_from == 0 and START_CALL.search(text):
            labels[open_from:] = ["start"] * (index + 1)
            open_from = index + 1
        else:
            labels.append("")
    tail = "closeout" if seen_stage else "session"
    return [(label or tail, request["at"]) for label, request in zip(labels, requests)]


def _named_stage(meta: dict) -> str:
    agent = str(meta.get("agentType") or "").rsplit(":", 1)[-1]
    words = re.findall(r"[a-z]+(?:-[a-z]+)*", str(meta.get("description") or "").lower())
    return next((s for s in STAGES if agent in (s, f"stage-{s}")), next((w for w in words if w in STAGES), ""))


def profile(path: Path, seen: set[str] | None = None) -> dict:
    """One session: main thread, subagents, both, by stage, and the largest tool results."""
    seen = set() if seen is None else seen

    def fresh(requests: dict[str, dict]) -> list[dict]:
        out = [r for key, r in requests.items() if key not in seen]
        seen.update(requests)
        return out

    parsed, results = parse(read_lines(path))
    main = fresh(parsed)
    for item in results:
        item["thread"] = "main"
    timeline = split_stages(main)
    stages: dict[str, dict[str, list[dict]]] = {}
    for (stage, _), request in zip(timeline, main):
        stages.setdefault(stage, {"main": [], "subagents": []})["main"].append(request)

    subagents: list[dict] = []
    folder = path.with_suffix("") / "subagents"
    for file in sorted(folder.glob("*.jsonl")) if folder.is_dir() else []:
        try:
            meta = json.loads(file.with_suffix(".meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            meta = {}
        child, child_results = parse(read_lines(file))
        requests = fresh(child)
        if not requests:
            continue
        kind = str(meta.get("agentType") or "subagent")
        results += [{**r, "thread": kind} for r in child_results]
        began = requests[0]["at"]
        stage = _named_stage(meta) or next((s for s, at in reversed(timeline) if at <= began), "session")
        stages.setdefault(stage, {"main": [], "subagents": []})["subagents"] += requests
        subagents.append({"agent": kind, "stage": stage, "requests": requests})

    children = [r for item in subagents for r in item["requests"]]
    return {
        "session": path.stem,
        "main": totals(main),
        "subagents": totals(children),
        "all": totals(main + children),
        "subagent_runs": [{"agent": i["agent"], "stage": i["stage"], **totals(i["requests"])} for i in subagents],
        "stages": {name: {"main": totals(v["main"]), "subagents": totals(v["subagents"])} for name, v in stages.items()},
        "largest_tool_results": sorted(results, key=lambda r: -r["chars"])[:TOP],
    }


def render(session: dict) -> str:
    lines = [f"Session {session['session']}", "",
             "| thread / stage | requests | cache read | peak cache read | peak context | cache write | output |",
             "|---|---:|---:|---:|---:|---:|---:|"]

    def row(name: str, t: dict) -> None:
        lines.append(f"| {name} | {t['requests']:,} | {t['cache_read_input_tokens']:,} | "
                     f"{t['peak_cache_read_input_tokens']:,} | {t['peak_context_tokens']:,} | "
                     f"{t['cache_creation_input_tokens']:,} | {t['output_tokens']:,} |")

    for name in ("main", "subagents", "all"):
        row(name, session[name])
    for stage, parts in session["stages"].items():
        for thread in ("main", "subagents"):
            if parts[thread]["requests"]:
                row(f"{stage} ({thread})", parts[thread])
    lines += ["", "Largest tool results (characters):"]
    lines += [f"- {r['chars']:,} [{r['thread']}] {r['tool']}" for r in session["largest_tool_results"]]
    return "\n".join(lines)


COMPARED = (
    ("main thread: peak context per request", "main", "peak_context_tokens"),
    ("main thread: requests", "main", "requests"),
    ("main thread: context at the first request", "main", "first_context_tokens"),
    ("main thread: context added by the chain", "main", "context_growth_tokens"),
    ("main thread: cache read", "main", "cache_read_input_tokens"),
    ("whole chain: cache read", "all", "cache_read_input_tokens"),
    ("whole chain: cache write", "all", "cache_creation_input_tokens"),
    ("whole chain: output", "all", "output_tokens"),
    ("whole chain: requests", "all", "requests"),
)


def compare(before: dict, after: dict) -> str:
    """A before/after table; several sessions in a profile are averaged, with their range beside the mean."""
    def values(data: dict, thread: str, key: str) -> list[int]:
        return [s[thread][key] for s in data["sessions"]] or [0]

    def cell(found: list[int]) -> str:
        mean = f"{sum(found) / len(found):,.0f}"
        return f"{mean} ({min(found):,}-{max(found):,})" if len(found) > 1 else mean

    lines = [f"| measure (mean of {len(before['sessions'])} / {len(after['sessions'])} runs) | before | after | change |",
             "|---|---:|---:|---:|"]
    for name, thread, key in COMPARED:
        was, now = values(before, thread, key), values(after, thread, key)
        old, new = sum(was) / len(was), sum(now) / len(now)
        change = f"{(new - old) / old * 100:+.0f}%" if old else "n/a"
        lines.append(f"| {name} | {cell(was)} | {cell(now)} | {change} |")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("transcripts", nargs="*", type=Path)
    parser.add_argument("--json", action="store_true", help="Print the profile as JSON.")
    parser.add_argument("--out", type=Path, help="Also write the JSON profile here.")
    parser.add_argument("--compare", nargs=2, type=Path, metavar=("BEFORE", "AFTER"), help="Compare two saved profiles.")
    args = parser.parse_args(argv)
    if args.compare:
        before, after = (json.loads(p.read_text(encoding="utf-8")) for p in args.compare)
        print(compare(before, after))
        return 0
    missing = [str(p) for p in args.transcripts if not p.is_file()]
    if missing or not args.transcripts:
        print(f"no such transcript: {', '.join(missing)}" if missing else "name at least one transcript", file=sys.stderr)
        return 2
    seen: set[str] = set()
    data = {"version": 1, "sessions": [profile(p, seen) for p in args.transcripts]}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(data, indent=1) if args.json else "\n\n".join(render(s) for s in data["sessions"]))
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    raise SystemExit(main())
