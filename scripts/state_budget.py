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

# The memory ceilings live in `memory_paths` and are read by `memory_curator`.
# They were also written out here as literals with a comment claiming they came
# from there - two declarations of one number, and `SOUL_CHAR_LIMIT` was the copy
# nobody read. Importing them makes the comment true and leaves one place to change.
from memory_paths import MEMORY_CHAR_LIMIT, SOUL_CHAR_LIMIT, USER_CHAR_LIMIT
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
    "plan/main_plan.md": {"bytes": 24_000, "shape": "flat", "why": "on demand - strategy sections are in plan/main_plan/"},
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
        "bytes": MEMORY_CHAR_LIMIT,
        "shape": "bullets",
        "sink": "plan/archive/MEMORY_LOG.md",
        "why": "on demand - memory_paths.MEMORY_CHAR_LIMIT",
    },
    "memories/USER.md": {"bytes": USER_CHAR_LIMIT, "shape": "flat", "why": "on demand - memory_paths"},
    "memories/SOUL.md": {"bytes": SOUL_CHAR_LIMIT, "shape": "flat", "why": "on demand - memory_paths"},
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
    # Scope-level only. At the workspace root this duplicated HANDOFF.md - 50% of
    # its sentences were verbatim the same - and is retired to
    # plan/archive/CURRENT_STATE_LOG.md. A scope's own copy overlaps its HANDOFF by
    # 0-4%, so it carries real state and keeps this ceiling.
    "CURRENT_STATE.md": {
        "bytes": 24_000,
        "shape": "ledger",
        "sink": "plan/archive/CURRENT_STATE_LOG.md",
        "why": "scope state file; history belongs in the log",
    },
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
    import loop_write

    rows: list[dict] = []
    one_record = loop_write.in_record(workspace / "TASKS.yml")
    for rel, spec in CEILINGS.items():
        path = workspace / rel
        if one_record and rel == "TASKS.yml":
            # The record holds the tasks and every line about them. Nothing rotates it: finished entries move
            # to the archive file at a session start, so only what is open counts here.
            spec = {"bytes": loop_write.RECORD_BUDGET, "shape": "record", "why": "the one record: open work only"}
        elif one_record and rel in (*loop_write.OLD, "plan/SESSION_MANIFEST.md"):
            continue  # not files in this layout: their absence is not a finding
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
    import loop_write

    one_record = loop_write.in_record(workspace / "TASKS.yml")
    actual = budget = 0
    for rel, spec in CEILINGS.items():
        if not str(spec.get("why", "")).startswith("CORE"):
            continue
        if one_record and rel in (*loop_write.OLD, "plan/SESSION_MANIFEST.md"):
            continue  # not files in this layout: the page a session start prints takes their place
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


RULE_MARK = re.compile(r"\[(?:rule|constraint)\]|\*\*(?:rule|constraint):\*\*", re.I)


def is_rule(entry: dict) -> bool:
    """An entry whose first line types it as a rule or constraint."""
    lines = entry.get("lines") or [""]
    return bool(RULE_MARK.search(lines[0]))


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
    # A rule needs its exact wording to stay enforceable; an episode does not. Treating
    # both alike kept 53% of safety rules after one compaction round and 10% after five,
    # where type-aware retention kept 96% (arXiv:2608.22752). So an entry typed `[rule]`
    # or `[constraint]` is standing: never rotated to the sink, never trimmed.
    rules = [e for e in entries if is_rule(e)]
    if rules:
        entries = [e for e in entries if not is_rule(e)]
        head = head.rstrip("\n") + "\n" + "".join(e["text"] for e in rules)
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
                    "hint": ("run `loop archive`" if row["shape"] == "entries" else
                             "run `loop archive` for what is finished; what stays is open work, which "
                             "`loop entry --open` lists: close or split it" if row["shape"] == "record" else
                             "no command shortens it: it is edited by hand"),
                }
            )
    return results


# ---------------------------------------------------------------------------
# Splitting a plan - progressive disclosure for the one file that cannot rotate
# ---------------------------------------------------------------------------

