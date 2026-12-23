#!/usr/bin/env python3
"""Apply safe product-workspace migrations as Loop Engineering OS evolves.

Shows what would change and changes nothing until `--apply`. Version 10 puts each scope's separate files
(`DECISIONS.md`, `EVIDENCE_LOG.md`, `DOUBTS.md`, `GATES.yml`, `HANDOFF.md` and a plain `TASKS.yml`) into its one
record, `TASKS.yml` and `TASKS_ARCHIVE.yml` (`task_file.py`). `loop update` never applies it: the owner of a
workspace does, after reading the dry run.

    loop migrate workspace                         what would change; nothing is written
    loop migrate workspace --apply                 convert; the originals go into one zip outside the workspace
    loop migrate workspace --restore <zip>         put the files of a conversion back
    loop migrate workspace --plan-moves <file>     move the plan documents a person approved (`from -> to` lines)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
import zipfile
from collections import Counter
from dataclasses import dataclass, field, replace
from datetime import date, datetime
from pathlib import Path
from typing import Callable

import loop_write as lw
import task_file as tf
from workspace_utils import ROOT, resolve_workspace


VERSION_FILE = ".loop-workspace-version"
CURRENT_WORKSPACE_VERSION = 9  # what `loop update` brings a workspace to by itself
LAYOUT_VERSION = 10  # one record per scope: applied by the owner of a workspace, never by an update
SeedFile = Callable[[Path, str, str], str | None]
Migration = Callable[[Path, SeedFile], list[str]]


def load_version(workspace: Path) -> int:
    path = workspace / VERSION_FILE
    if not path.exists():
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get("version", 0))


def save_version(workspace: Path, version: int) -> None:
    path = workspace / VERSION_FILE
    path.write_text(json.dumps({"version": version, "updated": date.today().isoformat()}, indent=2) + "\n", encoding="utf-8")


def apply_workspace_v8(
    workspace: Path, seed: SeedFile
) -> list[str]:
    """Bring any workspace at versions 0-7 to the current canonical layout."""
    results: list[str] = []
    from memory_paths import ensure_memory_layout

    results.extend(f"{key}: {value}" for key, value in ensure_memory_layout(workspace, minimal=True).items())

    main_src = workspace / "main_plan.md"
    main_dest = workspace / "plan" / "main_plan.md"
    if main_src.exists() and not main_dest.exists():
        main_dest.parent.mkdir(parents=True, exist_ok=True)
        main_src.rename(main_dest)
        results.append("moved main_plan.md -> plan/main_plan.md")
    elif main_src.exists():
        results.append("both main_plan.md and plan/main_plan.md exist - review the root copy manually")

    root_mem = workspace / "MEMORY.md"
    canonical_mem = workspace / "memories" / "MEMORY.md"
    if root_mem.exists():
        if not canonical_mem.exists():
            canonical_mem.parent.mkdir(parents=True, exist_ok=True)
            root_mem.rename(canonical_mem)
            results.append("moved root MEMORY.md -> memories/MEMORY.md")
        elif root_mem.read_text(encoding="utf-8", errors="ignore").strip() == canonical_mem.read_text(
            encoding="utf-8", errors="ignore"
        ).strip():
            root_mem.unlink()
            results.append("removed root MEMORY.md (exact duplicate of memories/MEMORY.md)")
        else:
            backup = workspace / "memories" / "MEMORY.root-legacy.md"
            if backup.exists():
                results.append("root MEMORY.md differs from canonical and backup already exists - review manually")
            else:
                root_mem.rename(backup)
                results.append("preserved divergent root MEMORY.md as memories/MEMORY.root-legacy.md")

    startup = workspace / "STARTUP_MEMORY.md"
    if startup.exists():
        destination = workspace / "memories" / "STARTUP_MEMORY.md"
        if destination.exists():
            results.append("STARTUP_MEMORY.md exists in both places - review manually")
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            startup.rename(destination)
            results.append("moved legacy STARTUP_MEMORY.md -> memories/STARTUP_MEMORY.md")
    return results


def apply_workspace_v9(workspace: Path, seed: SeedFile) -> list[str]:
    """Retire `state.db`: copy its session rows to `.loop/sessions-legacy.jsonl`, move it aside.

    A database that cannot be read stays where it is and `loop doctor` warns; the
    migration still completes, because a later session start retries the export.
    """
    from state_db_export import export

    result = export(workspace)
    if result["status"] == "none":
        return ["state.db: none to export"]
    return [result["message"]]


def migrations() -> list[tuple[int, str, Migration]]:
    return [
        (8, "organize_memory_layout", apply_workspace_v8),
        (9, "retire_state_db", apply_workspace_v9),
    ]


def seed_file_if_missing(workspace: Path, relative_path: str, source_relative: str) -> str | None:
    target = workspace / relative_path
    if target.exists():
        return None
    source = ROOT / source_relative
    if not source.exists():
        return f"missing source template for {relative_path}"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    return f"created {relative_path}"


# -------------------------------------------------------------------- version 10: one record per scope


class MigrationError(RuntimeError):
    """The conversion would change what a command reads, or a file is in its way. Nothing is left changed."""


NOTE_FILES = {"DECISIONS.md": "decisions", "EVIDENCE_LOG.md": "evidence", "DOUBTS.md": "doubts"}
# Reports and logs a command writes again, or prints where a workspace keeps one record.
GENERATED = ("STATUS.md", "DOCTOR.md", "SYNC_REPORT.md", "RELEASE_CHECK.md", ".ai/SESSION_LOG.md",
             "plan/SESSION_MANIFEST.md", "plan/BUILD_CONTEXT.md")
MANIFEST = "loop-migration.json"
FIELD = re.compile(r"^[-*]\s+\*\*(?P<key>[^:*]+):?\*\*:?[ \t]*(?P<value>.*)$")
STATUS_MAX = 80
REPLACED = re.compile(r"superseded\b.{0,80}?by\s+[`\"']?(?P<by>[A-Z][A-Z0-9-]*\d+)", re.I)
HANDOFF_HEAD = re.compile(r"^##\s+(?:New\s+)?(?P<date>\d{4}-\d{2}-\d{2})(?:\s*\((?P<command>[^)]*)\))?"
                          r"[\s:\u2013\u2014-]*(?P<what>.*)$")
URL = re.compile(r"https?://[^\s)>\]\"']+")
CONFIDENCE = re.compile(r"(?i)confidence:?\*{0,2}:?\s*([a-z-]+)")
NOTHING = "(nothing was written under this id)"


@dataclass
class Line:
    """One old entry as the line the record keeps."""

    kind: str
    id: str
    text: str
    source: str  # the old entry's own text: what it names is read from here
    on: str = ""  # what its own `Task` field says
    task: str = ""  # the task of its scope it is written on; "" for the scope's own list
    long: bool = False
    bare: bool = False  # it had no decision, finding or question field: its title is the line
    unread: bool = False  # a heading in DOUBTS.md the question parser never read as a question
    left: list[str] = field(default_factory=list)  # names of fields the line does not keep


def scope_roots(workspace: Path) -> list[Path]:
    """The workspace and each scope folder under `plan/products/`: every place a record is kept."""
    products = Path(workspace) / "plan" / "products"
    found = [p for p in sorted(products.glob("*")) if p.is_dir() and not lw.is_link(p.lstat())] if products.is_dir() else []
    return [Path(workspace), *found]


def _rel(workspace: Path, path: Path) -> str:
    return "." if path == workspace else path.relative_to(workspace).as_posix()


def old_files(root: Path) -> dict[str, str]:
    """The files of one scope this conversion reads, by name: every separate ledger and the handoff. A `TASKS.yml`
    that is a record already is not one of them."""
    out: dict[str, str] = {}
    for name in lw.OLD:
        path = root / name
        try:
            if not path.is_file() or lw.is_link(path.lstat()):
                continue
            text = lw.decode(path.read_bytes())
        except OSError:
            continue
        if name == tf.OPEN_FILE and tf.is_record(text):
            continue
        out[name] = text
    return out


# ------------------------------------------------------------------------------- one old entry, one line


def _fields(text: str) -> list[tuple[str, str, str]]:
    """The `- **Key:** value` lines of one old entry: the key in lower case, the value on the field's own line,
    and the value with the indented lines that continue it."""
    out: list[list] = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        found = FIELD.match(stripped)
        if found:
            out.append([" ".join(found.group("key").lower().split()), found.group("value").strip(), [found.group("value")]])
            inside = True
        elif inside and stripped and line[:1] in " \t" and not stripped.startswith("#"):
            out[-1][2].append(stripped)
        else:
            inside = False
    return [(key, first, " ".join(" ".join(parts).split())) for key, first, parts in out]


class _Old:
    """One old entry's fields, and which of them its line keeps."""

    def __init__(self, text: str) -> None:
        self.fields = _fields(text)
        self.kept: set[int] = set()

    def _hits(self, names: tuple[str, ...], exact: bool, only: bool = False) -> list[int]:
        def named(key: str) -> bool:
            if only:
                return key in names or any(key.startswith(name + " (") for name in names)
            if exact:
                return key in names or any(key.startswith(name + " ") for name in names)
            return key.startswith(names)

        hits = [i for i, row in enumerate(self.fields) if named(row[0])]
        self.kept.update(hits)
        return hits

    def words(self, *names: str) -> str:
        """What the entry says: the field named so and no more (`Decision`, `Decision (2026-12-01)`). Only when no
        field is, the first whose name opens with one of these. `Decision drivers` or `Decision date` written above
        `Decision` is not the decision."""
        return self.take(*names, only=True) or self.take(*names)

    def take(self, *names: str, exact: bool = False, last: bool = False, own_line: bool = False, only: bool = False) -> str:
        """The value of the field one of these names opens (`exact`: the name itself, or the name and a remark;
        `only`: the name itself, or the name and a remark in brackets). `last`: the last one written wins, as the
        question parser has it; without it, the first that says something. `own_line`: only what stands on the
        field's own line, which is all the parsers read."""
        hits = self._hits(names, exact, only)
        if not hits:
            return ""
        if last:
            _, first, whole = self.fields[hits[-1]]
            return first if own_line else whole
        return next(((first if own_line else whole) for _, first, whole in (self.fields[i] for i in hits)
                     if (first if own_line else whole)), "")

    def every(self, *names: str) -> list[str]:
        """What stands on the own line of every field with exactly one of these names."""
        return [self.fields[i][1] for i in self._hits(names, True) if self.fields[i][1]]

    def left(self) -> list[str]:
        return [key for i, (key, _, _) in enumerate(self.fields) if i not in self.kept]


