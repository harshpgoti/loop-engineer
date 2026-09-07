#!/usr/bin/env python3
"""A ceiling on every canonical state file, checked at write time.

`state_archive.py` compacts settled entries once a file is already too big. On the
workspace this was built against it had done its job - 390KB moved into
`plan/archive/` - and the live files had grown right back:

    DECISIONS.md     220,581 bytes   (past graph_index's 200,000 read limit)
    EVIDENCE_LOG.md  335,233 bytes
    HANDOFF.md       162,676 bytes   read at *every* session start

Compaction after the fact is a rearguard action against a write rate nothing caps.
The four files that had character budgets (MEMORY 2200, USER 1375, SOUL 1500,
COMPACT 8000) totalled 13KB. The six that had none totalled 970KB. The budget
system was applied precisely where it did not matter.

So this module owns one thing the chain lacked: **a declared ceiling for every
canonical state file, and a report that makes the overage visible before it
becomes a 200KB truncation bug.**

Two rules make it safe to run unattended:

1. **Nothing is ever summarized.** Overflow moves as whole blocks to a declared
   sink, with a pointer left behind. Filesystem-memory work (arXiv:2607.26637)
   found that models asked to reorganize memory "silently condense content",
   dropping details, unless held to an explicit preservation rule. Moving whole
   blocks *is* that rule, mechanized - a block is either inline or in the sink,
   never rewritten.
2. **Newest survives.** A session needs what just happened, not what happened in
   August. The sink keeps August.

Entry-shaped files (`DECISIONS.md`, `EVIDENCE_LOG.md`, `TASKS.yml`, `DOUBTS.md`)
already have a working compactor in `state_archive.py`; this module reports on
them and defers enforcement to it rather than growing a second implementation.
What it enforces directly are the two shapes `state_archive` does not model: the
dated ledger (`HANDOFF.md`, `CURRENT_STATE.md`) and the dated bullet list
(`memories/MEMORY.md`).

    loop budget            # every file against its ceiling
    loop budget --enforce  # bring the ledgers back under, backups first
"""

from __future__ import annotations

import argparse
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

from workspace_utils import console_utf8, resolve_workspace

# ---------------------------------------------------------------------------
# The ceilings
# ---------------------------------------------------------------------------

# Every ceiling below is derived from one of two constraints, never picked to feel
# tidy:
#
#   CORE   - the file is read at every session start, so it is a standing tax on
#            every command. The seven core files must total under ~60KB (~15K
#            tokens), which is the largest boot cost that still leaves an Opus-class
#            context free for actual work after tools and conversation.
#   GRAPH  - graph_index._read truncates at 200,000 bytes. Anything past that byte
#            does not exist to the reference graph and is reported as a dangling
#            citation. Ceiling is set at 120,000 to leave a session's writes of
#            headroom before that cliff.
#
# `shape` selects the enforcement strategy; `sink` is where overflow goes.
#   ledger  - dated `## <date> ...` sections, newest kept       (enforced here)
#   bullets - `- **<date> ...**` items under a heading          (enforced here)
#   entries - `## ID: title` blocks                             (state_archive.py)
#   flat    - no internal block structure                       (report only)

