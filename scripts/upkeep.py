"""Keep each scope's record short at every start, by code alone: no model reads a file to shrink it.

Runs from the plugin's SessionStart hook and from `loop session-start`, in workspaces that keep one record per scope
(`loop migrate workspace` converts an old one, when its owner says so), and never in an unattended run, whose branch
carries its own change. Each run

- removes the worktree a finished task names, when git agrees and nothing in it is unsaved;
- moves what is finished from `TASKS.yml` to `TASKS_ARCHIVE.yml`: done and dropped tasks as their short record,
  passed gates, answered questions, replaced decisions, and the scope's own findings that are older than 60 days
  and that no open work names (one that open work names again comes back). A decision that still stands stays,
  however old: the checks that read what is in force read the open record;
- says in one line what moved and what a person should look at: a record over its size, an old file nothing reads.

Safe to run any number of times: a second run changes nothing and prints nothing.
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Callable

import loop_write as lw
import task_file as tf

EVIDENCE_DAYS = 60
# What a ledger is judged by comes before it: questions after decisions, findings after all the open work.
ORDER = ("DECISIONS.md", "TASKS.yml", "GATES.yml", "DOUBTS.md", "EVIDENCE_LOG.md")
OPEN_WORK = ("TASKS.yml", "GATES.yml", "DOUBTS.md")


def _superseded(path: Path) -> set[str]:
    """Ids a decision replaces: the ones its `supersedes` opens with. "none; extends D-004" replaces nothing,
    "D-004 in part" leaves the rest of it standing, and a decision that is only proposed replaces nothing yet."""
    out: set[str] = set()
    for note in lw.notes(path):
        if not note.id or re.match(r"propos|draft|reject|pending|open", note.status.strip("*_` ").lower()):
            continue
        value = note.tail("supersedes")
        lead = re.match(rf"[\s`]*{lw.ID}(?:[\s`]*(?:,|;|&|\band\b)[\s`]*{lw.ID})*", value)
        if lead and not re.match(r"[\s`(,;-]*(?:in part|partly|partially|part of)\b", value[lead.end():], re.I):
            out |= set(re.findall(lw.ID, lead.group())) - {note.id}
    return out


def _cited(workspace: Path) -> set[str]:
    """Ids named by work that is still open: an old finding it rests on stays in the open record."""
    text = "\n".join(block.text for path in lw.ledgers(workspace) if path.name in OPEN_WORK and lw.in_record(path)
                     for block in lw.live(path) if not lw.is_closed(path, block.status))
    return set(re.findall(rf"\b{lw.ID}", text))


def _finished(workspace: Path, path: Path, cutoff: str, held: set[str]) -> Callable[[lw.Block], bool]:
    """Whether one entry of this ledger is finished, decided from the record alone."""
    if path.name == "EVIDENCE_LOG.md":
        cited = _cited(workspace)
        # Only a date written as a date says how old a finding is: `13.12.2026` or `-` compared as text would read
        # as long ago.
        return lambda b: lw.is_closed(path, b.status) or (bool(re.fullmatch(r"\d{4}-\d{2}-\d{2}", b.date))
                                                          and b.date < cutoff and b.id not in cited)
    if path.name == "DECISIONS.md":
        # A decision leaves when another replaced it, never by its age: one that stands is in force, and the checks
        # that hold work to the decisions in force (a stale citation, an assumption past its date) read what is open.
        dead = _superseded(path)
        return lambda b: lw.is_closed(path, b.status) or b.id in dead
    if path.name == "DOUBTS.md":
        from doubts import _supersessions_in

        retired = {*_supersessions_in(workspace / "DECISIONS.md"), *_supersessions_in(path.parent / "DECISIONS.md")}
        return lambda b: b.id.upper() in retired or lw.is_closed(path, b.status)
    if path.name == "TASKS.yml":
        # A finished task whose worktree is still there keeps its place, and with it the line that says where.
        return lambda b: lw.is_closed(path, b.status) and b.id not in held
    return lambda b: lw.is_closed(path, b.status)


def _sweep_parts(workspace: Path) -> None:
    """Remove what a write that was killed left beside a record: `.TASKS.yml.<pid>.part`, once it is ten minutes
    old. A write that is under way renews its file long before that."""
    import time

    for path in lw.ledgers(workspace):
        for part in path.parent.glob(f".{tf.OPEN_FILE.split('.')[0]}*.yml.*.part"):
            try:
                if time.time() - part.stat().st_mtime > 600:
                    part.unlink()
            except OSError:
                pass


def archive_finished(workspace: Path, today: date) -> tuple[int, list[str]]:
    """Move what is finished out of every scope's record. Returns how many entries moved, and what to look at."""
    import worktrees

    cutoff = (today - timedelta(days=EVIDENCE_DAYS)).isoformat()
    _sweep_parts(workspace)
    held = worktrees.held(workspace)
    paths = sorted((p for p in lw.ledgers(workspace) if lw.in_record(p)), key=lambda p: (p.parent, ORDER.index(p.name)))
    moved = sum(len(lw.settle(path, _finished(workspace, path, cutoff, held))) for path in paths)
    warnings = []
    for root in sorted({path.parent for path in paths}):
        size = (root / tf.OPEN_FILE).stat().st_size
        if size > lw.RECORD_BUDGET:
            rel = (root / tf.OPEN_FILE).relative_to(workspace).as_posix()
            warnings.append(f"{rel} is {size:,} bytes, over {lw.RECORD_BUDGET:,}: close or split what is open there")
    return moved, warnings


def run(workspace: Path, *, today: date | None = None) -> str:
    """One pass. Returns the line to print: "" when nothing moved and nothing needs a look, or upkeep does not apply."""
    import worktrees
    from unattended import is_unattended

    workspace = Path(workspace)
    try:
        if not any(lw.in_record(path) for path in lw.ledgers(workspace)) or is_unattended(workspace):
            return ""
        if lw.busy(workspace):
            return "upkeep: skipped, another session is writing the record"
        removed, kept = worktrees.clear_finished(workspace)
        moved, warnings = archive_finished(workspace, today or date.today())
        strays = lw.strays(workspace)
    except OSError as exc:
        return f"upkeep: stopped, nothing is lost: {exc}"
    done = [text for count, text in ((moved, f"{moved} finished entries moved to {tf.ARCHIVE_FILE}"),
                                     (len(removed), f"{len(removed)} worktrees of finished tasks removed")) if count]
    warnings += kept
    if strays:
        names = ", ".join(sorted({path.relative_to(workspace).as_posix() for path in strays})[:5])
        warnings.append(f"{len(strays)} old files nothing reads beside a record ({names}): `loop migrate workspace` "
                        "shows what they hold")
    if not done and not warnings:
        return ""
    return "upkeep: " + ("; ".join(done) or "nothing to move") + (". LOOK AT: " + "; ".join(warnings) if warnings else "")


def main() -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Move finished entries to the archive file and say what needs a look.")
    parser.add_argument("--workspace", default=None)
    args = parser.parse_args()
    print(run(resolve_workspace(args.workspace)) or "upkeep: nothing to do")
    return 0


if __name__ == "__main__":
    sys.exit(main())