def _title(text: str) -> str:
    head = next((m for line in text.splitlines() if (m := lw.MD_HEAD.match(line))), None)
    named = lw.MD_ID.match(head.group("title")) if head else None
    return " ".join((named.group("title") if named else "").split())


def _lead(text: str) -> str:
    """The first paragraph of an old entry that is neither its heading nor one of its fields."""
    out: list[str] = []
    inside = False
    for line in text.splitlines():
        stripped = line.strip()
        if FIELD.match(stripped):
            inside = True
        elif not stripped:
            inside = False
        elif inside and line[:1] in " \t":
            continue
        elif stripped.startswith(("#", "<!--", "|", "```", "~~~")):
            inside = False
        else:
            out.append(re.sub(r"^[-*]\s+", "", stripped))
            continue
        if out:
            break
    return " ".join(" ".join(out).split())


def _topic(title: str, said: str) -> str:
    """`Datastore: Postgres`: what the entry is about, then what it says (`records._topic_line`, with no limit)."""
    # The topic runs to the first `: ` of the line, so a title holds none of its own.
    title = title.rstrip(":. ").replace(": ", " - ")
    if not title or not said:
        return said or title
    return said if said.lower().startswith(title.lower()) else f"{title}: {said}"


def _plain(value: str) -> str:
    """One line that holds no `; default=`-like mark of its own: a mark in old prose would read as a field."""
    return tf.TAIL.sub(lambda found: f", {found.group('key')}=", " ".join(str(value).split()))


def _status(raw: str, word: str) -> str:
    """The status as it was written when it is short and opens with the word the commands take from it; that word
    otherwise, with the decision that replaced this one when the status names it."""
    said = " ".join(re.sub(r"[*`|]", " ", raw).split())
    if said.lower().startswith(word) and len(said) <= STATUS_MAX:
        return said
    replaced = REPLACED.search(said)
    if not replaced:
        return word
    return f"{word} by {replaced.group('by')}" if word == "superseded" else f"{word} (superseded by {replaced.group('by')})"


# Where the decisions an absorbed sub-product brought begin in the platform's `DECISIONS.md`.
ABSORBED = re.compile(r"<!--\s*absorbed:\s*(?P<marked>[A-Za-z0-9][A-Za-z0-9._-]*)\s*-->"
                      r"|^##+[ \t]+Decisions from sub-product[ \t]+`?(?P<named>[A-Za-z0-9][A-Za-z0-9._-]*)", re.M)


def _note(kind: str, block: lw.Block, asked=None, read: dict | None = None, scope: str = "") -> Line:
    """One old decision, finding or question as its line. `asked`: what the question parser read from this entry;
    None for a heading in `DOUBTS.md` that it never read as a question. `read`: what the findings parser read from
    this entry (its type, its confidence, the dates its review goes by); None for one it never read."""
    old = _Old(block.text)
    title = _title(block.text)
    old.take("date", "checked", "opened")
    raw = old.take("status", exact=True, last=True)
    word, unread = block.status, False
    if kind == "doubts":
        said = old.take("question", exact=True, last=True)
        word, unread = (asked.status if asked is not None else block.status), asked is None
        tails = {"default": old.take("default", last=True) if old.take("default", last=True, own_line=True) else "",
                 "ask": old.take("ask", exact=True, last=True, own_line=True),
                 "after": old.take("depends", "blocked by", "after", last=True, own_line=True),
                 "why": old.take("why", last=True),
                 "options": old.take("options", "alternatives", last=True)}
        old.take("blocking", exact=True)
        if word != "resolved":
            # Said outright: whether a question blocks was read from its whole text, and the line is all that stays.
            tails["blocking"] = "yes" if asked is not None and asked.blocking else "no"
        tails["answer"] = old.take("resolution", "resolved", "answer", "deferral", last=True)
    elif kind == "decisions":
        said = old.words("decision")
        tails = {"supersedes": ", ".join(old.every("supersedes")), "scope": scope}
    else:
        said = old.words("finding", "claim")
        confidence = old.take("confidence") or (CONFIDENCE.search(block.text) or ["", ""])[1]
        tails = {"type": old.take("type"), "confidence": confidence,
                 "source": old.take("source", "sources", exact=True) or (URL.search(block.text) or [""])[0],
                 "review": old.take("review after")}
        if read is not None:
            # When a finding is reviewed again is counted from these, so they are written as its parser read them
            # and not as this conversion would guess them. A finding it gave no date keeps the date of its entry.
            tails.update(type=read["type"], confidence=read["confidence"], review=read["review_after"])
            block = replace(block, date=read["checked"] or block.date)
    on = old.take("task", exact=True, last=True, own_line=True)
    bare = not said
    if said:
        claim = said if kind == "doubts" else _topic(title, said)
    else:
        lead = _lead(block.text)
        both = (title or lead) if kind == "doubts" else _topic(title, lead)
        claim = both if len(both) <= lw.NOTE_MAX or not title else title
    try:
        text = tf.make_note(block.id, block.date, _status(raw, word or lw.FIRST_STATUS[kind]), _plain(claim) or NOTHING,
                            limit=10 ** 9, **{key: _plain(value) for key, value in tails.items() if value})
    except ValueError as exc:
        raise MigrationError(f"{block.id} cannot be written as one line: {exc}") from None
    return Line(kind, block.id, text, block.text, on=on, long=len(tf.parse_note(text).text) > lw.NOTE_MAX, bare=bare,
                unread=unread, left=old.left())


def _asked(text: str) -> dict[str, list]:
    """What the question parser reads from one old `DOUBTS.md` by itself, by id and in the file's order. Read in a
    folder of its own, so that no decision of any scope closes a question here: that stays derived."""
    import doubts

    with tempfile.TemporaryDirectory(prefix="loop-migrate-") as tmp:
        path = Path(tmp) / "DOUBTS.md"
        lw.put(path, text)
        found = doubts._parse_file(Path(tmp), path, "platform")
        lw._TEXT.pop(str(path), None)
    out: dict[str, list] = {}
    for doubt in found:
        out.setdefault(doubt.id, []).append(doubt)
    return out


def _found(text: str) -> dict[str, list[dict]]:
    """What the findings parser reads from one old `EVIDENCE_LOG.md`, by id and in the file's order."""
    import evidence_review

    with tempfile.TemporaryDirectory(prefix="loop-migrate-") as tmp:
        path = Path(tmp) / "EVIDENCE_LOG.md"
        lw.put(path, text)
        rows = evidence_review.parse(Path(tmp))
        lw._TEXT.pop(str(path), None)
    out: dict[str, list[dict]] = {}
    for row in rows:
        out.setdefault(row["id"], []).append(row)
    return out


def note_lines(name: str, text: str) -> tuple[list[Line], int]:
    """Every entry of one old `DECISIONS.md`, `EVIDENCE_LOG.md` or `DOUBTS.md` as a line, and how many lines of
    text stood between the entries (a line is not kept for those)."""
    kind = NOTE_FILES[name]
    asked = _asked(text) if kind == "doubts" else {}
    found = _found(text) if kind == "evidence" else {}
    lines, between = [], 0
    owner = ""  # the sub-product whose absorbed block a decision stands under: from its heading to the file's end
    for block in lw.blocks_of(name, text):
        if kind == "decisions":
            for hit in ABSORBED.finditer(block.text):
                owner = hit.group("marked") or hit.group("named")
        if not block.id:
            between += sum(1 for line in block.text.splitlines()
                           if line.strip() and not line.lstrip().startswith(("#", "<!--")))
            continue
        queue = (asked if kind == "doubts" else found).get(block.id) or []
        seen = queue.pop(0) if queue else None
        lines.append(_note(kind, block, seen) if kind == "doubts" else _note(kind, block, read=seen, scope=owner))
    return lines, between


