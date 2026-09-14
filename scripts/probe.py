#!/usr/bin/env python3
"""Which lines of the context files agents actually use - measured from the trace.

A context file pays when it prevents search and costs when it only adds reading
(`docs/CONTEXT_FILE_STANDARD.md`). Tuning a guidance file against probe tasks raised
SWE-bench Verified from 25.5% to 33.0%, entirely through coverage - agents found the
right files (arXiv:2606.20512). The one context-file effect the ETH study measured was
naming a non-obvious tool (arXiv:2602.11988).

This reads `.loop/trace.jsonl` (written by the post-tool hook and by `loop chain-eval`
runs) and the workspace's context files, then reports:

- **unused lines** - instructions whose commands, paths or identifiers no traced tool
  call ever touched: candidates to delete, or to reword so they are found;
- **hot directories** - folders agents read three or more distinct files from: candidates
  for one line in `CONTEXT.md` saying what lives there.

It reports; it never edits a context file.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

CONTEXT_FILES = ("AGENTS.md", "CONTEXT.md", "CLAUDE.md", "memories/MEMORY.md")
TOKEN = re.compile(r"`([^`\n]{3,80})`")
READ_TOOLS = ("read", "grep", "glob", "search", "find", "ls", "view")
MIN_SPANS = 20


def instructions(path: Path) -> list[dict]:
    rows = []
    if not path.is_file():
        return rows
    for number, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        tokens = [t.strip() for t in TOKEN.findall(stripped)]
        tokens = [t for t in tokens if len(t) >= 3 and not t.startswith("<")]
        if tokens:
            rows.append({"line": number, "text": stripped[:120], "tokens": tokens})
    return rows


def _corpus(spans: list[dict]) -> str:
    parts = []
    for span in spans:
        attrs = span.get("attributes", {})
        parts.append(str(attrs.get("loop.command", "")))
        parts.append(str(attrs.get("loop.file_path", "")).replace("\\", "/"))
    return "\n".join(parts).lower()


def _used(token: str, corpus: str) -> bool:
    low = token.lower().replace("\\", "/")
    if low in corpus:
        return True
    head = low.split()[0] if " " in low else low
    return len(head) >= 4 and head in corpus


def report(workspace: Path) -> dict:
    import trace_log

    spans = trace_log.read(workspace)
    corpus = _corpus(spans)
    unused, used = [], 0
    for rel in CONTEXT_FILES:
        for row in instructions(workspace / rel):
            if any(_used(token, corpus) for token in row["tokens"]):
                used += 1
            else:
                unused.append({"file": rel, **row})
    reads: dict[str, set[str]] = {}
    for span in spans:
        attrs = span.get("attributes", {})
        tool = str(attrs.get("gen_ai.tool.name", "")).lower()
        target = str(attrs.get("loop.file_path", "")).replace("\\", "/")
        if target and any(word in tool for word in READ_TOOLS):
            reads.setdefault(target.rsplit("/", 1)[0] if "/" in target else ".", set()).add(target)
    context_text = "\n".join(
        (workspace / rel).read_text(encoding="utf-8", errors="ignore") for rel in CONTEXT_FILES if (workspace / rel).is_file()
    )
    hot = sorted(
        ({"directory": d, "files_read": len(f)} for d, f in reads.items() if len(f) >= 3 and d.split("/")[-1] not in context_text),
        key=lambda item: -item["files_read"],
    )
    return {"spans": len(spans), "enough_trace": len(spans) >= MIN_SPANS, "instructions_used": used,
            "unused": unused, "hot_directories": hot[:10]}


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Context-file usage, measured from the trace.")
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    result = report(resolve_workspace(args.workspace))
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    if not result["enough_trace"]:
        print(f"probe: only {result['spans']} traced tool call(s); need {MIN_SPANS}. Install hooks (`loop hooks install`) or run `loop chain-eval`, then probe again.")
        return 0
    print(f"probe: {result['spans']} traced calls; {result['instructions_used']} instruction line(s) used.")
    for row in result["unused"][:15]:
        print(f"- unused {row['file']}:{row['line']} - {row['text']}")
    for row in result["hot_directories"]:
        print(f"- hot {row['directory']} ({row['files_read']} files read) - add one CONTEXT.md line saying what lives there")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