CEILINGS: dict[str, dict] = {
    # --- core read order: the standing per-session cost --------------------
    "HANDOFF.md": {
        "bytes": 12_000,
        "shape": "ledger",
        "sink": "plan/archive/HANDOFF_LOG.md",
        "why": "CORE - read every session; a handoff is current state, not a log",
    },
    "CONTEXT.md": {"bytes": 8_000, "shape": "flat", "why": "CORE"},
    "plan/main_plan.md": {"bytes": 24_000, "shape": "flat", "why": "CORE"},
    "plan/SESSION_MANIFEST.md": {"bytes": 6_000, "shape": "flat", "why": "CORE - generated"},
    # memories/* already carry limits in memory_paths.py; listed so one report
    # covers the whole read order rather than two half-reports.
    # `memory_paths.MEMORY_CHAR_LIMIT` has declared 2,200 from the start, and the
    # file measured 34,053 - fifteen times its own budget, in the boot path. The
    # curator that used to trim it corrupted the file instead (the workspace's own
    # MEMORY.md carries a warning naming ten reproductions across four days), so it
    # was correctly made non-destructive: it now preserves plain markdown verbatim.
    # That left the limit real and unenforceable. Rotation reaches it without the
    # failure mode that caused the corruption, because it never rewrites a bullet -
    # whole bullets move to the sink and the newest stay.
    "memories/MEMORY.md": {
        "bytes": 2_200,
        "shape": "bullets",
        "sink": "plan/archive/MEMORY_LOG.md",
        "why": "CORE - memory_paths.MEMORY_CHAR_LIMIT",
    },
    "memories/USER.md": {"bytes": 1_375, "shape": "flat", "why": "CORE - memory_paths"},
    "memories/SOUL.md": {"bytes": 1_500, "shape": "flat", "why": "CORE - memory_paths"},
    # --- on demand: not a per-session tax, still has to be readable --------
    "DECISIONS.md": {
        "bytes": 120_000,
        "shape": "entries",
        "sink": "plan/archive/DECISIONS_DETAIL.md",
        "why": "GRAPH - 200,000-byte read limit in graph_index",
    },
    "EVIDENCE_LOG.md": {
        "bytes": 120_000,
        "shape": "entries",
        "sink": "plan/archive/EVIDENCE_SETTLED.md",
        "why": "GRAPH",
    },
    "TASKS.yml": {
        "bytes": 40_000,
        "shape": "entries",
        "sink": "plan/archive/TASKS_DONE.yml",
        "why": "read whole by every planning session",
    },
    "GATES.yml": {"bytes": 32_000, "shape": "flat", "why": "read whole by every planning session"},
    "DOUBTS.md": {
        "bytes": 24_000,
        "shape": "entries",
        "sink": "plan/archive/DOUBTS_RESOLVED.md",
        "why": "read whole by every planning session",
    },
    "CURRENT_STATE.md": {
        "bytes": 24_000,
        "shape": "ledger",
        "sink": "plan/archive/CURRENT_STATE_LOG.md",
        "why": "a state file describes now; history belongs in the log",
    },
    "COMPACT.md": {"bytes": 8_000, "shape": "flat", "why": "compact_context.COMPACT_CHAR_LIMIT"},
}

# Warn before the ceiling rather than at it, so a session sees the wall coming
# while it still has room to land its own writes.
WARN_RATIO = 0.8

# A ledger keeps at least this many entries no matter what the budget says. A
# handoff that fits its ceiling but shows nothing recent has failed at its job.
LEDGER_KEEP_MIN = 3

# The cap that actually mattered on the workspace this was built against. Rotating
# 52 of 77 handoff entries still left 63KB, because a *single* entry had grown to
# ~20KB - one unbroken paragraph of session narrative. Capping the count without
# capping the entry just moves the overage around.
#
# 1,500 bytes is roughly the opening claim plus its consequences: what changed,
# what it blocks, what is next. Everything past that is the argument, and the
# argument reads fine from the sink. The full entry is always written to the sink
# verbatim before the inline copy is trimmed - this trims a *copy*, it does not
# summarize the record.
LEDGER_ENTRY_MAX = 1_500

BACKUP_DIR = ".loop/backups/budget"

# A date anywhere in an `##` heading marks the section as an entry - a record of
# what happened on a day. No date marks it as standing handoff content, which is
# never rotated. Matching the date anywhere rather than only at the start is what
# real files require: alongside `## New 2026-09-04 (/plan-loop) - ...` they carry
# `## What changed most recently - 2026-08-26 (...)` and `## Previous handoff
# (2026-08-24)`, which are entries too, while `## Working rules for this product`
# and `## Next action` are the standing sections that must survive every rotation.
LEDGER_HEADING = re.compile(r"^##\s+.*?(?P<date>\d{4}-\d{2}-\d{2})")
ANY_H2 = re.compile(r"^##\s+")

