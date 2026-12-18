"""The one record of a scope, as text.

`TASKS.yml` holds what is open and `TASKS_ARCHIVE.yml` what is finished. Both have the same shape:

    # loop:tasks v1 - ...
    progress: PRD drafted
    next: compile the tasks
    gates:
      G-BUILD-01:
        name: Build gate
        status: blocked
    decisions:
      - D-012 | 2026-12-10 | active | Postgres for the ledger
    doubts:
      - DQ-031 | 2026-12-01 | open | Which clinics pilot first?; default=the two in Pune
    evidence:
      - E-M-270 | 2026-11-02 | active | 7 of 9 shops count their stock by hand; type=interview
    tasks:
      - id: RRE-120
        title: Discount applies to the invoice total
        status: in_progress
        progress: API done; UI pending
        doubts:
          - DQ-044 | 2026-12-09 | open | Price rule for bundles?; default=sum of parts
        decisions:
          - D-101 | 2026-12-10 | active | round to 2 decimals
        proof:
          - 2026-12-12 | V-0412 | 14 tests passed | ab12cd3

A decision, a question or a finding is one line, `ID | date | status | text`, on the task it belongs to or, when it
belongs to none, in the scope's own list. There is no second file behind a line: what it says is all that is kept.

Everything here is text in, text out. `loop_write.py` owns the files, the lock and the layout check. A line this
module does not understand stays where it is, exactly as written.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

MARK = "loop:tasks v1"
OPEN_FILE = "TASKS.yml"
ARCHIVE_FILE = "TASKS_ARCHIVE.yml"
# The lists a note can sit in, and the fields a scope can state for itself. File order.
NOTE_LISTS = ("decisions", "doubts", "evidence")
SCALARS = ("progress", "next", "blocker")
ORDER = (*SCALARS, "gates", *NOTE_LISTS, "tasks")
NOTE_MAX = 600
# What a finished task keeps in the archive: what it was, what was decided and found on the way, what proved it.
KEEP = ("title", "name", "status", "phase", "gate", "acceptance", *NOTE_LISTS, "proof", "verified_by", "completed_on",
        "note")
# `; default=...` at the end of a note's text: the few things a command needs to read back from one line.
TAILS = ("default", "ask", "after", "why", "options", "blocking", "answer", "type", "confidence", "source", "review",
         "supersedes", "scope")

TOP = re.compile(r"^(?P<key>[a-z_]+):[ \t]*(?P<value>.*?)\s*$")
# The date may be missing (an old entry that never had one): `D-004 | | active | ...`.
NOTE = re.compile(r"^(?P<id>[^\s|]+) \| *(?:(?P<date>[^\s|]+) +)?\| (?P<status>[^|]*?) \| (?P<text>.*)$")
ITEM = re.compile(r"^(?P<pad>\s*)-\s+(?P<value>.*?)\s*$")
TAIL = re.compile(rf";\s*(?P<key>{'|'.join(TAILS)})=")


def header(archive: bool = False) -> str:
    what = "finished tasks and settled lines of this scope" if archive else "the one record of this scope"
    how = ("Moved here by code when they were finished; `loop entry <ID>` prints one." if archive else
           "Written by `loop write`, `loop record`, `loop doubts` and `loop verify done`; `loop entry <ID>` prints one.")
    return f"# {MARK} - {what}\n# {how}\ntasks:\n"


MERGE_MARKS = ("<<<<<<<", "=======", ">>>>>>>", "|||||||")


def is_record(text: str) -> bool:
    """Whether this text is a record of this layout: the mark is in a comment above its first line of content.

    A blank line, a `---`, another comment or a merge marker somebody left above the mark does not unmake a record.
    Read as an older file it would look empty, and every question in it would stop blocking without a word."""
    for line in text.lstrip("\ufeff").splitlines():
        said = line.strip()
        if said.startswith("#"):
            if MARK in said:
                return True
        elif said and said != "---" and not said.startswith(MERGE_MARKS):
            return False
    return False


# ------------------------------------------------------------------------------------------- scalars


def quote(value: str) -> str:
    """One line as a YAML scalar: plain when YAML reads it back as the same string, quoted otherwise."""
    value = " ".join(str(value).split())
    plain = (value and re.match(r"[A-Za-z0-9_./(<]", value) and ": " not in value and " #" not in value
             and not value.endswith(":") and not value.startswith("id:"))  # `- id:x` would read as a task
    return value if plain else '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        return re.sub(r"\\(.)", r"\1", value[1:-1])
    if len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return value


# --------------------------------------------------------------------------------------------- notes


@dataclass
class Note:
    """One line of a list: a decision, a question, a finding. `id` is empty for a line somebody wrote freely."""

    id: str
    date: str
    status: str
    text: str
    kind: str = ""
    task: str = ""
    archived: bool = False

    @property
    def line(self) -> str:
        return _columns(self.id, self.date, self.status, self.text) if self.id else self.text

    @property
    def claim(self) -> str:
        """The text without its `; key=value` tail."""
        found = TAIL.search(self.text)
        return self.text[: found.start()].rstrip() if found else self.text

    def tails(self) -> dict[str, str]:
        """Every `; key=value` of the line, in the order written."""
        found = list(TAIL.finditer(self.text))
        ends = [later.start() for later in found[1:]] + [len(self.text)]
        return {one.group("key"): self.text[one.end():ends[at]].strip() for at, one in enumerate(found)}

    def tail(self, key: str) -> str:
        """The value of `; key=...`, up to the next tail or the end of the line."""
        return self.tails().get(key, "")


def parse_note(value: str, kind: str = "", task: str = "", archived: bool = False) -> Note:
    value = unquote(value)
    found = NOTE.match(value)
    if not found:
        return Note("", "", "", value, kind, task, archived)
    return Note(found.group("id"), found.group("date") or "", found.group("status").strip(), found.group("text").strip(),
                kind, task, archived)


def _columns(ident: str, date: str, status: str, text: str) -> str:
    """A line from its four parts. A line with no date keeps the column, empty: `DQ-7 | | open | ...`."""
    return f"{ident} | {date + ' ' if date else ''}| {status} | {text}"


def make_note(ident: str, date: str, status: str, claim: str, *, limit: int = NOTE_MAX, **tails: str) -> str:
    """A note's line. Raises ValueError when it would not be one line of at most `limit` characters."""
    claim = " ".join(str(claim).split())
    if not claim:
        raise ValueError(f"{ident} needs its text")
    if TAIL.search(claim):
        raise ValueError(f"{ident}: the text itself holds `; {TAIL.search(claim).group('key')}=`; say it another way")
    for part in (ident, date, status):
        if "|" in part or (part is not status and re.search(r"\s", part)):
            raise ValueError(f"{ident}: an id, a date or a status holds no `|` and no space")
    text = claim
    for key, value in tails.items():
        value = " ".join(str(value or "").split())
        if not value:
            continue
        if key not in TAILS:
            raise ValueError(f"unknown note field: {key}")
        if TAIL.search(value):
            raise ValueError(f"{ident}: {key} holds another field's marker")
        text += f"; {key}={value}"
    if len(text) > limit:
        raise ValueError(f"{ident} is {len(text)} characters, over the {limit} limit. One line is all that is kept: "
                         "say what was decided, asked or found, and leave the argument out.")
    return _columns(ident, date, " ".join(status.split()), text)


