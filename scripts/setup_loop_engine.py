#!/usr/bin/env python3
"""First-time setup for Loop Engineering OS.

Memory layout:
  global (default) - product data in ~/.loop-engineer/data/
  local            - product data in <product-folder>/.loop-engineer/ (auto-detected on return)
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from memory_paths import ensure_memory_layout, memory_file
from setup_options import (
    MEMORY_MODES,
    describe_memory_mode,
    infer_memory_mode,
    parse_interactive_mode,
    print_memory_mode_menu,
    resolve_workspace_path,
)
from workspace_utils import ROOT, load_config, save_config


# What a new workspace starts with: the plan, and the one record. Tasks, gates, questions, decisions, findings and
# progress are all kept in `TASKS.yml`.
STARTER_FILES = [
    "plan/main_plan.md",
    "TASKS.yml",
]


def register_workspace(name: str, workspace: Path, memory_mode: str) -> None:
    config = load_config()
    workspaces = config.setdefault("workspaces", {})
    workspaces[name] = {
        "path": str(workspace.resolve()),
        "memory_mode": memory_mode,
    }
    config["current"] = name
    save_config(config)


def copy_missing_file(relative_path: str, workspace: Path) -> str:
    source = ROOT / "templates" / "starter" / relative_path
    target = workspace / relative_path
    if target.exists():
        return "skipped"
    if not source.exists():
        return "missing-source"
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    return "created"


def lay_starter(workspace: Path) -> tuple[list[str], list[str], list[str]]:
    """Copy the starter files a workspace lacks. Returns (created, skipped, missing source template).

    A workspace that already holds tasks, or the separate files an older Loop kept, is its owner's: no record is
    put beside them, where it would hide them.
    """
    import loop_write

    fresh = not any((workspace / name).exists() for name in loop_write.OLD)
    created: list[str] = []
    skipped: list[str] = []
    missing_source: list[str] = []
    for relative_path in STARTER_FILES:
        if relative_path == "TASKS.yml" and not fresh:
            status = "created" if _starter_into_bare_record(workspace) else "skipped"
        else:
            status = copy_missing_file(relative_path, workspace)
        {"created": created, "skipped": skipped}.get(status, missing_source).append(relative_path)
    return created, skipped, missing_source


def _starter_into_bare_record(workspace: Path) -> bool:
    """Give the starter's gates, first questions and first tasks to a record that has none of its own.

    A command that ran before setup (`init_product.py`, an import) writes its line into a new record. That record
    has no gate and no task, so taken for "the owner's tasks" it would leave the product with no gate to pass and
    no question to answer before a build. Its own lines stay, and where one has the number of a starter question,
    the starter's question takes the next number."""
    import loop_write
    import task_file as tf

    record, starter = workspace / "TASKS.yml", ROOT / "templates" / "starter" / "TASKS.yml"
    try:
        if any((workspace / name).exists() for name in loop_write.OLD if name != "TASKS.yml") or not starter.is_file():
            return False
        mine = loop_write.decode(record.read_bytes())
        if not tf.is_record(mine) or loop_write.rows(record) or loop_write.rows(workspace / "GATES.yml"):
            return False
        text = loop_write.decode(starter.read_bytes())
        for key in tf.SCALARS:
            if tf.scalar(mine, key):
                text = tf.put_scalar(text, key, tf.scalar(mine, key))
        for kind in tf.NOTE_LISTS:
            own = tf.items(mine, kind, 0)
            taken = {tf.parse_note(value).id for value in own}
            kept = []
            for value in tf.items(text, kind, 0):
                note = tf.parse_note(value)
                if note.id in taken:
                    lead, _, number = note.id.rpartition("-")
                    count = int(number) if number.isdigit() else 0
                    while f"{lead}-{count:03d}" in taken:
                        count += 1
                    value = tf._columns(f"{lead}-{count:03d}", note.date, note.status, note.text)
                    taken.add(f"{lead}-{count:03d}")
                kept.append(value)
            if own:
                text = tf.put_list(text, kind, [*kept, *own])
        with loop_write.locked(record):
            loop_write.put(record, text)
        return True
    except (OSError, ValueError) as exc:
        from degraded import note

        note("setup_loop_engine.starter_into_bare_record", exc)
        return False