def place_lines(lines: list[Line], tasks: dict[str, str]) -> None:
    """Write each line on the one task of its scope it belongs to: the task its own `Task` field names or, with no
    such field, the only task it names or that names it. Every other line stays the scope's own."""
    if not tasks:
        return
    naming = re.compile(r"(?<![A-Za-z0-9-])(?:" + "|".join(map(re.escape, sorted(tasks, key=len, reverse=True)))
                        + r")(?![A-Za-z0-9]|-[A-Za-z0-9])")
    named_by: dict[str, set[str]] = {}
    for task, text in tasks.items():
        for ident in set(re.findall(rf"(?<![A-Za-z0-9-]){lw.ID}", text)):
            named_by.setdefault(ident, set()).add(task)
    for line in lines:
        said = naming.search(line.on)
        linked = {said.group()} if said else set(naming.findall(line.source)) | named_by.get(line.id, set())
        if len(linked) == 1:
            line.task = linked.pop()


# ---------------------------------------------------------------------------------- one scope, one record


def _cat(blocks: list[lw.Block]) -> str:
    return "".join(b.text if b.text.endswith("\n") else b.text + "\n" for b in blocks if b.text)


def _as_record(old: str) -> str:
    """An old `TASKS.yml` under the record's mark: every line of it stays as it was written."""
    head = tf.header().removesuffix("tasks:\n")
    if not old.strip():
        return tf.header()
    old = old if old.endswith("\n") else old + "\n"
    return head + (old if any(key == "tasks" for key, _ in tf.parts(old)) else "tasks:\n" + old)


def _tidy(block: str, stats: Counter) -> str:
    """One old task with the fields a record reads in the record's shape: `progress`, `next` and `blocker` on one
    line, and whatever stood under `decisions`, `doubts` or `evidence` as an item of that list."""
    depth = tf.field_depth(block)
    for name in tf.SCALARS:
        said = tf.one_line(block, name, depth)
        if said is not None and len(tf.lines_of(block, name, depth)) > 1:
            block = tf.put_field(block, name, depth, said)
            stats["fields written on one line"] += 1
    for name in tf.NOTE_LISTS:
        said = tf.one_line(block, name, depth)
        if said is not None:
            block = tf.put_items(block, name, depth, [said] if said else [])
            stats["task fields made a list"] += 1
    return block


def _gates_body(text: str) -> str:
    """The gates of an old `GATES.yml` as they are written, for the record's `gates:`."""
    from task_context import gate_headers

    if any(key == "gates" for key, _ in tf.parts(text)):
        return tf.body(text, "gates")
    return text if gate_headers(text.splitlines()) else ""


def _standing(text: str) -> dict[str, str]:
    """What a handoff file says last, as the scope's own `progress`, `next` and `blocker`. {} when it has no dated
    entry: a record says where a scope stands in those three lines and on its tasks, and keeps no log."""
    from state_budget import split_ledger

    entries = split_ledger(text)[1]
    if not entries:
        return {}
    newest = max(entries, key=lambda entry: entry["date"])
    head = HANDOFF_HEAD.match(newest["lines"][0].strip())
    what = " ".join((head.group("what") if head else newest["lines"][0].lstrip("# ")).split())
    when = ", ".join(filter(None, (newest["date"], (head.group("command") or "").strip() if head else "")))
    out = {"progress": f"{what} ({when})" if what else "", "next": lw.field(newest["text"], "Next"),
           "blocker": lw.field(newest["text"], "Blocks", "Blocker", "Blocked by")}
    return {key: " ".join(value.split()) for key, value in out.items() if value.strip()}


def _said(claim: str) -> str:
    return " ".join(claim.lower().split())


def _free_id(path: Path, kind: str, taken: set[str]) -> str:
    """A number nobody has: the next of the ledger's own series, past every id in `taken`."""
    ident = lw.next_id(path, {"decisions": "D", "evidence": "E", "doubts": "DQ"}[kind])
    lead, _, number = ident.rpartition("-")
    count = int(number)
    while f"{lead}-{count:03d}" in taken:
        count += 1
    return f"{lead}-{count:03d}"


def scope_record(root: Path, old: dict[str, str], stats: Counter) -> str:
    """The open record of one scope with its old files in it: the text to write as its `TASKS.yml`.

    Tasks and gates stay as they were written. A decision, a finding or a question becomes one line, on its task
    or in the scope's own list. An id the record already holds is not written twice.
    """
    current = lw.decode((root / tf.OPEN_FILE).read_bytes()) if (root / tf.OPEN_FILE).is_file() else ""
    kept = tf.is_record(current)
    text = current if kept else _as_record(old.get(tf.OPEN_FILE, ""))

    lines: list[Line] = []
    for name, kind in NOTE_FILES.items():
        if name not in old:
            continue
        found, between = note_lines(name, old[name])
        have: dict[str, set[str]] = {}
        for note in (lw.notes(root / name) if kept else []):
            have.setdefault(note.id, set()).add(_said(note.claim))
        taken = set(have) | {line.id for line in found}
        fresh = []
        for line in found:
            if line.id in have and _said(tf.parse_note(line.text).claim) in have[line.id]:
                stats["already in the record"] += 1
                continue
            if line.id in have:
                # The same number, other words: whoever wrote the old file did not know the record and counted from
                # the start again. It is another entry, so it gets a number nobody has. Dropped as "already there",
                # a new blocking question would never be asked.
                was, note = line.id, tf.parse_note(line.text)
                line.id = _free_id(root / name, kind, taken)
                line.text = tf._columns(line.id, note.date, note.status, note.text)
                taken.add(line.id)
                stats[("renumbered", kind, was, line.id)] += 1
            fresh.append(line)
        lines += fresh
        if kept:  # an old file beside a record was read by nobody: what it adds is new, and expected to be
            stats.update(("added", kind, line.id) for line in fresh)
        stats["lines of text between entries"] += between
    tasks = lw.blocks_of(tf.OPEN_FILE, tf.body(text, "tasks"))
    place_lines(lines, {b.id: b.text for b in tasks if b.id})

    waiting = {}
    for line in lines:
        waiting.setdefault((line.task, line.kind), []).append(line.text)
        stats[f"{line.kind} written on a task" if line.task else f"{line.kind} in the scope's own list"] += 1
        stats["lines longer than one line's limit"] += line.long
        stats["entries with no field of their own"] += line.bare
        for key in line.left:
            stats[("field", re.sub(r"\(.*?\)", "(..)", re.sub(r"\d{4}-?\d{2}-?\d{2}", "<date>", key)))] += 1
        if line.unread:
            stats[("unread", line.id)] += 1
        if line.kind == "decisions" and tf.parse_note(line.text).tail("scope"):
            stats["decisions that came with a sub-product"] += 1
    for block in tasks:
        if not block.id:
            continue
        stats["tasks"] += 1
        new = block.text if kept else _tidy(block.text, stats)
        depth = tf.field_depth(new)
        for kind in tf.NOTE_LISTS:
            mine = waiting.pop((block.id, kind), [])
            if mine:
                new = tf.put_items(new, kind, depth, [*tf.items(new, kind, depth), *mine])
        block.text = new
    text = tf.put_body(text, "tasks", _cat(tasks))

    if "GATES.yml" in old:
        there = {b.id: " ".join(b.text.split()) for b in lw.blocks_of("GATES.yml", tf.body(text, "gates")) if b.id}
        have = set(there)
        beside = [b for b in lw.blocks_of("GATES.yml", _gates_body(old["GATES.yml"])) if b.id]
        clash = sorted(b.id for b in beside if b.id in there and " ".join(b.text.split()) != there[b.id])
        if clash:
            # A gate is named by the tasks it holds, so it cannot be given another id: a person says which one stands.
            raise MigrationError(f"GATES.yml beside the record of {root} holds {', '.join(clash[:5])} with other lines than "
                                 "the record has: look at both, keep one, and run this again")
        new = [b for b in lw.blocks_of("GATES.yml", _gates_body(old["GATES.yml"])) if b.id not in have]
        stats["gates"] += sum(1 for b in new if b.id)
        if kept:
            stats.update(("added", "gates", b.id) for b in new if b.id)
        if any(b.id for b in new):
            body = tf.body(text, "gates")
            text = tf.put_body(text, "gates", body + ("" if not body or body.endswith("\n") else "\n") + _cat(new))
    for kind in tf.NOTE_LISTS:
        mine = waiting.pop(("", kind), [])
        if mine:
            text = tf.put_body(text, kind, "".join(f"  - {tf.quote(value)}\n" for value in [*tf.items(text, kind, 0), *mine]))
    if lw.HANDOFF in old:
        said = {key: value for key, value in _standing(old[lw.HANDOFF]).items() if not tf.scalar(text, key)}
        for key, value in said.items():
            text = tf.put_scalar(text, key, value)
        stats["handoff carried" if said else "handoff with no dated entry to carry"] += 1
    if waiting:  # a task named twice took its lines once; nothing may be left behind
        raise MigrationError(f"lines without a place in {root}: {sorted(waiting)[:3]}")
    return text


# -------------------------------------------------------------------------------- what the commands read


