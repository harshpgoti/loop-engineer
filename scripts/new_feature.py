#!/usr/bin/env python3
"""Create a numbered feature spec folder and set it as active."""

from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

from feature_paths import (
    feature_artifact_paths,
    feature_dir_name,
    features_dir,
    next_feature_id,
    set_active_feature,
    slugify,
)
from workspace_utils import load_template, render_template as render, resolve_workspace


TEMPLATES = {
    "spec": "feature_spec.template.md",
    "clarifications": "feature_clarifications.template.md",
    "feature_plan": "feature_plan.template.md",
    "tasks": "feature_tasks.template.md",
    "research": "feature_research.template.md",
    "checklist": "feature_spec_checklist.template.md",
}


def create_feature(workspace: Path, title: str, feature_id: str | None, step: str, force: bool) -> Path:
    fid = feature_id or next_feature_id(workspace)
    if not re.match(r"^\d{3}$", fid):
        raise SystemExit("feature id must be three digits, e.g. 001")
    name = feature_dir_name(fid, title)
    feat = features_dir(workspace) / name
    if feat.exists() and not force:
        raise SystemExit(f"Feature folder already exists: {feat}. Use --force to refresh templates.")
    feat.mkdir(parents=True, exist_ok=True)
    (feat / "contracts").mkdir(exist_ok=True)

    today = date.today().isoformat()
    values = {
        "FEATURE_ID": fid,
        "FEATURE_TITLE": title,
        "FEATURE_SLUG": slugify(title),
        "STEP_REF": step or "link to plan/step_XX when known",
        "DATE": today,
    }

    # One document, not a folder of six. The old scaffold wrote every template
    # whether or not it would be used, and five of the six were still bare on most
    # features - a header, one blank bullet, one empty table row - which every
    # converge check then reported as present because the file existed.
    #
    # Only spec and tasks are scaffolded, because only those two are required to
    # converge. `/spec-clarify`, `/spec-checklist` and research add their section
    # when they have something to write.
    from pack_doc import FEATURE_SECTIONS, doc_path, render as render_pack

    doc = doc_path(feat)
    if not doc.exists() or force:
        from merge_packs import _demote, _split_head

        bodies = {}
        for key in ("spec", "tasks"):
            if key not in TEMPLATES:
                continue
            filled = render(load_template(TEMPLATES[key]), values)
            # The template is a standalone document with its own `#` title. Inside a
            # section that title would outrank the section it sits under, so the body
            # is demoted and the title dropped - the `##` heading already names it.
            _, preamble, body = _split_head(filled)
            bodies[key] = "\n\n".join(x for x in (preamble, _demote(body).strip()) if x)
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text(
            render_pack(f"{fid} {title}", f"**Updated:** {today}", FEATURE_SECTIONS, bodies),
            encoding="utf-8",
        )

    rel = feat.relative_to(workspace).as_posix()
    set_active_feature(workspace, rel, title, fid)

    readme = features_dir(workspace) / "README.md"
    if not readme.exists():
        readme.write_text(
            "# Feature specs\n\n"
            "Each folder is one buildable feature: spec → clarify → feature-plan → tasks → develop.\n\n"
            "Active feature: `.loop/active-feature.json`\n",
            encoding="utf-8",
        )
    return feat


def main() -> int:
    parser = argparse.ArgumentParser(description="Create plan/features/NNN-slug/ and set active.")
    parser.add_argument("title", nargs="?", default=None, help='Feature title e.g. "auth login"')
    parser.add_argument("--workspace", default=None)
    parser.add_argument("--id", default=None, help="Feature id e.g. 001")
    parser.add_argument("--step", default="", help="Related plan/step_XX file reference")
    parser.add_argument("--force", action="store_true", help="Overwrite template files")
    parser.add_argument("--list", action="store_true", help="List features")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)

    if args.list:
        from feature_paths import list_features

        for item in list_features(workspace):
            mark = " *" if item["active"] else ""
            print(f"{item['name']}{mark}\t{item['path']}")
        return 0

    if not args.title:
        raise SystemExit("title required unless --list")

    feat = create_feature(workspace, args.title, args.id, args.step, args.force)
    rel = feat.relative_to(workspace)
    print(f"Created {rel}")
    print(f"Active feature: {workspace / '.loop' / 'active-feature.json'}")
    print("Next: fill the ## Spec section -> /spec-clarify -> /spec-checklist -> ## Plan -> /develop-product")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