def with_status(note: Note, status: str, **tails: str) -> str:
    """The note's line with another status. A tail given replaces the one the line has; an empty one takes it out.

    A line somebody wrote longer than the limit keeps its length and can still take its answer: only what is
    added has to fit, by itself. Otherwise a long question could be closed with no answer and in no other way.
    """
    limit = NOTE_MAX
    if len(note.text) > NOTE_MAX:
        added = sum(len(key) + len(" ".join(str(value).split())) + 3 for key, value in tails.items() if str(value or "").strip())
        if added > NOTE_MAX:
            raise ValueError(f"{note.id}: what is added is {added} characters, over the {NOTE_MAX} limit. Say it shorter.")
        limit = len(note.text) + added
    return make_note(note.id, note.date, status, note.claim, limit=limit, **{**note.tails(), **tails})


# --------------------------------------------------------------------------------- the file's own parts


def parts(text: str) -> list[tuple[str, str]]:
    """The file cut at its top-level keys: ("", lead), (key, its lines) ... Joined again it is the same text."""
    out: list[tuple[str, list[str]]] = [("", [])]
    for line in text.splitlines(keepends=True):
        found = TOP.match(line.rstrip("\n")) if line[:1].isalpha() else None
        if found:
            out.append((found.group("key"), []))
        out[-1][1].append(line)
    return [(key, "".join(lines)) for key, lines in out if key or lines]