# `plan/main_plan.md` measured 45,265 bytes and is read at every session start -
# 11.3K tokens, more than half the whole boot cost after the ledgers were fixed.
# It cannot rotate: a plan has no "oldest entry", every section is current.
#
# But it does not need to be read whole. Its own §3 is titled "The honest position
# (read this before any planning session)" - the document already distinguishes
# what every session needs from what only a strategy session needs. §7 Architecture
# alone was 11,980 bytes; §4-§11 (go-to-market, Ontario strategy, deployment,
# module roadmap, success measures, open questions) were ~23KB that a session
# fixing a bug never opens.
#
# So: keep the front sections that fit the ceiling, move each remaining section to
# its own file under `plan/main_plan/`, and leave an index line naming what each
# one holds. A file is the unit of progressive disclosure - the same shape
# `skills/plan-loop/SKILL.md` already uses for its phases, and the reason that skill
# costs one phase per session instead of all seven.
#
# Front-first, not newest-first: in a plan, order is meaning. The summary is at the
# top and the reference material is behind it.
#
# This is a one-time structural migration of a human-authored document, so it is
# never part of an automatic closeout - it runs only when asked.

PLAN_SPLIT_DIR = "plan/main_plan"

SECTION_HEADING = re.compile(r"^##\s+(?P<title>.+?)\s*$")


def _slug(title: str) -> str:
    """`## 7. Architecture - master-level constraints` -> `07-architecture`."""
    text = title.strip().lower()
    number = re.match(r"(\d+)[.)]\s*", text)
    prefix = f"{int(number.group(1)):02d}-" if number else ""
    if number:
        text = text[number.end():]
    text = re.split(r"\s+[-—:]\s+", text)[0]
    words = re.findall(r"[a-z0-9]+", text)[:4]
    # A slug ending in a preposition reads as truncated ("success-measures-for-the"),
    # so trailing filler is dropped rather than carried.
    filler = {"for", "the", "a", "an", "and", "of", "to", "in", "on", "with", "next"}
    while words and words[-1] in filler:
        words.pop()
    return (prefix + "-".join(words)).strip("-") or "section"


def plan_split(text: str, ceiling: int) -> dict:
    """(kept front sections, sections to move out) for a plan document.

    The preamble and every section that fits stay inline. Everything past the
    ceiling becomes its own file. Nothing is rewritten - a section moves whole.
    """
    lines = text.splitlines(keepends=True)
    preamble: list[str] = []
    sections: list[dict] = []
    current: dict | None = None

    for line in lines:
        heading = SECTION_HEADING.match(line)
        if heading:
            current = {"title": heading.group("title"), "lines": [line]}
            sections.append(current)
            continue
        (current["lines"] if current else preamble).append(line)

    for section in sections:
        section["text"] = "".join(section["lines"])
        section["slug"] = _slug(section["title"])

    head = "".join(preamble)
    used = len(head)
    keep: list[dict] = []
    for index, section in enumerate(sections):
        size = len(section["text"])
        # The first section always stays: a plan whose opening is behind a link is
        # not a plan, it is a table of contents.
        if index == 0 or used + size <= ceiling:
            keep.append(section)
            used += size
        else:
            break
    return {"head": head, "keep": keep, "move": sections[len(keep):], "sections": len(sections)}


def split_plan_file(workspace: Path, rel: str = "plan/main_plan.md", *, apply: bool) -> dict:
    """Split one plan document into a front page plus on-trigger section files."""
    path = workspace / rel
    ceiling = CEILINGS.get(rel, {}).get("bytes", 24_000)
    result = {"file": rel, "action": "none", "before": _size(path), "after": _size(path), "moved": 0}
    if not path.is_file():
        result["action"] = "absent"
        return result

    text = path.read_text(encoding="utf-8", errors="ignore")
    plan = plan_split(text, ceiling)
    if not plan["move"]:
        result["action"] = "within-ceiling" if len(text) <= ceiling else "one-section-document"
        return result

    index = ["", f"## Sections held in `{PLAN_SPLIT_DIR}/`", ""]
    for section in plan["move"]:
        index.append(
            f"- **{section['title']}** - `{PLAN_SPLIT_DIR}/{section['slug']}.md` "
            f"({len(section['text']):,} B)"
        )
    index += [
        "",
        "_Read a section file when the work is about it. Every section is complete and",
        "unedited in its own file; nothing here was summarized._",
        "",
    ]

    new_text = plan["head"].rstrip("\n") + "\n\n"
    new_text += "\n".join(s["text"].rstrip("\n") for s in plan["keep"])
    new_text += "\n" + "\n".join(index)

    result.update(
        action="split",
        moved=len(plan["move"]),
        kept=len(plan["keep"]),
        after=len(new_text.encode("utf-8")),
        files=[f"{PLAN_SPLIT_DIR}/{s['slug']}.md" for s in plan["move"]],
    )
    if not apply:
        return result

    out_dir = workspace / PLAN_SPLIT_DIR
    out_dir.mkdir(parents=True, exist_ok=True)
    for section in plan["move"]:
        target = out_dir / f"{section['slug']}.md"
        body = section["text"].rstrip("\n")
        # Promote the section heading to the file's title so the file reads as a
        # document rather than a fragment, and point back at the plan it came from.
        body = re.sub(r"^##\s+", "# ", body, count=1)
        target.write_text(f"{body}\n\n---\n\n_Section of `{rel}`._\n", encoding="utf-8")

    result["backup"] = str(_backup(workspace, path).relative_to(workspace))
    path.write_text(new_text, encoding="utf-8")
    return result


