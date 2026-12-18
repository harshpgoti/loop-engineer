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
import os
import re
import tempfile
from pathlib import Path

from workspace_gc import archive_originals
from workspace_gc import local_path as _local

# Pack order is reading order: what it is, what it must do, how it is built, then the
# things you check before calling it done.
STEP_ORDER = ("overview", "prd", "architecture", "data-model", "integrations", "agents", "risks", "acceptance")
FEATURE_ORDER = ("spec", "clarifications", "feature-plan", "tasks", "research", "spec-checklist")

# `plan/products/<slug>/` carries the same seven aspects as a step, plus a few the
# scope owns outright. It measured the same way too - 47 files, 58 sibling
# cross-references, and `overview -> ` every one of them.
#
# This one is an allowlist rather than "every .md in the folder", because a scope root
# also holds state that must not be folded in: `TASKS.yml` and `GATES.yml` are
# machine-parsed, and `HANDOFF.md`, `DOUBTS.md` and `CURRENT_STATE.md` are ledgers
# with their own ceilings and writers.
SCOPE_ORDER = (
    "overview", "prd", "architecture", "data-model", "integrations",
    "agents", "authz", "constraints", "council", "legal-process", "risks", "acceptance",
)

# The merged scope document keeps the overview's filename: it was already the index
# pointing at every sibling, so every existing `overview.md` reference still resolves.
SCOPE_TARGET = "overview.md"
SCOPE_STATE = {"TASKS.yml", "TASKS_ARCHIVE.yml", "GATES.yml", "HANDOFF.md", "DOUBTS.md", "DECISIONS.md",
               "EVIDENCE_LOG.md", "CURRENT_STATE.md", "scope.json", "features", "steps"}