# Enforcement runs at every closeout, so it has to converge: a second run on an
# already-rotated file must be a no-op. It was not. The pointer written by run 1
# sits below the last heading, so run 2 parsed it as that entry's body, measured
# the file as over by exactly the pointer's length, and rotated one more entry -
# a file that shrank by one entry per closeout forever. The sentinel makes the
# pointer machine-identifiable so it is stripped before measuring, not counted.
POINTER_MARK = "<!-- loop:budget-pointer -->"
POINTER_BLOCK = re.compile(
    re.escape(POINTER_MARK) + r".*?" + re.escape("<!-- /loop:budget-pointer -->") + r"\n?",
    re.S,
)


# ---------------------------------------------------------------------------
# Measuring
# ---------------------------------------------------------------------------


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def measure(workspace: Path) -> list[dict]:
    """Every declared file with its size, ceiling, and standing.

    Missing files are reported as `absent` rather than skipped: a core file that
    vanished is a finding, not a clean bill of health.
    """
    rows: list[dict] = []
    for rel, spec in CEILINGS.items():
        path = workspace / rel
        ceiling = spec["bytes"]
        if not path.is_file():
            rows.append({"file": rel, "size": 0, "ceiling": ceiling, "state": "absent", **spec})
            continue
        size = _size(path)
        if size > ceiling:
            state = "over"
        elif size > ceiling * WARN_RATIO:
            state = "near"
        else:
            state = "ok"
        rows.append({"file": rel, "size": size, "ceiling": ceiling, "state": state, **spec})
    return rows


def core_boot_cost(workspace: Path) -> tuple[int, int]:
    """(actual, budgeted) bytes for the files read at every session start.

    The single number worth watching. Everything else in this module exists to
    keep it from drifting.
    """
    actual = budget = 0
    for rel, spec in CEILINGS.items():
        if not str(spec.get("why", "")).startswith("CORE"):
            continue
        actual += _size(workspace / rel)
        budget += spec["bytes"]
    return actual, budget


# ---------------------------------------------------------------------------
# Ledger enforcement - the shape state_archive.py does not model
# ---------------------------------------------------------------------------


def split_ledger(text: str) -> tuple[str, list[dict]]:
    """(preamble + standing sections, dated entries newest-first-as-written).

    A real handoff interleaves two kinds of `##` section, and telling them apart is
    the whole job:

      `## New 2026-09-04 (/plan-loop) - ...`   dated - an entry, rotatable
      `## Working rules for this product`      undated - standing, never rotated

    An earlier version ended entry capture at any undated heading and let the rest
    fall through to the preamble. On a file where standing sections sit *between*
    entries (which is where they actually accumulate) that swept every later entry
    into the un-rotatable preamble - 52 entries "moved" and the file still measured
    57KB. So every `##` opens a new block, and only the block's own heading decides
    whether it can rotate.
    """
    # A pointer from an earlier run is this module's own bookkeeping, not content.
    # Stripping it here is what makes enforcement converge instead of rotating one
    # more entry on every closeout.
    text = POINTER_BLOCK.sub("", text)

    lines = text.splitlines(keepends=True)
    preamble: list[str] = []
    blocks: list[dict] = []
    current: dict | None = None

    for line in lines:
        if ANY_H2.match(line):
            dated = LEDGER_HEADING.match(line)
            current = {
                "date": dated.group("date") if dated else None,
                "standing": dated is None,
                "lines": [line],
            }
            blocks.append(current)
            continue
        (current["lines"] if current else preamble).append(line)

    for block in blocks:
        block["text"] = "".join(block["lines"])

    # Standing sections keep their relative order and ride with the preamble, so a
    # rotation never reorders the part of the file a human maintains by hand.
    head = "".join(preamble) + "".join(b["text"] for b in blocks if b["standing"])
    return head, [b for b in blocks if not b["standing"]]


