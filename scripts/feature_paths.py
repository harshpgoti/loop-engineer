"""Feature spec paths and active-feature resolution."""

from __future__ import annotations

import json
import re
from pathlib import Path

ACTIVE_FILE = ".loop/active-feature.json"


def features_dir(workspace: Path) -> Path:
    return workspace / "plan" / "features"


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", value.strip().lower()).strip("-")
    return slug or "feature"


def _feature_roots(workspace: Path) -> list[Path]:
    """One logical root whether a feature has a directory, a document, or both."""
    root = features_dir(workspace)
    if not root.is_dir():
        return []
    roots = set()
    for child in root.iterdir():
        if child.is_dir() and child.name != "README.md":
            roots.add(child)
        elif re.fullmatch(r"[0-9]{3}-[a-z0-9-]+\.md", child.name) and child.is_file():
            roots.add(child.with_suffix(""))
    return sorted(roots)


def next_feature_id(workspace: Path) -> str:
    nums = [int(p.name[:3]) for p in _feature_roots(workspace) if re.match(r"^\d{3}-", p.name)]
    n = max(nums, default=0) + 1
    return f"{n:03d}"


def feature_dir_name(feature_id: str, title: str) -> str:
    return f"{feature_id}-{slugify(title)}"


def active_feature_meta_path(workspace: Path) -> Path:
    return workspace / ACTIVE_FILE


def merged_feature(folder: Path) -> Path | None:
    """A legacy folder or a contracts directory must not conceal the merged spec."""
    doc = folder.with_suffix(".md")
    return doc if doc.is_file() else None


def read_active_feature(workspace: Path) -> dict | None:
    path = active_feature_meta_path(workspace)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    rel = data.get("path") if isinstance(data, dict) else None
    if not isinstance(rel, str) or not rel:
        return None
    rel = rel.replace("\\", "/").removesuffix(".md")
    if Path(rel).anchor or ".." in Path(rel).parts:
        return None
    data["path"] = rel
    feat = workspace / rel
    if not feat.is_dir() and not merged_feature(feat):
        return None
    data["abs_path"] = str(feat)
    return data


def set_active_feature(workspace: Path, feature_rel: str, title: str, feature_id: str) -> None:
    path = active_feature_meta_path(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "id": feature_id,
        "title": title,
        "path": feature_rel.replace("\\", "/"),
    }
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def feature_sections(feature_root: Path) -> dict[str, str]:
    """Each part of a feature, read from the merged document or the legacy folder."""
    from pack_doc import FEATURE_SECTIONS, sections

    return sections(feature_root, FEATURE_SECTIONS)


def feature_artifact_paths(feature_root: Path) -> dict[str, Path]:
    """Legacy per-file paths.

    A feature is one document now (`002-voice-channel.md` with `##` sections); these
    paths are what it used to be. Kept because `converge` still reports a location and
    un-migrated workspaces still have the folder - read content through
    `feature_sections`, not by opening these.
    """
    return {
        "spec": feature_root / "spec.md",
        "clarifications": feature_root / "clarifications.md",
        "feature_plan": feature_root / "feature-plan.md",
        "tasks": feature_root / "tasks.md",
        "research": feature_root / "research.md",
        "checklist": feature_root / "spec-checklist.md",
        "converge": feature_root / "converge-report.md",
        "contracts": feature_root / "contracts",
    }


def list_features(workspace: Path) -> list[dict]:
    from pack_doc import FEATURE_SECTIONS, has_section

    active = read_active_feature(workspace)
    active_path = active.get("path") if active else None
    items: list[dict] = []
    for child in _feature_roots(workspace):
        path = merged_feature(child) or child
        items.append(
            {
                "id": child.name.split("-", 1)[0],
                "name": child.name,
                "path": path.relative_to(workspace).as_posix(),
                "active": child.relative_to(workspace).as_posix() == active_path,
                "has_spec": has_section(child, *FEATURE_SECTIONS["spec"]),
                "has_tasks": has_section(child, *FEATURE_SECTIONS["tasks"]),
            }
        )
    return items


# What a build session needs from the active feature. `clarifications`, `research`
# and `checklist` are how the spec was *arrived at* - they belong to planning, and
# re-reading them to write code is ~11KB of settled argument.
BUILD_FEATURE_KEYS = ("spec", "feature_plan", "tasks")
PLAN_FEATURE_KEYS = ("spec", "clarifications", "feature_plan", "tasks", "research", "checklist")


def session_bootstrap_feature_paths(workspace: Path, *, build: bool = False) -> list[Path]:
    active = read_active_feature(workspace)
    if not active:
        return []
    feat = Path(active["abs_path"])
    doc = merged_feature(feat)
    if doc:
        return [doc]
    paths: list[Path] = []
    for key in (BUILD_FEATURE_KEYS if build else PLAN_FEATURE_KEYS):
        p = feature_artifact_paths(feat)[key]
        if p.exists():
            paths.append(p)
    return paths
