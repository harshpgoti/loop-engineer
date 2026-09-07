#!/usr/bin/env python3
"""A step or feature as one document with named sections.

The old shape was a folder: `features/002-voice-channel/` holding `spec.md`,
`clarifications.md`, `feature-plan.md`, `tasks.md`, `research.md`,
`spec-checklist.md`. Two measurements retired it - the files cite each other 94 times
(the overview is an index pointing at all six siblings, so they are read together),
and every one carried its own title and `**Updated:**` stamp.

The new shape is `features/002-voice-channel.md` with those six as `##` sections. One
read instead of six, one heading instead of six, and the sibling links become anchors
in the document already open.

Both shapes are readable here on purpose. A workspace migrates when `merge_packs`
runs, and until then its folders keep working - so this reads a section from the
merged document *or* the file that used to hold it, and callers do not care which.
"""

from __future__ import annotations

import re
from pathlib import Path

# section key -> (heading in the merged document, filename in the legacy folder)
FEATURE_SECTIONS = {
    "spec": ("Spec", "spec.md"),
    "clarifications": ("Clarifications", "clarifications.md"),
    "feature_plan": ("Plan", "feature-plan.md"),
    "tasks": ("Tasks", "tasks.md"),
    "research": ("Research", "research.md"),
    "checklist": ("Spec checklist", "spec-checklist.md"),
}

STEP_SECTIONS = {
    "overview": ("Overview", "overview.md"),
    "prd": ("Requirements", "prd.md"),
    "architecture": ("Architecture", "architecture.md"),
    "data_model": ("Data model", "data-model.md"),
    "integrations": ("Integrations", "integrations.md"),
    "agents": ("Agents", "agents.md"),
    "risks": ("Risks", "risks.md"),
    "acceptance": ("Acceptance", "acceptance.md"),
}


def doc_path(pack_root: Path) -> Path:
    """The merged document for a pack root, whether or not it exists yet."""
    return pack_root.with_suffix(".md")


def is_merged(pack_root: Path) -> bool:
    """True when the pack lives as one document rather than a folder."""
    return doc_path(pack_root).is_file() and not pack_root.is_dir()


def read_section(pack_root: Path, heading: str, filename: str) -> str:
    """One section's text, from the merged document or the legacy file.

    Returns "" when neither exists, which every caller already treats as "missing".
    """
    doc = doc_path(pack_root)
    if doc.is_file():
        text = doc.read_text(encoding="utf-8", errors="ignore")
        match = re.search(
            rf"(?m)^##\s+{re.escape(heading)}\s*$(?P<body>.*?)(?=^##\s|\Z)",
            text,
            re.S,
        )
        return match.group("body").strip() if match else ""
    legacy = pack_root / filename
    if legacy.is_file():
        return legacy.read_text(encoding="utf-8", errors="ignore").strip()
    return ""


def has_section(pack_root: Path, heading: str, filename: str) -> bool:
    """Whether the pack carries this part at all.

    A heading with nothing under it does not count: the folder shape let an empty
    scaffold file stand in for content, and carrying that forward would keep every
    converge check reporting "(ok)" for a section nobody wrote.
    """
    return bool(read_section(pack_root, heading, filename))


def sections(pack_root: Path, model: dict[str, tuple[str, str]]) -> dict[str, str]:
    return {key: read_section(pack_root, *spec) for key, spec in model.items()}


def render(title: str, stamp: str, model: dict[str, tuple[str, str]], bodies: dict[str, str]) -> str:
    """A pack document: title, one stamp, then each written section in model order.

    A section with no body is left out rather than stubbed. Placeholding it would
    rebuild the problem the folder shape had - an empty `research.md` that every
    converge check reported as present, because the file existed. A heading appears
    when something is written under it.
    """
    out = [f"# {title}", "", stamp, ""] if stamp else [f"# {title}", ""]
    for key, (heading, _) in model.items():
        body = (bodies.get(key) or "").strip()
        if body:
            out += [f"## {heading}", "", body, ""]
    return "\n".join(out).rstrip() + "\n"