def apply_hierarchy(workspace: Path, *, role: str | None, parent: str | None) -> list[str]:
    """Pin a role / parent link when asked, then resolve the tree. Never fatal."""
    try:
        from workspace_tree import describe_tree, link, product_folder, refresh, set_role
    except ImportError as exc:  # pragma: no cover - defensive
        return [f"skipped ({exc})"]

    lines: list[str] = []
    try:
        if parent:
            parent_folder = Path(parent).expanduser()
            folder = product_folder(workspace)
            if folder is not None and not parent_folder.is_absolute():
                parent_folder = (folder / parent_folder).resolve()
            from workspace_resolver import has_local_loop_data
            from workspace_tree import data_dir_for

            if not has_local_loop_data(parent_folder):
                lines.append(f"parent {parent_folder} has no loop data - run setup there first")
            else:
                link(data_dir_for(parent_folder), folder or workspace)
                lines.append(f"linked as sub-product of {parent_folder}")
        if role:
            set_role(workspace, role, pinned=True)
            lines.append(f"role pinned to '{role}'")
        refresh(workspace)
        lines.extend(describe_tree(workspace).splitlines())
    except Exception as exc:  # noqa: BLE001 - setup must finish either way
        lines.append(f"hierarchy detection skipped: {exc}")
    return lines


def resolve_memory_mode(args: argparse.Namespace, workspace: Path) -> str:
    if args.memory_mode:
        if args.memory_mode not in MEMORY_MODES:
            raise SystemExit(f"Invalid --memory-mode: {args.memory_mode}")
        return args.memory_mode

    if args.use_cwd:
        return "local"

    if args.interactive and sys.stdin.isatty():
        print_memory_mode_menu()
        try:
            choice = input("Enter 1 or 2 [2]: ").strip() or "2"
            return parse_interactive_mode(choice)
        except (EOFError, KeyboardInterrupt):
            print("\nSetup cancelled.")
            raise SystemExit(1) from None

    return infer_memory_mode(workspace, "global")