# ---------------------------------------------------------------------------
# Sprawl - the count budget, not the size budget
# ---------------------------------------------------------------------------

# Capping file *size* does nothing about file *count*. On the workspace this was
# built against, `plan/` held 49 top-level markdown files, 14 of them untouched for
# over a week: a 23.9KB CAPABILITY_LIMITS.md, a 16.7KB EVIDENCE_DEBT.md, an
# AUDIT_2026-08-29.md, two OUTREACH_*.md. Each was a command that analysed
# something, wrote a report, and left it behind as permanent state.
#
# `docs/SKILL_CONTRACT.md` now says a one-shot report is not durable state. That
# sentence is prose with no enforcement, which is exactly the arrangement that let
# DECISIONS.md reach 220KB while carrying its own written warning to compact at
# 180KB. This is the check that makes the rule observable.
#
# It only ever reports. Deleting a document a human may have written by hand is not
# a call a closeout gets to make - the output is a list to judge, not an action.

SPRAWL_DIR = "plan"

# Age turned out to be a bad signal and is kept only to describe a finding, never
# to make one. On the workspace this was built against, fourteen `plan/*.md` files
# were untouched for over a week and every one of them was live: HANDOFF says "read
# CAPABILITY_LIMITS.md before touching row 12", CRITICAL_PATH names OUTREACH_JANE.md
# as a committed action's draft, DOUBTS resolutions cite ID_REDIRECT.md. A file is
# quiet because its area of the plan is quiet. Quiet is not abandoned.
#
# What does mean something is that *nothing points at it*. A report no live file
# references cannot be reached by a session that did not already know it existed,
# whatever its mtime.
STALE_DAYS = 14

# Files the loop itself owns: generated views, bootstrap inputs, and the canonical
# plan surface. They are allowed to sit untouched - being quiet is not evidence
# against a file whose whole job is to be there when a trigger fires.
SPRAWL_EXEMPT = {
    "main_plan.md",
    "README.md",
    "IDEA.md",
    "PRODUCT_MAP.md",
    "PLAN_BOOTSTRAP.md",
    "PLAN_SCALE.md",
    "SESSION_MANIFEST.md",
    "SESSION_RECALL.md",
    "SESSION_CLOSEOUT.md",
    "MEMORY_REVIEW.md",
    "BUILD_CONTEXT.md",
    "ULTRAPLAN_STATUS.md",
    "RECONCILE_REPORT.md",
    "PROD-GAP.md",
    "RETIRED.md",
    "STRUCTURE.md",
    "CRITICAL_PATH.md",
}


def _referenced_names(workspace: Path, skip: Path) -> set[str]:
    """Every filename mentioned by some other *live* file.

    `plan/archive/` is excluded on purpose: a reference that survives only in
    archived material is a record that the file once mattered, not evidence that
    the current plan still reaches it.
    """
    seen: set[str] = set()
    roots = [workspace / SPRAWL_DIR, workspace / "memories", workspace]
    for root in roots:
        if not root.is_dir():
            continue
        pattern = "**/*" if root.name == SPRAWL_DIR else "*"
        for path in root.glob(pattern):
            if not path.is_file() or path == skip:
                continue
            if "archive" in path.parts:
                continue
            if path.suffix not in (".md", ".yml", ".yaml", ".json"):
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            seen.update(re.findall(r"[A-Za-z0-9_.-]+\.(?:md|yml|yaml)", text))
    return seen