def _view(workspace: Path) -> dict:
    """What the commands read from the ledgers of every scope, by their own parsers: which entries there are, where
    a task and a gate stand, which questions block, and what a decision has replaced or retired."""
    import doubts
    import plan_reconcile

    import evidence_review

    from task_context import parse_tasks_file

    view: dict = {"ids": Counter(), "status": {}, "asked": {}, "retired": {}, "found": {}, "tasks": Counter()}
    for root in scope_roots(workspace):
        rel = _rel(workspace, root)
        # The tasks as the commands read them, not as this module cuts the file: the two have to agree.
        view["tasks"].update((rel, str(task.get("id")), str(task.get("status") or "").lower())
                             for task in parse_tasks_file(root / "TASKS.yml"))
        for row in evidence_review.parse(root):
            # What decides when a finding is looked at again: its type, its confidence, the dates it goes by.
            view["found"].setdefault((rel, row["id"]), []).append(
                (row["type"], row["confidence"], row["checked"], row["review_after"]))
        for name, kind in lw.KINDS.items():
            if not lw.exists(root / name):
                continue
            for block in lw.read(root / name):
                if block.id:
                    view["ids"][(rel, kind, block.id)] += 1
                    if kind != "doubts":  # a question's state is the question parser's to say, below
                        view["status"][(rel, kind, block.id)] = block.status
        for doubt in doubts._parse_file(workspace, root / "DOUBTS.md", rel):
            # Whether an answered question would block is nobody's gate: only an open one is asked about it.
            blocks = doubt.blocking and doubt.status != doubts.RESOLVED
            view["asked"].setdefault((rel, doubt.id.upper()), []).append(
                (doubt.status, blocks, tuple(doubt.depends_on), bool(doubt.default), doubt.delegated,
                 bool(doubt.superseded_by)))
        view["retired"][rel] = set(doubts._supersessions_in(root / "DECISIONS.md"))
    view["replaced"] = set(plan_reconcile.superseded_map(workspace))
    return view


def _differences(before: dict, after: dict, added: Counter | None = None) -> list[str]:
    """Why the converted workspace would not read as the old one did. [] when it reads the same.

    A heading the question parser never read is a question once it is a line. That is no change to any gate as
    long as it does not block, and its line says that it does not. `added`: the entries of an old file that stood
    beside a record, as (scope, kind, id). Nobody read them before, so they are new, and a question among them
    may block; one that closes a question the record already asks is still a difference.
    """
    out = []
    added = added or Counter()
    fresh = {(rel, ident.upper()) for rel, kind, ident in added if kind == "doubts"}
    lost, gained = before["ids"] - after["ids"], after["ids"] - before["ids"] - added
    for name, found in (("no longer found", lost), ("found twice or new", gained)):
        if found:
            out.append(f"{sum(found.values())} entries {name}: " + ", ".join(f"{i} ({k} of {s})" for s, k, i in sorted(found)[:5]))
    moved = {key: (was, after["status"].get(key)) for key, was in before["status"].items()
             if key in after["status"] and after["status"][key] != was}
    if moved:
        out.append(f"{len(moved)} entries would stand differently: " + ", ".join(
            f"{key[2]} {was} -> {now}" for key, (was, now) in sorted(moved.items())[:5]))
    for key, was in sorted(before["asked"].items()):
        now = after["asked"].get(key)
        if now != was:
            out.append(f"question {key[1]} of {key[0]} would read (status, blocks, waits for, has a default, is "
                       f"somebody else's, retired) {now} where it read {was}")
    for key, now in sorted(after["asked"].items()):
        if key not in before["asked"] and key not in fresh and any(row[1] for row in now):
            out.append(f"question {key[1]} of {key[0]} would be read where it was not: {now}")
    gone = before.get("tasks", Counter()) - after.get("tasks", Counter())
    if gone:
        out.append(f"{sum(gone.values())} task(s) the commands read would no longer be read, or not with the status "
                   "they have: " + ", ".join(f"{ident} ({status or 'no status'}) of {rel}" for rel, ident, status in sorted(gone)[:8]))
    for key, was in sorted(before.get("found", {}).items()):
        now = after.get("found", {}).get(key)
        if now is None or len(now) != len(was):
            continue  # an entry that is gone or new is named above
        for old_row, new_row in zip(was, now):
            # A finding the review gave no date may have one now (the date of its entry): it is reviewed from then
            # on, which is more, never less. Everything else that decides its review has to read as it did.
            same = old_row == new_row or (not old_row[2] and old_row[:2] + old_row[3:] == new_row[:2] + new_row[3:])
            if not same:
                out.append(f"finding {key[1]} of {key[0]} would be reviewed by (type, confidence, date, review after) "
                           f"{new_row} where it was {old_row}")
    if any(kind == "decisions" for _, kind, _ in added):
        return out  # a decision nobody read may replace or retire: what it does to a question is checked above
    if before["replaced"] != after["replaced"]:
        out.append("decisions read as replaced would change: "
                   + ", ".join(sorted(before["replaced"] ^ after["replaced"])[:8]))
    for rel, was in before["retired"].items():
        if after["retired"].get(rel, set()) != was:
            out.append(f"questions a decision retires in {rel} would change: "
                       + ", ".join(sorted(was ^ after["retired"].get(rel, set()))[:8]))
    return out


# ---------------------------------------------------------------------------------- the backup, and back


def _sha(data: bytes | None) -> str | None:
    return None if data is None else hashlib.sha256(data).hexdigest()


def _bytes(path: Path) -> bytes | None:
    return path.read_bytes() if path.is_file() else None


def _owner_decides(workspace: Path, what: str) -> None:
    """An unattended run converts, restores and moves nothing here: the workspace's owner does, attended."""
    from unattended import is_unattended

    if is_unattended(workspace):
        raise MigrationError(f"an unattended run does not {what}: the workspace's owner runs this, attended")


def default_backup_dir() -> Path:
    from loop_home import loop_home

    return loop_home() / "backups"


STARTED = "loop-migration.started.json"  # in the zip from its first moment; the final list replaces it when a run ends
MARKER = ".loop/migration-started.json"  # in the workspace while a run is under way: an unfinished one is seen


def _backup(workspace: Path, originals: dict[Path, bytes | None], folder: Path, what: str) -> Path:
    """One zip of the files as they are now, outside the workspace, read back before anything is changed. It says
    from its first moment what it holds, so a run that is cut short can still be put back from it."""
    folder = Path(folder).expanduser().resolve()
    if folder == workspace.resolve() or folder.is_relative_to(workspace.resolve()):
        raise MigrationError(f"the backup goes outside the workspace; {folder} is inside it")
    folder.mkdir(parents=True, exist_ok=True)
    owner = workspace.resolve().parent.name if workspace.name == ".loop-engineer" else workspace.resolve().name
    stem = f"{re.sub(r'[^A-Za-z0-9_.-]+', '-', owner).strip('-') or 'workspace'}-{what}-{datetime.now():%Y%m%d-%H%M%S}"
    path = next(p for p in (folder / f"{stem}{suffix}.zip" for suffix in ("", *(f"-{n}" for n in range(2, 100))))
                if not p.exists())
    started = {"what": what, "made": datetime.now().isoformat(timespec="seconds"), "version": load_version(workspace),
               "files": {file.relative_to(workspace).as_posix(): {"was": _sha(data), "now": None}
                         for file, data in sorted(originals.items())}}
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for file, data in sorted(originals.items()):
            if data is not None:
                bundle.writestr(file.relative_to(workspace).as_posix(), data)
        bundle.writestr(STARTED, json.dumps(started, indent=1) + "\n")
    with zipfile.ZipFile(path) as bundle:
        for file, data in originals.items():
            if data is not None and bundle.read(file.relative_to(workspace).as_posix()) != data:
                raise MigrationError(f"the backup {path} does not read back as written; nothing was changed")
    return path


def _seal(path: Path, workspace: Path, originals: dict[Path, bytes | None], what: str, version: int) -> None:
    """Add to the backup what the run left behind, so `--restore` can tell an untouched result from later work."""
    files = {file.relative_to(workspace).as_posix(): {"was": _sha(data), "now": _sha(_bytes(file))}
             for file, data in sorted(originals.items())}
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr(MANIFEST, json.dumps({"what": what, "made": datetime.now().isoformat(timespec="seconds"),
                                              "version": version, "files": files}, indent=1) + "\n")


def _mark(workspace: Path, bundle: Path) -> None:
    path = workspace / MARKER
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"backup": str(bundle), "made": datetime.now().isoformat(timespec="seconds")}) + "\n",
                    encoding="utf-8")


def _unmark(workspace: Path) -> None:
    path = workspace / MARKER
    path.unlink(missing_ok=True)
    try:
        path.parent.rmdir()  # only an empty folder goes: the one this run made for its mark
    except OSError:
        pass


def _unfinished(workspace: Path) -> None:
    """Stop when an earlier run of this conversion did not finish here. Run again on what it left, it would take the
    half-written record as given and compare the workspace with that, not with the files as they were."""
    path = workspace / MARKER
    if not path.is_file():
        return
    try:
        bundle = str(json.loads(path.read_text(encoding="utf-8")).get("backup") or "")
    except (OSError, ValueError):
        bundle = ""
    there = bool(bundle) and Path(bundle).is_file()
    raise MigrationError(
        "an earlier conversion of this workspace did not finish, and what it left is not a state to convert. "
        + (f"Put the files back as they were first: loop migrate workspace --restore \"{bundle}\" --discard-changes "
           "(look before you do: a file written since then goes back too). Then run this again."
           if there else
           f"Its backup ({bundle or 'not recorded'}) is not there: put the files back from your own copy, delete "
           f"{MARKER}, and run this again."))