def _join(pieces: list[tuple[str, str]]) -> str:
    return "".join(text if text.endswith("\n") or not text else text + "\n" for _, text in pieces)


def scalar(text: str, key: str) -> str:
    """A top-level `key: value`, or ""."""
    for name, piece in parts(text):
        if name == key:
            return unquote(TOP.match(piece.split("\n", 1)[0]).group("value"))
    return ""


def body(text: str, key: str) -> str:
    """The lines below a top-level `key:`, or "" when the file has no such key."""
    for name, piece in parts(text):
        if name == key:
            return piece.split("\n", 1)[1] if "\n" in piece else ""
    return ""


def _place(pieces: list[tuple[str, str]], key: str, piece: str) -> list[tuple[str, str]]:
    """Put one part in, in place of the one with this key or, when there is none, where the order puts it."""
    for i, (name, _) in enumerate(pieces):
        if name == key:
            return pieces[:i] + ([(key, piece)] if piece else []) + pieces[i + 1:]
    if not piece:
        return pieces
    rank = ORDER.index(key) if key in ORDER else len(ORDER)
    at = next((i for i, (name, _) in enumerate(pieces) if name in ORDER and ORDER.index(name) > rank), len(pieces))
    return pieces[:at] + [(key, piece)] + pieces[at:]


def put_scalar(text: str, key: str, value: str) -> str:
    """Set a top-level `key: value`; an empty value takes the key out. Only the key's own lines change: whatever
    somebody wrote at the left margin below it (a comment, a key this file does not know) stays."""
    value = " ".join(str(value or "").split())
    new = f"{key}: {quote(value)}\n" if value else ""
    pieces = parts(text)
    for at, (name, piece) in enumerate(pieces):
        if name != key:
            continue
        lines = piece.splitlines(keepends=True)
        own = 1
        while own < len(lines) and lines[own].strip() and lines[own][:1] in " \t":
            own += 1  # a value written over several lines
        rest = "".join(lines[own:])
        if new or not rest.strip():
            return _join(pieces[:at] + ([(key, new + rest)] if new else []) + pieces[at + 1:])
        return _join(pieces[:at] + [("", rest)] + pieces[at + 1:])
    return _join(_place(pieces, key, new))


def put_body(text: str, key: str, new: str, *, keep_empty: bool = False) -> str:
    """Set the lines below a top-level `key:`. An empty list leaves no key behind, except `tasks:`."""
    if new and not new.endswith("\n"):
        new += "\n"
    if not new.strip() and not (keep_empty or key == "tasks"):
        return _join(_place(parts(text), key, ""))
    return _join(_place(parts(text), key, f"{key}:\n{new}"))


# ------------------------------------------------------------------------------- a list inside a block