def sprawl(workspace: Path, *, stale_days: int = STALE_DAYS) -> list[dict]:
    """Top-level `plan/*.md` files nothing live points at.

    A referenced file is never reported however old it is. Age only splits the
    unreferenced into `abandoned` (old enough that nobody is coming back for it)
    and `unlinked` (written recently and not wired up yet - which is a normal state
    mid-session, so it is reported more softly).
    """
    plan_dir = workspace / SPRAWL_DIR
    if not plan_dir.is_dir():
        return []

    now = datetime.now(timezone.utc).timestamp()
    rows: list[dict] = []
    for path in sorted(plan_dir.glob("*.md")):
        if path.name in SPRAWL_EXEMPT or path.name.startswith(("step_", "AUTO_")):
            continue
        try:
            age_days = int((now - path.stat().st_mtime) / 86_400)
        except OSError:
            continue
        if path.name in _referenced_names(workspace, skip=path):
            continue
        referenced = False
        rows.append(
            {
                "file": f"{SPRAWL_DIR}/{path.name}",
                "size": _size(path),
                "age_days": age_days,
                "referenced": referenced,
                "verdict": "abandoned" if age_days >= stale_days else "unlinked",
            }
        )
    return rows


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
    import loop_write

    if loop_write.in_record(workspace / "TASKS.yml"):
        out.append("  plus the page `loop session-start` prints, which is no file: where the work stands, the task in "
                   "hand, what blocks it")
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
        if any(r["shape"] == "record" for r in over):
            out.append("  Fix: loop archive            (moves what is finished to TASKS_ARCHIVE.yml); what stays is "
                       "open work: `loop entry --open` lists it, close or split it")
    else:
        out.append("\nEvery declared file is inside its ceiling.")


    loose = sprawl(workspace)
    if loose:
        abandoned = [r for r in loose if r["verdict"] == "abandoned"]
        out += ["", f"File sprawl - {len(loose)} top-level `{SPRAWL_DIR}/` file(s) worth judging:", ""]
        for row in sorted(loose, key=lambda r: (r["verdict"] != "abandoned", -r["size"])):
            note = {
                "abandoned": f"nothing live references it, untouched {row['age_days']}d",
                "unlinked": "nothing live references it yet",
            }[row["verdict"]]
            out.append(f"  {row['size']:>7,} B  {row['age_days']:>4}d  {row['file']}  - {note}")
        if abandoned:
            out += [
                "",
                f"  The {len(abandoned)} marked abandoned read as one-shot reports left behind as",
                "  permanent state. Fold each into the canonical file it affects, or delete it.",
                "  Nothing is removed automatically - a human may have written it.",
            ]
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    console_utf8()
    parser = argparse.ArgumentParser(description="Check and enforce canonical state file ceilings.")
    parser.add_argument("--workspace")
    parser.add_argument("--enforce", action="store_true", help="Rotate ledgers that are over ceiling.")
    parser.add_argument(
        "--split-plan",
        action="store_true",
        help="One-time: split plan/main_plan.md into a front page plus on-trigger section files.",
    )
    parser.add_argument("--dry-run", action="store_true", help="With --enforce, report the change without writing.")
    args = parser.parse_args(argv)

    workspace = resolve_workspace(args.workspace)

    if args.split_plan:
        result = split_plan_file(workspace, apply=not args.dry_run)
        if result["action"] != "split":
            print(f"plan/main_plan.md: {result['action']}")
            return 0
        print("Splitting plan/main_plan.md" + ("" if not args.dry_run else " (dry run)"))
        print(f"  {result['before']:,} -> {result['after']:,} bytes, {result['kept']} section(s) kept inline")
        for name in result["files"]:
            print(f"    -> {name}")
        if result.get("backup"):
            print(f"  backup: {result['backup']}")
        return 0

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
            print(f"  {row['file']}: {row['before']:,} bytes - {row['hint']}")
        else:
            print(f"  {row['file']}: {row['action']}")
    if apply:
        actual, budget = core_boot_cost(workspace)
        print(f"\nSession boot now {actual:,} bytes (~{actual // 4:,} tokens) against {budget:,}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