BULLET_START = re.compile(r"^-\s+\S")


def split_bullets(text: str) -> tuple[str, list[dict]]:
    """(head, top-level bullets newest-first) - the shape `memories/MEMORY.md` uses.

    Memory is not a section-per-entry file; it is one `## Recent` heading over a run
    of `- **2026-09-06 ...**` bullets, each carrying its continuation lines. Same
    growth pattern as a handoff ledger, different syntax, so it needs its own
    splitter and nothing else.

    A `##` heading ends the bullet run and joins the head, which keeps hand-written
    sections (and the file's own warnings) out of rotation.
    """
    text = POINTER_BLOCK.sub("", text)
    lines = text.splitlines(keepends=True)
    head: list[str] = []
    entries: list[dict] = []
    current: dict | None = None

    for line in lines:
        if ANY_H2.match(line) or line.startswith("# "):
            current = None
            head.append(line)
            continue
        if BULLET_START.match(line):
            found = re.search(r"\d{4}-\d{2}-\d{2}", line)
            current = {"date": found.group(0) if found else None, "lines": [line]}
            entries.append(current)
            continue
        (current["lines"] if current else head).append(line)

    for entry in entries:
        entry["text"] = "".join(entry["lines"])
    return "".join(head), entries


SPLITTERS = {"ledger": split_ledger, "bullets": split_bullets}


def trim_entry(entry: dict, max_bytes: int = LEDGER_ENTRY_MAX) -> tuple[str, bool]:
    """(inline text, was_trimmed) for one entry.

    The heading is never cut - it is what makes the entry findable. The body is cut
    at the last sentence boundary that fits, so the inline copy always ends on a
    complete thought rather than mid-clause.
    """
    lines = entry["lines"]
    heading, body = lines[0], "".join(lines[1:])
    room = max_bytes - len(heading)
    if len(body) <= room or room <= 0:
        return entry["text"], False

    cut = body[:room]
    # Prefer a paragraph break, then a sentence end, then a word - in that order,
    # and only if the boundary is not so early that the entry says nothing.
    for sep in ("\n\n", ". ", " "):
        at = cut.rfind(sep)
        if at > room * 0.4:
            cut = cut[: at + (len(sep) if sep == ". " else 0)]
            break
    return heading + cut.rstrip() + " [...]\n", True


def plan_ledger(
    text: str,
    ceiling: int,
    keep_min: int = LEDGER_KEEP_MIN,
    entry_max: int = LEDGER_ENTRY_MAX,
    shape: str = "ledger",
) -> dict:
    """Which entries stay inline, which move to the sink, which get trimmed inline.

    Budget is spent newest-first: standing sections are non-negotiable, then entries
    are kept while they fit. `keep_min` overrides the ceiling, because a handoff
    showing nothing recent has failed even if it is small.

    Every kept entry is capped at `entry_max`. An entry longer than that is written
    to the sink in full and left inline as its heading plus opening - so the ledger
    stays a scannable index of recent work, and the full record is one file away.
    """
    head, entries = SPLITTERS[shape](text)
    if not entries:
        return {"head": head, "keep": [], "move": [], "sink_writes": [], "trimmed": 0, "entries": 0}

    used = len(head)
    keep: list[dict] = []
    trimmed = 0
    for index, entry in enumerate(entries):
        inline, was_trimmed = trim_entry(entry, entry_max)
        if index >= keep_min and used + len(inline) > ceiling:
            break
        entry = {**entry, "inline": inline}
        keep.append(entry)
        used += len(inline)
        trimmed += was_trimmed

    move = entries[len(keep) :]
    # A trimmed entry's full text is still only inline-truncated, so the sink has to
    # receive it too - otherwise trimming would be the one lossy path in the module.
    overflow = [e for e in keep if e["inline"] != e["text"]]
    return {
        "head": head,
        "keep": keep,
        "move": move,
        "sink_writes": overflow + move,
        "trimmed": trimmed,
        "entries": len(entries),
    }