SECTION_TITLE = {
    "authz": "Authorization",
    "constraints": "Constraints",
    "council": "Council",
    "legal-process": "Legal process",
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

_H1 = re.compile(r"(?m)^#[ \t]+(?P<title>.+?)[ \t]*$")
_UPDATED = re.compile(r"(?m)^\*\*Updated:\*\*[ \t]*\d{4}-\d{2}-\d{2}[ \t]*$")
_FIRST_H2 = re.compile(r"(?m)^##\s")


def _split_head(text: str) -> tuple[str, str, str]:
    """(h1 title, metadata block, body-from-first-##).

    The preamble is everything between the title and the first `##`. It is per-file
    content, not a shared header - only the `**Updated:**` stamp inside it repeats.
    """
    title = ""
    # A title can replace only the first line. Anything before a later heading
    # (for example YAML frontmatter or an approval constraint) stays intact.
    text = text.lstrip("\n")
    m = _H1.match(text)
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
    # A folder holding one file is still a folder too many: `steps/03-x/overview.md`
    # is a directory, a routing decision and a 499 B file to reach one paragraph.
    # Flattening it to `steps/03-x.md` costs nothing and removes a level.
    if len(present) + len(extra) < 1:
        return None

    return _render_pack(folder, present + [(p.stem, p) for p in extra], "Pack")


def _render_pack(folder: Path, files: list[tuple[str, Path]], label: str) -> tuple[str, list[str]]:
    """Lift only a shared date and headings already carried by the merged document."""
    records = [(name, *_split_head(path.read_text(encoding="utf-8"))) for name, path in files]
    lead = records[0][1] or folder.name
    stamps = {match.group() if (match := _UPDATED.search(preamble)) else "" for _, _, preamble, _ in records}
    stamp = stamps.pop() if len(stamps) == 1 else ""
    sections, used = [], []
    for name, title, preamble, body in records:
        if stamp:
            preamble = _UPDATED.sub("", preamble, count=1).strip()
        heading = SECTION_TITLE.get(name, name.replace("-", " ").capitalize())
        repeated = {lead.casefold(), heading.casefold(), name}
        subtitle = f"### {title}" if title and title.casefold() not in repeated else ""
        parts = [x for x in (subtitle, preamble, _demote(body).strip()) if x]
        sections.append(f"## {heading}\n\n" + "\n\n".join(parts) + "\n")
        used.append(name)

    doc = [f"# {lead}", ""]
    if stamp:
        doc += [stamp, ""]
    doc += [
        (f"_{label} merged into one document: {', '.join(used)}. "
         "Sections below are the former files, whole and in order._"),
        "",
    ]
    doc += sections
    return "\n".join(doc).rstrip() + "\n", used


def find_packs(workspace: Path) -> list[tuple[Path, tuple[str, ...]]]:
    """Only direct plan and scope packs, never archives or arbitrary nested trees."""
    from feature_paths import active_feature_meta_path, read_active_feature

    pointer = active_feature_meta_path(workspace)
    active = read_active_feature(workspace) if _local(workspace, pointer) else None
    packs = []
    plan = workspace / "plan"
    roots = [plan, *sorted((plan / "products").glob("*"))]
    for root in roots:
        if not _local(workspace, root) or not root.is_dir():
            continue
        for parent, order in (("steps", STEP_ORDER), ("features", FEATURE_ORDER)):
            if not _local(workspace, root / parent):
                continue
            for folder in sorted((root / parent).glob("[0-9]*")):
                if not _local(workspace, folder) or not folder.is_dir():
                    continue
                # An unreadable pointer leaves the active feature unknown.
                if (parent == "features" and pointer.exists()
                        and (not active or folder.resolve() == Path(active["abs_path"]).resolve())):
                    continue
                packs.append((folder, order))
    return packs


def find_scope_packs(workspace: Path) -> list[Path]:
    """Scope roots holding two or more aspect files."""
    out = []
    for folder in sorted((workspace / "plan" / "products").glob("*")):
        if not _local(workspace, folder) or not folder.is_dir():
            continue
        if sum(1 for n in SCOPE_ORDER if (folder / f"{n}.md").is_file()) >= 2:
            out.append(folder)
    return out


def merge_scope(folder: Path) -> tuple[str, list[str]] | None:
    """Fold a scope root's aspect files into one document.

    Only the allowlist moves. Everything else in the folder - state files, the
    `features/` and `steps/` trees, `scope.json` - is untouched.
    """
    present = [(n, folder / f"{n}.md") for n in SCOPE_ORDER if (folder / f"{n}.md").is_file()]
    if len(present) < 2:
        return None

    return _render_pack(folder, present, "Scope pack")


# A scope root also carried `step_<NN>_<slug>.md` next to `steps/<NN>-<slug>.md`: a
# 315 B file whose whole job was to name the pack and point at it - and the paths it
# pointed at went stale the moment the packs merged. It is the routing hop with no
# payload that arXiv:2607.17598 measures as costing accuracy outright.
#
# It is not empty, though. Checked sentence by sentence, *none* of a stub's text
# appears in its target: the `**Type:** / **Status:**` line and the one-paragraph
# framing exist only here. So a stub is folded into the head of the document it
# points at, never dropped - and when it points at nothing, it *is* the step and
# moves into `steps/` under the canonical name.
_STUB = re.compile(r"step_0*(?P<num>\d+)_(?P<slug>.+)\.md$")
FOLD_MARK = "<!-- loop:folded-brief -->"


def _target_for(stub: Path) -> Path:
    m = _STUB.search(stub.name)
    return stub.parent / "steps" / f"{int(m.group('num')):02d}-{m.group('slug')}.md"


def _lead_insert(doc: str, brief: str) -> str:
    """Put the brief just above the body, under the title and stamp."""
    if FOLD_MARK in doc:
        return doc
    block = FOLD_MARK + "\n" + brief.strip() + "\n"
    at = re.search(r"(?m)^(?:_Pack merged|##\s)", doc)
    if not at:
        return doc.rstrip() + "\n\n" + block
    return doc[: at.start()] + block + "\n" + doc[at.start():]


def fold_step_stubs(workspace: Path, *, apply: bool = True) -> list[dict]:
    """Fold each scope-root step stub into the step document it names."""
    out = []
    for stub in sorted(workspace.glob("plan/products/*/step_*.md")):
        if not _STUB.search(stub.name):
            continue
        target = _target_for(stub)
        if not _local(workspace, stub) or not _local(workspace, target) or not stub.is_file():
            continue
        if target.is_file() and FOLD_MARK in target.read_text(encoding="utf-8"):
            continue
        text = stub.read_text(encoding="utf-8", errors="ignore")
        _, brief, body = _split_head(text)
        brief = "\n\n".join(x for x in (brief.strip(), body.strip()) if x)
        promoted = not target.is_file()
        out.append({
            "stub": str(stub.relative_to(workspace)).replace("\\", "/"),
            "target": str(target.relative_to(workspace)).replace("\\", "/"),
            "bytes": len(text),
            "action": "promoted" if promoted else "folded",
        })
        if not apply:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        if promoted:
            # No pack to fold into - the stub is the step. Keep it whole.
            target.write_text(text, encoding="utf-8")
        else:
            target.write_text(
                _lead_insert(target.read_text(encoding="utf-8", errors="ignore"), brief),
                encoding="utf-8",
            )
        stub.unlink()
    return out


# `main_plan.md` had its sections 7-11 lifted into `main_plan/07-architecture.md` and
# friends, leaving the parent holding an index of its own body. Numbered sections of
# one document are the clearest case there is for folding back: the split turned one
# read into six and bought nothing, since the parent already told you to open them all.
_SECTION_FILE = re.compile(r"^(?P<num>\d+)-(?P<slug>.+)$")


def fold_sections(workspace: Path, *, apply: bool = True) -> list[dict]:
    """Fold `X/<NN>-<name>.md` section files back into their parent `X.md`."""
    out = []
    for parent in sorted(workspace.glob("plan/*.md")):
        folder = parent.with_suffix("")
        if not _local(workspace, parent) or not _local(workspace, folder) or not folder.is_dir():
            continue
        parts = []
        for f in sorted(folder.glob("*.md")):
            m = _SECTION_FILE.match(f.stem)
            if m and _local(workspace, f) and f.is_file():
                parts.append((m.group("num"), f))
        # Fold only when the folder is nothing but numbered sections; anything else
        # in there means it is a real subtree, not a split document.
        if not parts or len(parts) != len(list(folder.glob("*"))):
            continue

        doc = parent.read_text(encoding="utf-8", errors="ignore")
        # Drop the parent's "sections held in <folder>/" index - it described a split
        # that is about to stop existing, and every line in it becomes a heading below.
        doc = re.sub(
            r"(?m)^##\s+[^\n]*?held in\s+`?" + re.escape(folder.name + "/")
            + r"[^\n]*\n(?:(?!^##\s)[^\n]*\n)*",
            "",
            doc,
        ).rstrip()

        merged = [doc, ""]
        for _, f in parts:
            title, preamble, body = _split_head(
                f.read_text(encoding="utf-8", errors="ignore")
            )
            chunk = "\n\n".join(x for x in (preamble.strip(), body.strip()) if x)
            merged += ["## " + (title or f.stem), "", chunk, ""]

        out.append({
            "parent": str(parent.relative_to(workspace)).replace("\\", "/"),
            "files": len(parts),
            "before": sum(f.stat().st_size for _, f in parts),
        })
        if not apply:
            continue
        parent.write_text("\n".join(merged).rstrip() + "\n", encoding="utf-8")
        for _, source in parts:
            source.unlink()
        folder.rmdir()
    return out


def _require_match(workspace: Path, path: Path, expected: bytes) -> None:
    if not _local(workspace, path) or path.read_bytes() != expected:
        raise OSError(f"Pack file changed during migration: {path.name}")


def _publish(workspace: Path, target: Path, doc: str, moved: list[Path], originals: dict[Path, bytes]) -> None:
    """Publish a complete document before removing any source, without clobbering new files."""
    payload = doc.encode("utf-8")
    staged = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as temp:
            staged = target.parent / Path(temp.name).name
            temp.write(payload)
            temp.flush()
            os.fsync(temp.fileno())
        _require_match(workspace, staged, payload)
        for source in moved:
            _require_match(workspace, source, originals[source])
        if target in moved:
            os.replace(staged, target)
        elif os.name == "nt":
            os.rename(staged, target)  # Windows rename refuses an existing destination
        else:
            os.link(staged, target)  # exclusive creation, even if a concurrent writer won
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)
    _require_match(workspace, target, payload)
    for source in moved:
        if source != target:
            _require_match(workspace, source, originals[source])
            source.unlink()