def main() -> int:
    parser = argparse.ArgumentParser(description="Set up Loop Engineering OS for a product workspace.")
    parser.add_argument("--workspace", default=None, help="Product folder for local mode.")
    parser.add_argument("--name", default="global", help="Registry name. Defaults to global.")
    parser.add_argument(
        "--memory-mode",
        choices=MEMORY_MODES,
        default=None,
        help="Default is global. Use local for product-folder memory.",
    )
    parser.add_argument("--interactive", action="store_true", help="Prompt for local vs global.")
    parser.add_argument(
        "--use-cwd",
        action="store_true",
        help="Use current directory as local product workspace.",
    )
    parser.add_argument(
        "--source",
        default=None,
        help="Import memory/skills from this external tool's workspace during setup (e.g. its MEMORY.md, USER.md, skills/).",
    )
    parser.add_argument("--dry-run", action="store_true", help="Preview --source import without writing.")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing imported files from --source.")
    parser.add_argument(
        "--scan",
        action="store_true",
        help="With --source: classify arbitrary files by content and route them to the right homes.",
    )
    parser.add_argument(
        "--role",
        choices=("main", "sub", "standalone"),
        default=None,
        help="Product hierarchy role. Omit to auto-detect (sub-product folders are found by scan).",
    )
    parser.add_argument(
        "--parent",
        default=None,
        help="With --role sub: the main product folder this one belongs to.",
    )
    parser.add_argument(
        "--skip-native-commands",
        action="store_true",
        help="Do not install the skills pack into .agents/skills for agent CLIs.",
    )
    args = parser.parse_args()

    cwd = Path.cwd() if args.use_cwd else None
    if args.use_cwd and args.name == "global":
        args.name = Path.cwd().name or "product"

    memory_mode = args.memory_mode or ("local" if args.use_cwd else None)
    if memory_mode is None and not args.interactive:
        memory_mode = "global"

    provisional = resolve_workspace_path(
        memory_mode=memory_mode or "global",
        workspace=args.workspace,
        name=args.name,
        root=ROOT,
        cwd=cwd,
    )
    if memory_mode is None:
        memory_mode = resolve_memory_mode(args, provisional)

    workspace = resolve_workspace_path(
        memory_mode=memory_mode,
        workspace=args.workspace,
        name=args.name,
        root=ROOT,
        cwd=cwd,
    )
    workspace.mkdir(parents=True, exist_ok=True)
    register_workspace(args.name, workspace, memory_mode)

    memory_actions = ensure_memory_layout(workspace, minimal=not args.source)

    created, skipped, missing_source = lay_starter(workspace)

    print(f"Registered workspace '{args.name}' -> {workspace.resolve()}")
    print(f"Memory mode: {memory_mode}")
    print(describe_memory_mode(memory_mode, workspace))
    print("Memory layout:")
    for key, value in memory_actions.items():
        print(f"  {key}: {value}")
    print(f"  canonical memory: {memory_file(workspace)}")
    print(f"Created files: {len(created)}")
    for item in created:
        print(f"  created {item}")
    print(f"Skipped existing files: {len(skipped)}")
    for item in skipped:
        print(f"  skipped {item}")
    if missing_source:
        print(f"Missing source templates: {len(missing_source)}")
        for item in missing_source:
            print(f"  missing source {item}")

    if args.source:
        from migrate_import import run_import

        print(f"\nImporting memory/skills from {args.source}...")
        import_summary = run_import(
            workspace,
            args.source,
            dry_run=args.dry_run,
            overwrite=args.overwrite,
            memory_actions=memory_actions,
        )
        for line in import_summary:
            print(f"  {line}")
        if args.scan:
            from import_scanner import run_scan_import
            from migrate_import import append_handoff, find_source_root

            scan_summary = run_scan_import(
                workspace, find_source_root(args.source), dry_run=args.dry_run, exclude_known=True
            )
            for line in scan_summary:
                print(f"  {line}")
            if not args.dry_run:
                append_handoff(workspace, scan_summary)
        if args.dry_run:
            print("  Dry run only. Re-run without --dry-run to apply.")

    migrate_script = ROOT / "scripts" / "migrate_workspace.py"
    if migrate_script.exists():
        print("\nApplying workspace migrations...")
        subprocess.run(
            [sys.executable, str(migrate_script), "--workspace", str(workspace), "--apply", "--upto", "9"],
            cwd=ROOT,
            check=False,
        )

    print("\nProduct hierarchy:")
    for line in apply_hierarchy(workspace, role=args.role, parent=args.parent):
        print(f"  {line}")

    detect_script = ROOT / "scripts" / "detect_workspace.py"
    if detect_script.exists():
        print("\nWorkspace detection:")
        subprocess.run([sys.executable, str(detect_script)], cwd=ROOT, check=False)

    if not args.skip_native_commands:
        skills_script = ROOT / "scripts" / "install_skills.py"
        if skills_script.exists():
            print("\nInstalling router skills for every coding agent (Claude, Codex, Cursor, Grok, OpenCode, ...)...")
            print("Switching agents mid-task needs no further setup - they all point at this app.")
            # User scope only. It reaches every agent's global skills dir, and
            # workspace resolution walks upward from cwd, so those routers already
            # work inside every product folder. Adding project scope on top would
            # list every command twice in tools that show both scopes; team repos
            # want `loop team-init` (a path-free bootstrap), not vendored routers.
            # Explicit opt-in remains `loop skills install --project`.
            subprocess.run(
                [sys.executable, str(skills_script), "--user"],
                cwd=ROOT,
                check=False,
            )

    if memory_mode == "local":
        print("\nWhen you return to this folder, /plan-loop and /loop-engine auto-use local data here.")
    else:
        print("\nGlobal data lives in ~/.loop-engineer/data/. Local product folders override when detected.")

    print("\nNext command: /plan-loop")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