def _pointer(sink_rel: str, plan: dict) -> str:
    """The line left where the moved entries were.

    Without this a reader cannot tell whether the ledger is short because nothing
    happened or because it was rotated - and cannot tell that a `[...]` entry has
    a full text somewhere.
    """
    parts = []
    if plan["move"]:
        oldest, newest = plan["move"][-1]["date"], plan["move"][0]["date"]
        parts.append(f"{len(plan['move'])} earlier entries ({oldest} to {newest}) moved")
    if plan["trimmed"]:
        parts.append(f"{plan['trimmed']} entry(s) above marked `[...]` continue")
    return (
        f"\n{POINTER_MARK}\n\n---\n\n_{' and '.join(parts)} in `{sink_rel}` - full text, "
        f"nothing summarized. Sessions are also searchable with `loop session --query <term>`._\n"
        f"\n<!-- /loop:budget-pointer -->\n"
    )


def _backup(workspace: Path, path: Path) -> Path:
    """Timestamped copy before any rewrite. Same convention memory_curator uses."""
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = workspace / BACKUP_DIR / f"{path.stem}-{stamp}{path.suffix}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, dest)
    return dest


def enforce_ledger(workspace: Path, rel: str, spec: dict, *, apply: bool) -> dict:
    """Bring one dated ledger under its ceiling by moving whole entries out."""
    path = workspace / rel
    result = {"file": rel, "action": "none", "before": _size(path), "after": _size(path), "moved": 0}
    if not path.is_file():
        result["action"] = "absent"
        return result

    text = path.read_text(encoding="utf-8", errors="ignore")
    shape = spec.get("shape", "ledger")
    plan = plan_ledger(text, spec["bytes"], shape=shape)
    if not plan["sink_writes"]:
        result["action"] = "within-ceiling" if len(text) <= spec["bytes"] else "no-rotatable-entries"
        return result

    sink_rel = spec["sink"]
    new_text = plan["head"].rstrip("\n") + "\n\n"
    new_text += "\n\n".join(entry["inline"].strip("\n") for entry in plan["keep"])
    new_text += "\n" + _pointer(sink_rel, plan)

    # Convergence backstop. Rebuilding normalizes blank lines between sections, so a
    # file that is already inside its ceiling could still differ from its rebuild by
    # a few newlines - and rewrite itself, and back up, at every single closeout.
    # If the only difference is this module's own formatting, there is nothing to do.
    if POINTER_BLOCK.sub("", new_text).strip() == POINTER_BLOCK.sub("", text).strip():
        result["action"] = "stable"
        return result

    result.update(
        action="rotate",
        moved=len(plan["move"]),
        kept=len(plan["keep"]),
        trimmed=plan["trimmed"],
        after=len(new_text.encode("utf-8")),
        sink=sink_rel,
    )
    if not apply:
        return result

    # Append to the sink before shrinking the source: the archive is never the
    # thing that is lost. Same ordering rule as state_archive._append_archive.
    # `sink_writes` includes entries that stay inline in trimmed form, so the full
    # text of every entry this run touches lands here verbatim.
    sink = workspace / sink_rel
    sink.parent.mkdir(parents=True, exist_ok=True)
    header = f"# {Path(rel).stem} - full entries\n\nFull text of entries `{rel}` carries in trimmed or rotated form.\n"
    existing = sink.read_text(encoding="utf-8", errors="ignore") if sink.is_file() else header
    stamp = datetime.now(timezone.utc).date().isoformat()
    block = f"\n\n<!-- rotated {stamp} -->\n\n" + "\n".join(
        e["text"].rstrip("\n") for e in plan["sink_writes"]
    )
    sink.write_text(existing.rstrip("\n") + block + "\n", encoding="utf-8")

    result["backup"] = str(_backup(workspace, path).relative_to(workspace))
    path.write_text(new_text, encoding="utf-8")
    return result


