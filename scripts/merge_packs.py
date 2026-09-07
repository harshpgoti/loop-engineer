#!/usr/bin/env python3
"""Fold a step or feature pack into one document.

A step pack is seven files - overview, prd, architecture, data-model, integrations,
risks, acceptance - and a feature pack is six. On the workspace this was built
against that is 152 files holding 695KB, and two measurements say the split is not
earning it:

- **Every file repeats the pack's identity.** Each carries its own `# Title` and an
  `**Updated:**` stamp. What it does *not* repeat is the rest of its preamble - that
  is per-file content (`acceptance` names the gate, `architecture` names the ADRs),
  and an earlier version of this script discarded all but the longest, losing 130
  paragraphs. Preambles now open their own section.
- **They are read together.** The files cite each other 94 times, and the shape is
  `overview -> ` every one of its six siblings. The overview is an index telling a
  reader to open the rest.

Splitting pays when a reader wants one part. Here the parts point at each other, so
the split adds a header and a routing decision per file and returns nothing. Merged,
the siblings become `##` sections in one document and the cross-references become
anchors in the file already open.

Nothing is summarized: every section arrives whole, in pack order, under the heading
it had, preamble included. Only the `**Updated:**` stamp is lifted to the top, because
that is the one thing every file in a pack really did repeat.

    python scripts/merge_packs.py --workspace <ws> --dry-run
    python scripts/merge_packs.py --workspace <ws> --apply
"""

from __future__ import annotations

import argparse
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

# Pack order is reading order: what it is, what it must do, how it is built, then the
# things you check before calling it done.
STEP_ORDER = ("overview", "prd", "architecture", "data-model", "integrations", "agents", "risks", "acceptance")
FEATURE_ORDER = ("spec", "clarifications", "feature-plan", "tasks", "research", "spec-checklist")

SECTION_TITLE = {
    "overview": "Overview",
    "prd": "Requirements",
    "architecture": "Architecture",
    "data-model": "Data model",
    "integrations": "Integrations",
    "agents": "Agents",
    "risks": "Risks",
    "acceptance": "Acceptance",
    "spec": "Spec",
    "clarifications": "Clarifications",
    "feature-plan": "Plan",
    "tasks": "Tasks",
    "research": "Research",
    "spec-checklist": "Spec checklist",
}

BACKUP_DIR = ".loop/backups/packs"

_H1 = re.compile(r"(?m)^#\s+(?P<title>.+?)\s*$")
_UPDATED = re.compile(r"\*\*Updated:\*\*\s*[0-9-]+")
_FIRST_H2 = re.compile(r"(?m)^##\s")


def _split_head(text: str) -> tuple[str, str, str]:
    """(h1 title, metadata block, body-from-first-##).

    The preamble is everything between the title and the first `##`. It is per-file
    content, not a shared header - only the `**Updated:**` stamp inside it repeats.
    """
    title = ""
    m = _H1.search(text)
    start = 0
    if m:
        title = m.group("title").strip()
        start = m.end()
    body_at = _FIRST_H2.search(text, start)
    if body_at:
        return title, text[start : body_at.start()].strip(), text[body_at.start() :]
    return title, text[start:].strip(), ""


def _demote(body: str) -> str:
    """Push every heading one level down so pack sections nest under one `##`."""
    return re.sub(r"(?m)^(#{2,5})(\s)", lambda m: "#" * (len(m.group(1)) + 1) + m.group(2), body)


def merge_pack(folder: Path, order: tuple[str, ...]) -> tuple[str, list[str]] | None:
    """The merged document and the file stems it consumed, or None if nothing to do."""
    present = [(name, folder / f"{name}.md") for name in order]
    present = [(name, p) for name, p in present if p.is_file()]
    extra = sorted(
        p for p in folder.glob("*.md")
        if p.stem not in order and p.name != f"{folder.name}.md"
    )
    if len(present) + len(extra) < 2:
        return None

    titles, stamps, sections, used = [], [], [], []
    for name, path in present + [(p.stem, p) for p in extra]:
        text = path.read_text(encoding="utf-8", errors="ignore")
        title, preamble, body = _split_head(text)
        titles.append(title)
        # The preamble is this file's lead paragraph, not a copy of a shared header:
        # `acceptance` names the gate, `architecture` names the ADRs, `data-model`
        # says what step 01 owns. Only the `**Updated:**` stamp is genuinely common.
        # An earlier version kept the longest preamble and dropped the rest, which
        # lost 130 paragraphs. Each one now opens its own section.
        stamp = _UPDATED.search(preamble)
        if stamp:
            stamps.append(stamp.group(0))
            preamble = _UPDATED.sub("", preamble).lstrip(" ·-—\n").strip()
        heading = SECTION_TITLE.get(name, name.replace("-", " ").capitalize())
        parts = [x for x in (preamble, _demote(body).strip()) if x]
        sections.append(f"## {heading}\n\n" + "\n\n".join(parts) + "\n")
        used.append(name)

    meta = max(stamps, key=len) if stamps else ""
    # The pack title, minus the per-file qualifier ("Overview - Step 02: X" -> "Step 02: X")
    lead = titles[0] if titles else folder.name
    lead = re.sub(r"^[A-Za-z ]+[-—]\s*", "", lead).strip() or folder.name

    doc = [f"# {lead}", ""]
    if meta:
        doc += [meta, ""]
    doc += [
        f"_Pack merged into one document: {', '.join(used)}. "
        "Sections below are the former files, whole and in order._",
        "",
    ]
    doc += sections
    return "\n".join(doc).rstrip() + "\n", used


def find_packs(workspace: Path) -> list[tuple[Path, tuple[str, ...]]]:
    packs = []
    for parent, order in (("steps", STEP_ORDER), ("features", FEATURE_ORDER)):
        for folder in sorted(workspace.glob(f"plan/**/{parent}/[0-9]*")):
            if folder.is_dir():
                packs.append((folder, order))
    return packs


def merge_all(workspace: Path, *, apply: bool = True) -> list[dict]:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    results = []
    for folder, order in find_packs(workspace):
        merged = merge_pack(folder, order)
        if not merged:
            continue
        doc, used = merged
        target = folder.parent / f"{folder.name}.md"
        before = sum(p.stat().st_size for p in folder.glob("*.md"))
        results.append({
            "pack": str(folder.relative_to(workspace)).replace("\\", "/"),
            "target": str(target.relative_to(workspace)).replace("\\", "/"),
            "files": len(list(folder.glob("*.md"))),
            "before": before,
            "after": len(doc),
            "sections": used,
        })
        if not apply:
            continue
        dest = workspace / BACKUP_DIR / stamp / folder.relative_to(workspace)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(folder, dest, dirs_exist_ok=True)
        target.write_text(doc, encoding="utf-8")
        shutil.rmtree(folder)
    return results


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Fold step and feature packs into one document each.")
    parser.add_argument("--workspace")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    workspace = resolve_workspace(args.workspace)
    results = merge_all(workspace, apply=args.apply and not args.dry_run)
    if not results:
        print("no packs to merge")
        return 0
    files = sum(r["files"] for r in results)
    before = sum(r["before"] for r in results)
    after = sum(r["after"] for r in results)
    for r in results:
        print(f"  {r['files']:>2} files -> {r['target']}  ({r['before']:,} -> {r['after']:,} B)")
    print(
        f"\n{len(results)} pack(s): {files} files -> {len(results)} "
        f"({files - len(results)} fewer), {before:,} -> {after:,} B "
        f"({before - after:,} saved)" + ("" if args.apply and not args.dry_run else "  (dry run)")
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
