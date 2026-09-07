#!/usr/bin/env python3
"""Keep `.loop/backups/` from becoming the largest thing in the workspace.

Every safe operation in this chain writes a backup first - budget rotation, record
normalization, archive compaction, the mojibake repair. That is the right default, and
it accumulated 4.2MB across 63 files on the workspace this was built against: 46% of
the whole thing, larger than every state file combined.

A backup earns its place for as long as someone might reasonably want to undo the
operation. After that it is a copy of a file whose current version is already correct,
and it is the single biggest source of "why are there so many files here".

Two rules, and the generous one wins:

- keep everything younger than `KEEP_DAYS`
- keep the newest `KEEP_PER_FAMILY` of each kind however old they are

so the most recent undo is always available, and a quiet month does not erase history
that was never superseded. Runs at session start; there is nothing to configure.
"""

from __future__ import annotations

import argparse
import shutil
import time
from pathlib import Path

BACKUP_ROOT = ".loop/backups"

# Long enough to cover a weekend plus the week after, which is the realistic window
# for noticing that an operation did the wrong thing to a file you were not reading.
KEEP_DAYS = 10

# Below this, a family is left alone entirely - the most recent few are what an undo
# actually reaches for, and keeping them costs almost nothing.
KEEP_PER_FAMILY = 3


def _entries(root: Path) -> dict[str, list[Path]]:
    """Prunable units, grouped by family, newest first.

    `backups/` holds two shapes and both have to work. Some families are a directory
    of timestamped *files* (`budget/HANDOFF-<stamp>.md`, `memories/MEMORY-<stamp>.md`);
    others are a directory of timestamped *directories*, one per run
    (`mojibake/<stamp>/...`, `records-<stamp>/...`). The prunable unit is the child, so
    a whole run goes at once and never half of one.
    """
    groups: dict[str, list[Path]] = {}
    if not root.is_dir():
        return groups
    for path in sorted(root.iterdir()):
        if path.is_dir() and any(path.iterdir()):
            # A family directory: its children are the units.
            for child in path.iterdir():
                groups.setdefault(path.name, []).append(child)
        else:
            # A run directory or loose file directly under backups/.
            groups.setdefault(path.name.split("-")[0] or path.name, []).append(path)
    for paths in groups.values():
        paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return groups


def _size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def prune_backups(
    workspace: Path,
    *,
    keep_days: int = KEEP_DAYS,
    keep_per_family: int = KEEP_PER_FAMILY,
    apply: bool = True,
) -> dict:
    """Drop backups that are both old and superseded. Returns what went."""
    root = workspace / BACKUP_ROOT
    result = {"removed": [], "freed": 0, "kept": 0}
    cutoff = time.time() - keep_days * 86_400

    for _, paths in sorted(_entries(root).items()):
        for index, path in enumerate(paths):
            try:
                recent = path.stat().st_mtime >= cutoff
            except OSError:
                continue
            if index < keep_per_family or recent:
                result["kept"] += 1
                continue
            result["freed"] += _size(path)
            result["removed"].append(str(path.relative_to(workspace)))
            if apply:
                shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
    return result


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Prune superseded backups under .loop/backups/.")
    parser.add_argument("--workspace")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--keep-days", type=int, default=KEEP_DAYS)
    args = parser.parse_args(argv)

    workspace = resolve_workspace(args.workspace)
    report = prune_backups(workspace, keep_days=args.keep_days, apply=not args.dry_run)
    if not report["removed"]:
        print(f"backups: nothing superseded ({report['kept']} kept)")
        return 0
    print(
        f"backups: {len(report['removed'])} superseded entry(ies), {report['freed']:,} bytes"
        + ("" if not args.dry_run else "  (dry run)")
    )
    for rel in report["removed"][:10]:
        print(f"  {rel}")
    print(f"  {report['kept']} kept (newest {KEEP_PER_FAMILY} per kind, plus anything under {args.keep_days} days)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