def enforce(workspace: Path, *, apply: bool) -> list[dict]:
    """Enforce every ledger that is over. Entry-shaped files defer to `loop archive`."""
    results = []
    for row in measure(workspace):
        if row["state"] != "over":
            continue
        if row["shape"] in SPLITTERS:
            results.append(enforce_ledger(workspace, row["file"], row, apply=apply))
        else:
            results.append(
                {
                    "file": row["file"],
                    "action": "defer",
                    "before": row["size"],
                    "after": row["size"],
                    "hint": "loop archive" if row["shape"] == "entries" else "manual - no block structure",
                }
            )
    return results


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

MARK = {"ok": "ok  ", "near": "NEAR", "over": "OVER", "absent": "--  "}


def render_report(workspace: Path) -> str:
    rows = measure(workspace)
    out = [f"State budget - {workspace}", ""]
    out.append(f"{'':4}  {'size':>9}  {'ceiling':>9}  {'use':>5}  file")
    for row in sorted(rows, key=lambda r: (r["state"] != "over", r["state"] != "near", r["file"])):
        pct = f"{100 * row['size'] // row['ceiling']}%" if row["ceiling"] else "-"
        out.append(f"{MARK[row['state']]}  {row['size']:>9,}  {row['ceiling']:>9,}  {pct:>5}  {row['file']}")

    actual, budget = core_boot_cost(workspace)
    out += [
        "",
        f"Session boot (core read order): {actual:,} bytes (~{actual // 4:,} tokens) "
        f"against a {budget:,}-byte budget",
    ]
    over = [r for r in rows if r["state"] == "over"]
    if over:
        out.append("")
        out.append(f"{len(over)} file(s) over ceiling:")
        for row in over:
            out.append(f"  {row['file']}: {row['size'] - row['ceiling']:,} bytes over - {row['why']}")
        ledgers = [r for r in over if r["shape"] == "ledger"]
        entries = [r for r in over if r["shape"] == "entries"]
        out.append("")
        if ledgers:
            out.append("  Fix: loop budget --enforce   (rotates dated entries to plan/archive/)")
        if entries:
            out.append("  Fix: loop archive            (compacts settled entries in place)")
    else:
        out.append("\nEvery declared file is inside its ceiling.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    console_utf8()
    parser = argparse.ArgumentParser(description="Check and enforce canonical state file ceilings.")
    parser.add_argument("--workspace")
    parser.add_argument("--enforce", action="store_true", help="Rotate ledgers that are over ceiling.")
    parser.add_argument("--dry-run", action="store_true", help="With --enforce, report the change without writing.")
    args = parser.parse_args(argv)

    workspace = resolve_workspace(args.workspace)

    if not args.enforce:
        print(render_report(workspace))
        return 1 if any(r["state"] == "over" for r in measure(workspace)) else 0

    apply = not args.dry_run
    results = enforce(workspace, apply=apply)
    if not results:
        print("Nothing over ceiling.")
        return 0
    print("Enforcing state budget" + ("" if apply else " (dry run)"))
    for row in results:
        if row["action"] == "rotate":
            print(
                f"  {row['file']}: {row['before']:,} -> {row['after']:,} bytes "
                f"({row['moved']} entries moved to {row['sink']}, {row['kept']} kept)"
            )
            if row.get("backup"):
                print(f"      backup: {row['backup']}")
        elif row["action"] == "defer":
            print(f"  {row['file']}: {row['before']:,} bytes - run `{row['hint']}`")
        else:
            print(f"  {row['file']}: {row['action']}")
    if apply:
        actual, budget = core_boot_cost(workspace)
        print(f"\nSession boot now {actual:,} bytes (~{actual // 4:,} tokens) against {budget:,}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