def _put_back(originals: dict[Path, bytes | None], written: dict[Path, bytes | None] | None = None) -> list[Path]:
    """Put back the files as they were. With `written` (what this run left in each file it touched), only those
    are put back, and one that holds something else by now is somebody else's work: it is left, and returned."""
    left = []
    for file, data in originals.items():
        if written is not None:
            if file not in written:
                continue
            if _bytes(file) != written[file]:
                left.append(file)
                continue
        if data is None:
            file.unlink(missing_ok=True)
        elif _bytes(file) != data:
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(data)
    lw._TEXT.clear()
    return left


RESERVED = {"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)), *(f"lpt{n}" for n in range(1, 10))}


def restore(workspace: Path, bundle_path: Path, *, discard_changes: bool = False) -> list[str]:
    """Put the files of one conversion (or one move of plan documents) back from its zip. Returns what it did.

    A file that was written again since is later work: the restore stops and names it, unless `discard_changes`.
    The zip is not trusted further than it can be checked: a name leads nowhere but into the workspace, and what
    it holds for a name is what its own list says.
    """
    workspace = Path(workspace)
    _owner_decides(workspace, "restore a workspace's files")
    with zipfile.ZipFile(bundle_path) as bundle:
        names = set(bundle.namelist())
        finished = MANIFEST in names
        if not finished and STARTED not in names:
            raise MigrationError(f"{bundle_path} is not a backup this command made: it holds no {MANIFEST}")
        manifest = json.loads(bundle.read(MANIFEST if finished else STARTED))
        files = manifest["files"]
        for rel, row in files.items():
            target = (workspace / rel).resolve()
            parts = Path(rel.replace("\\", "/")).parts
            if not target.is_relative_to(workspace.resolve()) or ":" in rel or any(
                    part.split(".")[0].lower() in RESERVED for part in parts):
                raise MigrationError(f"{rel} leads outside the workspace or is no file name; nothing was restored")
            if row["was"] is not None and (rel not in names or _sha(bundle.read(rel)) != row["was"]):
                raise MigrationError(f"{bundle_path} does not hold {rel} as its own list says; nothing was restored")
        changed = sorted(rel for rel, row in files.items() if _sha(_bytes(workspace / rel)) not in (row["now"], row["was"]))
        if changed and not discard_changes:
            raise MigrationError(
                ("" if finished else "This backup is of a run that did not finish. ")
                + f"{len(changed)} file(s) differ from what this backup knows: {', '.join(changed[:5])}"
                + (". They were written again after it was made" if finished else
                   ". That run wrote them, or somebody did since")
                + ". Restoring would lose that. Pass --discard-changes to put every file back as it was.")
        done = []
        for rel, row in files.items():
            target = workspace / rel
            if row["was"] is None:
                if target.is_file():
                    target.unlink()
                    done.append(f"removed {rel}")
            elif _sha(_bytes(target)) != row["was"]:
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(bundle.read(rel))
                done.append(f"restored {rel}")
    lw._TEXT.clear()
    if manifest.get("what") == "one-record":
        save_version(workspace, int(manifest.get("version") or 0))
    try:
        marked = json.loads((workspace / MARKER).read_text(encoding="utf-8")).get("backup")
        if marked and Path(marked).resolve() == Path(bundle_path).resolve():
            _unmark(workspace)
    except (OSError, ValueError):
        pass
    return done


# --------------------------------------------------------------------------------------- the conversion


HANDOFF_LOG = "plan/archive/HANDOFF_LOG.md"


def convert(workspace: Path, *, today: date | None = None, backup_dir: Path | None = None, on_copy: bool = False) -> dict:
    """Put every scope's old files into its record, and move what is finished to its archive file.

    Checked before the old files go: every entry is found again under its id, every task and gate stands where it
    stood, every question blocks, waits and defers as it did, every finding is reviewed as it was, and the same
    decisions are read as replaced. When one of these would change, every file goes back as it was and this raises.
    `backup_dir`: where the zip of the originals is written before the first change; None writes none (a dry run
    works on a copy, `on_copy`).
    """
    import upkeep

    workspace = Path(workspace)
    if not on_copy:
        _owner_decides(workspace, "convert a workspace")
        _unfinished(workspace)
    plans = {root: old for root in scope_roots(workspace) if (old := old_files(root))}
    generated = [workspace / rel for rel in GENERATED if (workspace / rel).is_file()]
    report: dict = {"scopes": {}, "generated": [_rel(workspace, p) for p in generated], "backup": "", "archived": 0,
                    "warnings": [], "removed": [], "handoff_log": ""}
    if not plans and not generated:
        return report
    if any(lw.in_record(root / tf.OPEN_FILE) for root in plans) and lw.busy(workspace):
        raise MigrationError("another session is writing the record; nothing was changed, try again")
    before = _view(workspace)
    log = workspace / HANDOFF_LOG
    # Everything this run may write: the old files, the reports, and the two files of every scope, the ones that are
    # records already too, since what is finished is moved in all of them.
    originals: dict[Path, bytes | None] = {path: _bytes(path) for path in (*generated, log)}
    for root in scope_roots(workspace):
        for name in (tf.OPEN_FILE, tf.ARCHIVE_FILE):
            originals[root / name] = _bytes(root / name)
    for root, old in plans.items():
        for name in old:
            originals[root / name] = _bytes(root / name)
    written: dict[Path, bytes | None] = {}  # what this run left in each file it touched, for a way back that is exact
    bundle = _backup(workspace, originals, backup_dir, "one-record") if backup_dir is not None else None
    try:
        if bundle is not None and not on_copy:
            _mark(workspace, bundle)
        added: Counter = Counter()
        kept_whole = []
        with lw.locked(workspace / tf.OPEN_FILE, always=True):
            for root, old in plans.items():
                rel = _rel(workspace, root)
                stats: Counter = Counter()
                text = scope_record(root, old, stats)
                lw._inside(root / tf.OPEN_FILE, workspace)
                lw.put(root / tf.OPEN_FILE, text)
                written[root / tf.OPEN_FILE] = _bytes(root / tf.OPEN_FILE)
                for key in [key for key in stats if isinstance(key, tuple) and key[0] == "added"]:
                    added[(rel, key[1], key[2])] += stats.pop(key)
                if lw.HANDOFF in old and old[lw.HANDOFF].strip():
                    kept_whole.append(f"# {'' if rel == '.' else rel + '/'}{lw.HANDOFF} as it was when the workspace was "
                                      f"converted to one record ({(today or date.today()).isoformat()})\n\n"
                                      + old[lw.HANDOFF].rstrip("\n") + "\n")
                    stats["handoff kept whole"] += len(old[lw.HANDOFF].encode("utf-8"))
                report["scopes"][rel] = {"stats": stats, "old": {name: len(originals[root / name] or b"") for name in old}}
            if kept_whole:
                # A record says where a scope stands in three lines. What a handoff file held beyond its last entry
                # (standing sections, earlier entries) is not thrown away: it goes where older entries always went.
                have = lw.decode(originals[log]) if originals[log] is not None else ""
                lw.put(log, (have.rstrip("\n") + "\n\n" if have.strip() else "") + "\n".join(kept_whole))
                written[log] = _bytes(log)
                report["handoff_log"] = HANDOFF_LOG
            report["archived"], report["warnings"] = upkeep.archive_finished(workspace, today or date.today())
            for path, data in originals.items():
                if path.name in (tf.OPEN_FILE, tf.ARCHIVE_FILE) and _bytes(path) != data:
                    written[path] = _bytes(path)
            wrong = _differences(before, _view(workspace), added)
            if wrong:
                hint = ("\n  If an id named here is an example inside a ``` block of an old file, delete the example and "
                        "run this again." if any("```" in text for old in plans.values() for text in old.values()) else "")
                raise MigrationError("the workspace would not read as it does now, so nothing was changed:\n  "
                                     + "\n  ".join(wrong[:12])
                                     + (f"\n  ... and {len(wrong) - 12} more" if len(wrong) > 12 else "") + hint)
            # The old files go last, and each only as it was read: one written again while this ran holds an entry
            # this run never saw.
            for path in [*(root / name for root, old in plans.items() for name in old if name != tf.OPEN_FILE), *generated]:
                if _bytes(path) != originals[path]:
                    raise MigrationError(f"{_rel(workspace, path)} was written while this ran, so nothing was changed. "
                                         "Run it again.")
                path.unlink()
                written[path] = None
                if path in generated:
                    if path.parent != workspace and not any(path.parent.iterdir()):
                        path.parent.rmdir()
                else:
                    report["removed"].append(_rel(workspace, path))
    except BaseException as exc:
        left = _put_back(originals, written)
        if left:
            exc.add_note("Left as they are, because somebody else wrote them while this ran: "
                         + ", ".join(_rel(workspace, path) for path in left[:6])
                         + (f". The files as they were: {bundle}" if bundle is not None else ""))
        else:
            _unmark(workspace)
            if bundle is not None:
                bundle.unlink(missing_ok=True)
        raise
    lw._TEXT.clear()
    products = workspace / "plan" / "products"
    for folder in (sorted(products.glob("*")) if products.is_dir() else []):
        if folder.is_dir() and lw.is_link(folder.lstat()):
            report["warnings"].append(f"{_rel(workspace, folder)} is a link, not a folder of this workspace: it is not "
                                      "converted and nothing in it is read")
    for root in plans:
        row = report["scopes"][_rel(workspace, root)]
        row["new"] = {name: (root / name).stat().st_size for name in (tf.OPEN_FILE, tf.ARCHIVE_FILE) if (root / name).is_file()}
        row["parts"] = _parts(root / tf.OPEN_FILE)
        row["largest"] = _largest(root / tf.OPEN_FILE)
    if bundle is not None:
        _seal(bundle, workspace, originals, "one-record", load_version(workspace))
        report["backup"] = str(bundle)
    _unmark(workspace)
    return report


def _parts(path: Path) -> dict[str, int]:
    """How many bytes each part of an open record takes: its tasks, its gates and each of its lists."""
    text = lw.decode(path.read_bytes())
    return {key: len(piece.encode("utf-8")) for key, piece in tf.parts(text) if key in tf.ORDER}


def _largest(path: Path, count: int = 5) -> list[tuple[str, int]]:
    """The open tasks and gates that take the most room, by id."""
    found = [(b.id, len(b.text.encode("utf-8"))) for name in ("TASKS.yml", "GATES.yml") for b in lw.live(path.parent / name)
             if b.id]
    return sorted(found, key=lambda row: -row[1])[:count]


def _copy_for_dry_run(workspace: Path, copy: Path) -> None:
    """The files a conversion reads or writes, and nothing under `.loop`. A linked folder is not followed: the
    conversion does not convert one, so the dry run does not show one as converted."""
    patterns = ("*.md", "*.yml", ".ai/SESSION_LOG.md", ".loop-workspace-version", "plan/*.md", "plan/*.yml",
                "plan/archive/HANDOFF_LOG.md", "plan/products/*/*")
    for path in sorted({p for pattern in patterns for p in workspace.glob(pattern) if p.is_file()}):
        if any(lw.is_link(step.lstat()) for step in (path, path.parent)):
            continue
        target = copy / path.relative_to(workspace)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
    copy.mkdir(parents=True, exist_ok=True)


def dry_run(workspace: Path, *, today: date | None = None) -> dict:
    """The real conversion, on a temporary copy of the files it reads. The workspace is not written."""
    _unfinished(Path(workspace))
    with tempfile.TemporaryDirectory(prefix="loop-migrate-") as tmp:
        copy = Path(tmp) / "workspace"
        _copy_for_dry_run(Path(workspace), copy)
        return convert(copy, today=today, on_copy=True)


# ------------------------------------------------------------------------------------ plan documents


def _app_names() -> set[str]:
    """File names Loop's own scripts, skills, agents and docs mention. A plan file one of them reads or writes by
    its name stays where it is."""
    sources = [*(ROOT / "scripts").glob("*.py"), *(ROOT / "skills").glob("**/*.md"), *(ROOT / "agents").glob("*.md"),
               *(ROOT / "docs").glob("**/*.md"), ROOT / "AGENTS.md"]
    names: set[str] = set()
    for path in sources:
        if path.name.startswith("test_") or not path.is_file():
            continue
        try:
            names |= set(re.findall(r"[A-Za-z0-9][A-Za-z0-9_.-]*\.md", path.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return names


def _fixed(name: str, app: set[str]) -> bool:
    """A file Loop reads by its name. Compared without regard to letter case: a disk that does not tell `Main_Plan.md`
    from `main_plan.md` would move the plan under the other spelling."""
    low = name.lower()
    return (low == "main_plan.md" or bool(re.match(r"step_\d", low)) or low in {n.lower() for n in app}
            or low in {n.lower() for n in (*lw.OLD, tf.ARCHIVE_FILE, "CONTEXT.md")})


def _product_words(root: Path) -> list[re.Pattern]:
    """How a document may name this product: its folder name, with a space or `_` for `-`, and its own name."""
    said = {root.name, root.name.replace("-", " "), root.name.replace("-", "_")}
    try:
        said.add(str(json.loads((root / "scope.json").read_text(encoding="utf-8")).get("name") or ""))
    except (OSError, ValueError, AttributeError):
        pass
    return [re.compile(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", re.I)
            for word in sorted({w.strip().lower() for w in said if len(w.strip()) > 2})]


def plan_documents(workspace: Path) -> list[dict]:
    """Every document directly in `plan/`, with the product folder it reads as belonging to, if any.

    A proposal for a person to edit and approve (`--plan-moves`): this moves nothing. A file Loop reads by its
    name stays, and so does one that names no product or several about equally.
    """
    workspace = Path(workspace)
    plan, products = workspace / "plan", scope_roots(workspace)[1:]
    if not plan.is_dir() or not products:
        return []
    words = {root.name: _product_words(root) for root in products}
    app = _app_names()
    rows = []
    for path in sorted(p for p in plan.glob("*.md") if p.is_file() and not lw.is_link(p.lstat())):
        row = {"source": f"plan/{path.name}", "target": "", "why": "stays: Loop reads it by this name"}
        rows.append(row)
        if _fixed(path.name, app):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        counts = Counter({slug: sum(len(pattern.findall(text)) for pattern in patterns) for slug, patterns in words.items()})
        ranked = counts.most_common(2)
        (best, top), second = ranked[0], ranked[1][1] if len(ranked) > 1 else 0
        stem = re.sub(r"[^a-z0-9]+", "-", path.stem.lower())
        in_name = [slug for slug in words if re.sub(r"[^a-z0-9]+", "-", slug.lower()) in stem]
        if len(in_name) == 1:
            chosen, why = in_name[0], "its name holds the product's"
        elif top >= 5 and top >= 3 * max(second, 1):
            chosen, why = best, f"names {best} {top} times and any other product {second} at most"
        else:
            row["why"] = "stays: names no product" if not top else f"stays: names several products ({best} {top}, another {second})"
            continue
        target = f"plan/products/{chosen}/{path.name}"
        if (workspace / target).exists():
            row["why"] = f"stays: {target} is already there"
        else:
            row["target"], row["why"] = target, why
    return rows


def _read_moves(workspace: Path, listed: Path) -> list[tuple[str, str]]:
    """The `from -> to` lines of an approved list, each checked. Raises on the first line that cannot be done."""
    app = _app_names()
    moves: list[tuple[str, str]] = []
    for number, line in enumerate(listed.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        found = re.match(r"^\s*(?P<source>\S.*?)\s*->\s*(?P<target>\S.*?)\s*$", line)
        if not found:
            raise MigrationError(f"line {number} is not `plan/NAME.md -> plan/products/<product>/NAME.md`: {line.strip()}")
        source, target = (Path(found.group(key).replace("\\", "/")).as_posix() for key in ("source", "target"))
        here, there = workspace / source, workspace / target
        why = ""
        if Path(source).parent.as_posix() != "plan" or not source.endswith(".md"):
            why = "only a document directly in plan/ is moved"
        elif _fixed(Path(source).name, app):
            why = "Loop reads this file by its name; it stays in plan/"
        elif not here.is_file() or lw.is_link(here.lstat()):
            why = "there is no such file"
        elif Path(source).name not in os.listdir(here.parent):
            why = "the file is there under another spelling; name it as it is written"
        elif Path(target).parent.parent.as_posix() != "plan/products" or not there.parent.is_dir() or lw.is_link(there.parent.lstat()):
            why = "the target is not a file in an existing plan/products/<product>/ folder"
        elif not target.endswith(".md") or _fixed(Path(target).name, app):
            why = "the target is a name Loop reads as something else; give the document a name of its own, ending in .md"
        elif there.exists():
            why = "the target is already there"
        elif any(source.lower() == s.lower() or target.lower() == t.lower() for s, t in moves):
            why = "named twice"
        if why:
            raise MigrationError(f"line {number} ({source} -> {target}): {why}. Nothing was moved.")
        moves.append((source, target))
    return moves


def _mentions(workspace: Path) -> list[Path]:
    """The text files that may name a plan document by its path: state, memory and plan files, never history."""
    found = {p for pattern in ("*.md", "*.yml", "memories/*.md", "plan/**/*.md", "plan/**/*.yml")
             for p in workspace.glob(pattern)}
    def inside(path: Path) -> bool:
        # Neither the file nor a folder on the way to it is a link: a linked folder under plan/ leads out of the
        # workspace, and a document there is somebody else's.
        return not any(lw.is_link(step.lstat()) for step in (path, *path.parents) if step != workspace
                       and workspace in step.parents)

    return sorted(p for p in found if p.is_file() and inside(p) and "archive" not in p.relative_to(workspace).parts[:-1])


def _write_like(path: Path, text: str, was: bytes) -> None:
    """Write a file's new text the way the file was written: its line endings and its byte-order mark stay."""
    if b"\r\n" in was:
        text = text.replace("\r\n", "\n").replace("\n", "\r\n")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((b"\xef\xbb\xbf" if was.startswith(b"\xef\xbb\xbf") else b"") + text.encode("utf-8"))
    lw._TEXT.pop(str(path), None)


def apply_plan_moves(workspace: Path, listed: Path, *, backup_dir: Path | None, apply: bool) -> dict:
    """Move the plan documents an approved list names, and write the new path wherever the old one is named.

    Without `apply` nothing is written: the result says what would move. The files as they were go into one zip.
    """
    workspace = Path(workspace)
    if apply:
        _owner_decides(workspace, "move plan documents")
    moves = _read_moves(workspace, Path(listed))
    going = dict(moves)
    raws = {path: path.read_bytes() for path in _mentions(workspace)}
    texts = {path: lw.decode(data) for path, data in raws.items()}
    rewritten, loose = {}, {}
    for path, text in texts.items():
        new = text
        for source, target in moves:
            # The path as a whole: `./plan/X.md` is the same document, `plan/X.md.bak` and `plan/X.mdx` are not.
            new = re.sub(rf"(?<![A-Za-z0-9_./-])(?P<dot>\./)?{re.escape(source)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9])",
                         lambda found, to=target: (found.group("dot") or "") + to, new)
            name = Path(source).name
            if path != workspace / source and re.search(rf"(?<![A-Za-z0-9_./-]){re.escape(name)}(?![A-Za-z0-9_-]|\.[A-Za-z0-9])", new):
                loose.setdefault(name, []).append(_rel(workspace, path))
        if new != text:
            rewritten[path] = new
    report = {"moves": moves, "rewritten": sorted(_rel(workspace, p) for p in rewritten), "loose": loose, "backup": ""}
    if not apply or not moves:
        return report
    originals: dict[Path, bytes | None] = {path: _bytes(path) for path in rewritten}
    for source, target in moves:
        originals[workspace / source] = _bytes(workspace / source)
        originals[workspace / target] = None
    bundle = _backup(workspace, originals, backup_dir or default_backup_dir(), "plan-moves")
    try:
        with lw.locked(workspace / tf.OPEN_FILE, always=True):  # the record may be one of the files that name a document
            for path, new in rewritten.items():
                rel = _rel(workspace, path)
                _write_like(workspace / going.get(rel, rel), new, raws[path])
            for source, target in moves:
                if workspace / source not in rewritten:
                    shutil.copyfile(workspace / source, workspace / target)
                (workspace / source).unlink()
    except BaseException:
        _put_back(originals)
        bundle.unlink(missing_ok=True)
        raise
    lw._TEXT.clear()
    _seal(bundle, workspace, originals, "plan-moves", load_version(workspace))
    report["backup"] = str(bundle)
    return report


# ------------------------------------------------------------------------------------- what .loop holds

_UNREAD: list[str] = []  # folders the listing could not open: named, so a size is never quietly too small


def _folder_size(folder: Path) -> tuple[int, int]:
    files = size = 0
    stack = [folder]
    while stack:
        here = stack.pop()
        try:
            with os.scandir(here) as found:
                for entry in found:
                    if _link(entry):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    else:
                        files += 1
                        size += entry.stat(follow_symlinks=False).st_size
        except OSError:
            _UNREAD.append(str(here))
    return files, size


def _link(entry: os.DirEntry) -> bool:
    try:
        return lw.is_link(entry.stat(follow_symlinks=False))
    except OSError:
        return True


def _family(name: str) -> str:
    """`forms-review-2` and `forms-review-20261019` are the same review again."""
    return re.sub(r"[-_.]?(\d{8}|\d+|v\d+|final|rerun|retry|resume|copy|old|bak|[0-9a-f]{12})(?=$|[-_.])", "", name.lower())


SCAN_DEPTH = 8  # batch folders nest worktrees this deep; inside a worktree or a package folder nothing is listed


def loop_listing(workspace: Path, *, sizes: bool = True) -> dict[str, list[tuple[str, int, int]]]:
    """What in `.loop` a person may want to clear, by kind. Reads names and sizes; moves and deletes nothing."""
    from runtime_storage import FILES, FOLDERS

    root = workspace / ".loop"
    out: dict[str, list] = {"repeated review folders": [], "worktrees": [], "repository clones": [],
                            "nested workspace copies": [],
                            "entries no task, plan or record names": []}
    if not root.is_dir():
        return out
    cited = _cited_text(workspace)
    top = [Path(e.path) for e in os.scandir(root) if not _link(e) and e.name not in FOLDERS | FILES]
    families: dict[str, list[Path]] = {}
    for path in top:
        if path.is_dir() and re.search(r"review|evidence|qualification", path.name, re.I):
            families.setdefault(_family(path.name), []).append(path)

    measured: dict[Path, tuple[int, int]] = {}

    def row(path: Path) -> tuple[str, int, int]:
        if path not in measured:
            measured[path] = (_folder_size(path) if path.is_dir() else (1, path.stat().st_size)) if sizes else (0, 0)
        return (path.relative_to(workspace).as_posix(), *measured[path])

    for group in families.values():
        if len(group) > 1:
            out["repeated review folders"] += [row(p) for p in sorted(group)]
    for path in sorted(p for p in top if p.is_dir()):
        level = [path]
        for _ in range(SCAN_DEPTH):
            following = []
            for folder in level:
                try:
                    names = {e.name: e for e in os.scandir(folder)}
                except OSError:
                    continue
                if ".git" in names:
                    out["worktrees" if names[".git"].is_file() else "repository clones"].append(row(folder))
                    continue
                if ".loop-engineer" in names or ("TASKS.yml" in names and "HANDOFF.md" in names):
                    out["nested workspace copies"].append(row(folder))
                    continue
                following += [Path(e.path) for e in names.values() if not _link(e) and e.is_dir(follow_symlinks=False)
                              and e.name not in ("node_modules", "site-packages", ".venv", "venv", ".git")]
            level = following
    out["entries no task, plan or record names"] = [row(p) for p in sorted(top) if p.name not in cited]
    out["everything"] = [row(p) for p in sorted(top)]
    return out


def _cited_text(workspace: Path) -> str:
    """The text of the state and plan files. `.loop` is never searched: it can hold a million files."""
    found = {p for pattern in ("*.md", "*.yml", "plan/**/*.md", "plan/**/*.yml") for p in workspace.glob(pattern)}
    return "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in sorted(found) if p.is_file())


# ----------------------------------------------------------------------------------------- the report


def _count(stats: Counter, kind: str) -> str:
    on, own = stats[f"{kind} written on a task"], stats[f"{kind} in the scope's own list"]
    return f"{on + own} {kind} ({on} on a task, {own} in the scope's own list)" if on + own else ""


def print_report(report: dict, *, applied: bool) -> None:
    will = "" if applied else "would be "
    if not report["scopes"] and not report["generated"]:
        print("Nothing to convert: every scope keeps one record, and no old file stands beside one.")
        return
    old_total = new_total = 0
    for rel, row in report["scopes"].items():
        stats, old, new = row["stats"], row["old"], row.get("new", {})
        old_total += sum(old.values())
        new_total += sum(new.values())
        print(f"\n{'workspace' if rel == '.' else rel}: {len(old)} file(s), {sum(old.values()):,} bytes -> "
              + " + ".join(f"{name} {size:,}" for name, size in new.items()) + " bytes")
        print(f"  {stats['tasks']} task(s) and {stats['gates']} gate(s), as they were written")
        said = [text for kind in tf.NOTE_LISTS if (text := _count(stats, kind))]
        if said:
            print("  one line each: " + "; ".join(said))
        parts = ", ".join(f"{key} {size:,}" for key, size in row.get("parts", {}).items() if size > 200)
        if parts:
            print(f"  the open record by part, in bytes: {parts}")
        if row.get("largest") and new.get(tf.OPEN_FILE, 0) > lw.RECORD_BUDGET:
            print("  largest open entries: " + ", ".join(f"{ident} {size:,}" for ident, size in row["largest"]))
        for key, text in (("lines longer than one line's limit", f"line(s) are longer than {lw.NOTE_MAX} characters and stay whole"),
                          ("entries with no field of their own", "entr(ies) had no decision, finding or question field: the title is the line"),
                          ("lines of text between entries", "line(s) of text stood between entries and are not kept"),
                          ("already in the record", "entr(ies) were in the record already and are not written twice"),
                          ("fields written on one line", "`progress`, `next` or `blocker` field(s) of a task are written on one line"),
                          ("task fields made a list", "task field(s) named like a list of the record are its first item")):
            if stats[key]:
                print(f"  {stats[key]} {text}")
        fields = Counter({key[1]: count for key, count in stats.items() if isinstance(key, tuple) and key[0] == "field"})
        if fields:
            print("  fields a line does not keep: " + ", ".join(f"{name} ({count})" for name, count in fields.most_common(8))
                  + (f", and {len(fields) - 8} more names" if len(fields) > 8 else ""))
        unread = sorted(key[1] for key in stats if isinstance(key, tuple) and key[0] == "unread")
        if unread:
            print(f"  {len(unread)} heading(s) in DOUBTS.md were never read as questions (no `:` after the id, or no DQ id). "
                  "They are kept and do not block, as before. What stood under one was read as part of the question "
                  f"above it, which keeps the status it was read with. LOOK AT: {', '.join(unread[:8])}"
                  + (f", and {len(unread) - 8} more" if len(unread) > 8 else ""))
        whole = (f"; the whole file ({stats['handoff kept whole']:,} bytes: its standing sections and its earlier entries) "
                 f"{will}kept in {HANDOFF_LOG}, where `loop archive --search` finds it" if stats["handoff kept whole"] else "")
        if stats["handoff carried"]:
            print("  HANDOFF.md: its last entry is the scope's `progress`, `next` and `blocker`" + whole)
        elif stats["handoff with no dated entry to carry"]:
            print("  HANDOFF.md: no dated entry, so the record takes no line from it" + whole)
        again = sorted(key[1:] for key in stats if isinstance(key, tuple) and key[0] == "renumbered")
        if again:
            print(f"  {len(again)} entr(ies) of an old file had the number of an entry the record holds and other words. "
                  "LOOK AT: " + ", ".join(f"{kind} {was} is written as {new}" for kind, was, new in again[:8])
                  + (f", and {len(again) - 8} more" if len(again) > 8 else ""))
        if stats["decisions that came with a sub-product"]:
            print(f"  {stats['decisions that came with a sub-product']} decision(s) stand below the block of an absorbed "
                  "sub-product in DECISIONS.md. As before, the drift check does not read them as the platform's: each "
                  "line says `scope=<that sub-product>`. LOOK AT: decisions the platform made after the last absorb "
                  "stand there too; take `; scope=...` off the ones every sub-product is to follow")
    if report["scopes"]:
        print(f"\nAll scopes: {old_total:,} -> {new_total:,} bytes; {report['archived']} finished entries {will}in the archive files.")
    if report["removed"]:
        print(f"Old files {will}removed, their text in the lines above: {', '.join(report['removed'][:12])}"
              + (f" and {len(report['removed']) - 12} more" if len(report["removed"]) > 12 else ""))
    if report["generated"]:
        print(f"Reports and logs {will}removed (each is printed or written again by its command): {', '.join(report['generated'])}")
    for warning in report["warnings"]:
        print(f"LOOK AT: {warning}")


def print_untouched(workspace: Path) -> None:
    """What the conversion leaves exactly as it is, so nobody has to wonder."""
    kept = [p for root in scope_roots(workspace) for p in [root / "CURRENT_STATE.md"] if p.is_file()]
    if kept:
        print(f"\nLeft as they are: {len(kept)} CURRENT_STATE.md file(s). Commands still read one where it is; "
              "a new workspace has none. Delete one when you no longer want it.")
    archive = workspace / "plan" / "archive"
    if archive.is_dir():
        files = [p for p in archive.glob("**/*") if p.is_file()]
        print(f"Left as it is: plan/archive/, {len(files)} file(s), {sum(p.stat().st_size for p in files):,} bytes of "
              "older history. No command reads it at a start.")


def print_plan_documents(rows: list[dict]) -> None:
    moving = [row for row in rows if row["target"]]
    if not rows:
        return
    print(f"\nPlan documents: {len(moving)} of {len(rows)} in plan/ read as one product's own. Nothing is moved. "
          "To move some, put the lines you approve in a file and run --plan-moves <file> --apply:")
    for row in moving:
        print(f"  {row['source']} -> {row['target']}    # {row['why']}")
    staying = Counter(row["why"] for row in rows if not row["target"])
    for why, count in staying.most_common():
        print(f"  {count} {why}")


def print_listing(listing: dict, limit: int) -> None:
    if _UNREAD:
        print(f"\n.loop - {len(set(_UNREAD))} folder(s) could not be opened; their sizes are missing below")
    for kind, found in listing.items():
        if found:
            size = sum(r[2] for r in found)
            print(f"\n.loop - {kind}: {len(found)}, {size / 1e9:.2f} GB in {sum(r[1] for r in found):,} files")
            for rel, files, size in sorted(found, key=lambda r: -r[2])[:limit]:
                print(f"  {size / 1e6:>10,.1f} MB  {files:>8,} files  {rel}")
            if len(found) > limit:
                print(f"  ... and {len(found) - limit} more (--full lists all)")


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8

    console_utf8()
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would change, the conversion included.")
    parser.add_argument("--apply", action="store_true", help="Change the files, the conversion included.")
    parser.add_argument("--upto", type=int, default=LAYOUT_VERSION, help="Stop at this version (loop update stops at 9).")
    parser.add_argument("--list", action="store_true", help="List available migrations.")
    parser.add_argument("--backup-dir", default=None,
                        help="Where the zip of the originals goes. Default: backups/ in Loop's own folder, outside the workspace.")
    parser.add_argument("--restore", default=None, metavar="ZIP", help="Put the files of one conversion back from its zip.")
    parser.add_argument("--discard-changes", action="store_true",
                        help="With --restore: also over files written again since the zip was made.")
    parser.add_argument("--plan-moves", default=None, metavar="FILE",
                        help="Move plan documents: one `plan/NAME.md -> plan/products/<product>/NAME.md` per line.")
    parser.add_argument("--loop-scan", action="store_true", help="Also list what .loop holds, by kind and size (slow on a large one).")
    parser.add_argument("--full", action="store_true", help="With --loop-scan: list every entry, not the largest.")
    args = parser.parse_args(argv)

    # The one record is listed here, not in `migrations()`: that is what an update may run by itself.
    available = [row for row in (*migrations(), (LAYOUT_VERSION, "one_record", None)) if row[0] <= args.upto]
    if args.list:
        for migration_id, name, _ in available:
            print(f"{migration_id:03d} {name}")
        return 0

    workspace = resolve_workspace(args.workspace)
    # No flag at all is how an updater from before the one record calls this script, and it expects the steps an
    # update may run by itself, applied. The conversion is never one of them: --dry-run shows it, --apply makes it.
    bare = not (args.apply or args.dry_run or args.restore or args.plan_moves)
    if bare:
        available = [row for row in available if row[0] < LAYOUT_VERSION]
    apply = (args.apply or bare) and not args.dry_run
    backups = Path(args.backup_dir) if args.backup_dir else default_backup_dir()
    try:
        if args.restore and args.dry_run:
            print("refused: --restore puts files back; it has no dry run. Leave --dry-run out.")
            return 1
        if args.restore:
            done = restore(workspace, Path(args.restore), discard_changes=args.discard_changes)
            print("\n".join(done) or "Nothing to restore: every file is as the backup has it.")
            return 0
        if args.plan_moves:
            report = apply_plan_moves(workspace, Path(args.plan_moves), backup_dir=backups, apply=apply)
            for source, target in report["moves"]:
                print(f"{'Moved' if apply else 'Would move'} {source} -> {target}")
            if report["rewritten"]:
                print(f"The new path {'is' if apply else 'would be'} written in: {', '.join(report['rewritten'])}")
            for name, files in report["loose"].items():
                print(f"LOOK AT: {name} is named without its folder in {', '.join(sorted(set(files))[:6])}")
            print(f"The files as they were: {report['backup']}" if apply and report["backup"] else
                  "" if apply else "Nothing was changed. Run again with --apply.")
            return 0
        current = load_version(workspace)
        if apply and _nothing_to_convert(workspace, current):
            current = LAYOUT_VERSION
        stray = current >= LAYOUT_VERSION and any(old_files(root) for root in scope_roots(workspace))
        pending = [row for row in available if row[0] > current or (row[0] == LAYOUT_VERSION and stray)]
        if not pending:
            print(f"Workspace `{workspace}` is up to date (version {current}).")
            if args.loop_scan:
                print_listing(loop_listing(workspace), 10_000 if args.full else 10)
            _say_convertible(workspace, bare)
            return 0
        print(f"Workspace `{workspace}` version {current}; pending migrations: {len(pending)}")
        for migration_id, name, step in pending:
            if migration_id == LAYOUT_VERSION:
                report = convert(workspace, backup_dir=backups) if apply else dry_run(workspace)
                print(f"{'Applied' if apply else 'Would apply'} {migration_id:03d} {name}")
                print_report(report, applied=apply)
                print_untouched(workspace)
                print_plan_documents(plan_documents(workspace))
                if args.loop_scan:
                    print_listing(loop_listing(workspace), 10_000 if args.full else 10)
                else:
                    print("\n.loop is not changed and not listed here; --loop-scan lists what it holds.")
                if apply and report["backup"]:
                    print(f"\nThe files as they were: {report['backup']}\nTo go back: loop migrate workspace --restore \"{report['backup']}\"")
            elif apply:
                for item in step(workspace, seed_file_if_missing):
                    print(f"- {item}")
            else:
                print(f"Would apply {migration_id:03d} {name}")
            if apply:
                save_version(workspace, migration_id)
        if apply:
            _nothing_to_convert(workspace, load_version(workspace))
    except MigrationError as exc:
        print(f"Stopped: {exc}")
        return 1
    print(f"Workspace version {load_version(workspace)}." if apply else "\nNothing was changed. Run again with --apply.")
    _say_convertible(workspace, bare)
    return 0


def _nothing_to_convert(workspace: Path, current: int) -> bool:
    """A workspace that took every earlier step and holds no file of the older layout is of this layout already
    (one that setup made, or an empty one): it is given the version, so no conversion is shown as waiting."""
    if current != LAYOUT_VERSION - 1 or any(old_files(root) for root in scope_roots(workspace)) \
            or any((workspace / rel).is_file() for rel in GENERATED):
        return False
    save_version(workspace, LAYOUT_VERSION)
    return True


def _say_convertible(workspace: Path, bare: bool) -> None:
    """After a call with no flag: one line that the older files can become one record, and that nothing does it by
    itself. The owner asks for it."""
    if bare and load_version(workspace) < LAYOUT_VERSION and any(old_files(root) for root in scope_roots(workspace)):
        print("This workspace keeps the older separate files, and every command works on them. Its owner can look at "
              "what one record per scope would change: `loop migrate workspace`. Nothing converts by itself.")


if __name__ == "__main__":
    raise SystemExit(main())