def merge_all(workspace: Path, *, apply: bool = True, explicit: bool = False) -> list[dict]:
    """Auto-fold only unambiguous packs. Loose stubs and split docs need explicit review."""
    if not _local(workspace, workspace / "plan") or not _local(workspace, workspace / BACKUP_DIR):
        return []
    results = []
    originals: dict[Path, bytes] = {}
    changes = []
    packs = [(folder, SCOPE_ORDER) for folder in find_scope_packs(workspace)] + find_packs(workspace)
    for folder, order in packs:
        scope = order == SCOPE_ORDER
        target = folder / SCOPE_TARGET if scope else folder.with_suffix(".md")
        entries = list(folder.iterdir())
        if not _local(workspace, target) or any(not _local(workspace, p) for p in entries):
            continue
        names = {f"{name}.md" for name in order}
        paths = [p for p in entries if p.name in names and p.is_file()]
        if scope:
            if not explicit and any(p.name not in names | SCOPE_STATE for p in entries):
                continue
            if target.exists() and (target not in paths or b"_Scope pack merged into one document:" in target.read_bytes()):
                continue
        else:
            number = r"[0-9]{2}" if order == STEP_ORDER else r"[0-9]{3}"
            if target.exists() or not re.fullmatch(number + r"-[a-z0-9]+(?:-[a-z0-9]+)*", folder.name):
                continue
            if explicit:
                paths = [p for p in entries if p.is_file() and p.suffix == ".md" and p.name != target.name]
            if len(paths) != len(entries) or (not explicit and len(paths) < 2):
                continue
        if not explicit and (folder / f"{order[0]}.md") not in paths:
            continue
        source_bytes = {p: p.read_bytes() for p in paths}
        try:
            texts = [data.decode("utf-8").replace("\r\n", "\n") for data in source_bytes.values()]
            if any("\x00" in text for text in texts):
                continue
            if not explicit and any(text.lstrip().startswith(("---", "+++"))
                                    or (match := _H1.search(text)) and text[:match.start()].strip()
                                    for text in texts):
                continue
        except UnicodeDecodeError:
            continue
        originals.update(source_bytes)
        if folder.parent == workspace / "plan" / "steps":
            index = workspace / "plan" / ("step_" + target.name.replace("-", "_", 1))
            if _local(workspace, index) and index.is_file():
                originals[index] = index.read_bytes()
        merged = merge_scope(folder) if scope else merge_pack(folder, order)
        if not merged:
            continue
        doc, used = merged
        moved = [folder / f"{n}.md" for n in used]
        changes.append((target, doc, moved, None if scope else folder))
        results.append({
            "pack": str(folder.relative_to(workspace)).replace("\\", "/"),
            "target": target.relative_to(workspace).as_posix(),
            "files": len(moved),
            "before": sum(len(originals[p]) for p in moved),
            "after": len(doc.encode("utf-8")),
            "sections": used,
        })
    if explicit:
        for stub in fold_step_stubs(workspace, apply=False):
            for path in (workspace / stub["stub"], workspace / stub["target"]):
                if path.is_file():
                    originals[path] = path.read_bytes()
        for section in fold_sections(workspace, apply=False):
            parent = workspace / section["parent"]
            originals[parent] = parent.read_bytes()
            originals.update((p, p.read_bytes()) for p in parent.with_suffix("").glob("*.md"))
    if apply and originals:
        archive_originals(workspace, "packs", originals)
        for target, doc, moved, folder in changes:
            _publish(workspace, target, doc, moved, originals)
            if folder:
                folder.rmdir()
                if folder.parent == workspace / "plan" / "steps":
                    from ultraplan_harness import repoint_step_index

                    repoint_step_index(workspace, target)

    if not explicit:
        return results
    # Stubs fold last: their targets have to be documents before there is a head to
    # fold into. Sections fold with them - same shape, one level up.
    for f in fold_step_stubs(workspace, apply=apply):
        results.append({
            "pack": f["stub"], "target": f["target"], "files": 1,
            "before": f["bytes"], "after": 0, "sections": [f["action"]],
        })
    for s in fold_sections(workspace, apply=apply):
        results.append({
            "pack": s["parent"].replace(".md", "/"), "target": s["parent"],
            "files": s["files"], "before": s["before"], "after": 0,
            "sections": ["folded-sections"],
        })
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
    results = merge_all(workspace, apply=args.apply and not args.dry_run, explicit=True)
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