def _depth(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _region(lines: list[str], name: str, depth: int) -> tuple[int, int] | None:
    """Lines [start, end) of the field `name:` written at this depth, with what belongs to it."""
    lead = re.compile(rf"^ {{{depth}}}{re.escape(name)}:(?:\s|$)")
    for start, line in enumerate(lines):
        if not lead.match(line):
            continue
        end = start + 1
        for i in range(start + 1, len(lines)):
            text = lines[i]
            if not text.strip():
                continue
            # A list may sit at its key's own depth (`acceptance:` then `- item` right below it).
            if _depth(text) > depth or (_depth(text) == depth and text.lstrip().startswith("- ")):
                end = i + 1
                continue
            break
        return start, end
    return None


def field_depth(block: str) -> int:
    """The depth a task's or a gate's own fields are written at."""
    lines = [line for line in block.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        return 2
    first = _depth(lines[0])
    if lines[0].lstrip().startswith("- "):
        return first + 2  # `- id: TASK-001`: the id is the first field, the others line up with it
    return next((_depth(line) for line in lines[1:] if _depth(line) > first), first + 2)


def items(block: str, name: str, depth: int) -> list[str]:
    """The items of the list field `name:` at this depth, unquoted. [] when the block has no such field."""
    lines = block.splitlines()
    found = _region(lines, name, depth)
    if not found:
        return []
    start, end = found
    inline = re.match(rf"^ {{{depth}}}{re.escape(name)}:\s*\[(?P<all>.*)\]\s*$", lines[start])
    if inline:
        return [unquote(v) for v in inline.group("all").split(",") if v.strip()]
    return [_item_value(lines, item, last) for _, item, last in _spans(lines, start, end)]


BLOCK_SCALAR = ("|", ">", "|-", ">-", "|+", ">+")


def _spans(lines: list[str], start: int, end: int) -> list[tuple[int, int, int]]:
    """The items of the list in lines [start, end), each as (its first line counting a comment right above it, its
    own line, the line after its last). An item written over several lines is one item."""
    top = next((_depth(lines[i]) for i in range(start + 1, end) if ITEM.match(lines[i])), None)
    if top is None:
        return []
    spans: list[list[int]] = []
    lead: int | None = None
    for i in range(start + 1, end):
        line = lines[i]
        if not line.strip():
            continue
        if ITEM.match(line) and _depth(line) == top:
            spans.append([i if lead is None else lead, i, i + 1])
            lead = None
        elif spans and lead is None and _depth(line) > top and not line.lstrip().startswith("#"):
            spans[-1][2] = i + 1
        elif lead is None:
            lead = i
    return [(first, item, last) for first, item, last in spans]


def _item_value(lines: list[str], item: int, last: int) -> str:
    """One item as one line: its own, or the lines a wrapped or a block scalar runs over, joined. An item that is a
    mapping (`- name: x` with its keys below) reads as its first line: no command reads the rest."""
    first = ITEM.match(lines[item]).group("value")
    more = [line.strip() for line in lines[item + 1:last] if line.strip()]
    if not more:
        return unquote(first)
    if first in BLOCK_SCALAR:
        return " ".join(more)
    if re.match(r"[A-Za-z_][\w-]*:(?:\s|$)", first):
        return unquote(first)
    return unquote(" ".join([first, *more]))


def put_items(block: str, name: str, depth: int, values: list[str]) -> str:
    """Write the list field `name:` at this depth with these items; no items takes the field out. An item that is
    already there keeps its lines as they were written (one wrapped over two lines, a mapping, the comment above
    it): only a new or a changed item is written, as one line."""
    lines = block.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    plain = [line.rstrip("\n") for line in lines]
    new = [f"{' ' * depth}{name}:\n", *(f"{' ' * (depth + 2)}- {quote(value)}\n" for value in values)] if values else []
    found = _region(plain, name, depth)
    if not found:
        at = _end(lines, depth)
        return "".join(lines[:at] + new + lines[at:])
    start, end = found
    spans = _spans(plain, start, end)
    if not values or not spans:
        return "".join(lines[:start] + new + lines[end:])
    pad = " " * _depth(plain[spans[0][1]])
    have = [(_item_value(plain, item, last), first, last) for first, item, last in spans]
    used: set[int] = set()
    out = [lines[start]]
    for value in values:
        hit = next((k for k, (old, _, _) in enumerate(have) if k not in used and old == value), None)
        if hit is None:
            out.append(f"{pad}- {quote(value)}\n")
        else:
            used.add(hit)
            out += lines[have[hit][1]:have[hit][2]]
    return "".join(lines[:start] + out + lines[spans[-1][2]:end] + lines[end:])


def put_list(text: str, key: str, values: list[str]) -> str:
    """Set the scope's own list `key:` as `put_items` sets a task's: an item already there keeps its lines, and a
    line somebody wrote at the left margin below the list stays where it is."""
    lines = text.splitlines(keepends=True)
    plain = [line.rstrip("\n") for line in lines]
    found = _region(plain, key, 0)
    if not found:
        return put_body(text, key, "".join(f"  - {quote(value)}\n" for value in values))
    if values and _spans(plain, *found):
        return put_items(text, key, 0, values)
    new = [f"{key}:\n", *(f"  - {quote(value)}\n" for value in values)] if values else []
    return "".join(lines[:found[0]] + new + lines[found[1]:])


def _end(lines: list[str], depth: int) -> int:
    """Where a new field of a block goes: after its last field, before the blank lines that close it and before a
    comment indented less than its fields, which introduces whatever comes next."""
    at = len(lines)
    while at > 1 and (not lines[at - 1].strip()
                      or (lines[at - 1].lstrip().startswith("#") and _depth(lines[at - 1]) < depth)):
        at -= 1
    return at


def put_field(block: str, name: str, depth: int, value: str, *, raw: bool = False) -> str:
    """Set a one-line field of a task or a gate; an empty value takes it out. `raw`: the caller quoted it already."""
    value = " ".join(str(value or "").split())
    lines = block.splitlines(keepends=True)
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += "\n"
    new = [f"{' ' * depth}{name}: {value if raw else quote(value)}\n"] if value else []
    found = _region([line.rstrip("\n") for line in lines], name, depth)
    if found:
        start, end = found
        return "".join(lines[:start] + new + lines[end:])
    at = _end(lines, depth)
    return "".join(lines[:at] + new + lines[at:])


def lines_of(block: str, name: str, depth: int) -> list[str]:
    """The lines the field `name:` takes at this depth, its own and the ones that belong to it. [] when absent."""
    lines = block.splitlines()
    found = _region(lines, name, depth)
    return lines[found[0]:found[1]] if found else []


def one_line(block: str, name: str, depth: int) -> str | None:
    """A field's text as one line, whether it was written on its line, over several, or as a block (`|`, `>`).
    None when the block has no such field, or the field holds a list."""
    own = lines_of(block, name, depth)
    if not own:
        return None
    value = own[0].split(":", 1)[1].strip()
    rest = [line.strip() for line in own[1:] if line.strip() and not line.lstrip().startswith("#")]
    if value.startswith("[") or (not value and rest and rest[0].startswith("- ")):
        return None
    if re.fullmatch(r"[|>][+-]?\d*", value):
        return " ".join(" ".join(rest).split())
    return " ".join(" ".join([value, *rest]).split()) if rest else unquote(value)


def drop_id(block: str, name: str, depth: int, ident: str) -> str:
    """Take one id out of an id list (`blocked_by: [TASK-001, DQ-004]`, or its block form)."""
    kept = [value for value in items(block, name, depth) if value.lower() != ident.lower()]
    if len(kept) == len(items(block, name, depth)):
        return block
    lines = block.splitlines(keepends=True)
    start, end = _region([line.rstrip("\n") for line in lines], name, depth)
    new = [f"{' ' * depth}{name}: [{', '.join(kept)}]\n"] if kept else []
    return "".join(lines[:start] + new + lines[end:])


def notes_of(block: str, depth: int, *, task: str = "", archived: bool = False) -> list[Note]:
    """Every note of a block: a task's (its fields at `depth`) or, at depth 0, the scope's own lists."""
    return [parse_note(value, kind, task, archived) for kind in NOTE_LISTS for value in items(block, kind, depth)]


def compact(block: str) -> str:
    """A finished task as the archive keeps it: its id line and the kept fields, each as it was written."""
    lines = block.splitlines(keepends=True)
    if not lines:
        return block
    depth = field_depth(block)
    plain = [line.rstrip("\n") for line in lines]
    head = next(i for i, line in enumerate(plain) if line.strip() and not line.lstrip().startswith("#"))
    out = [lines[head]]
    for name in KEEP:
        found = _region(plain, name, depth)
        if found:
            out += [line for line in lines[found[0]:found[1]] if line.strip()]
    return "".join(line if line.endswith("\n") else line + "\n" for line in out)
