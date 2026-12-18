"""The one way a scope's record is written.

A scope keeps what is open in `TASKS.yml` and what is finished in `TASKS_ARCHIVE.yml` (`task_file.py` has the
shape): its tasks and its gates, and one line for each decision, question and finding, written on the task it
belongs to. There is no file per entry and no second file behind a line.

`DECISIONS.md`, `EVIDENCE_LOG.md`, `DOUBTS.md` and `GATES.yml` are then names, not files. A caller still passes
`<scope>/DOUBTS.md` to say which kind of entry it means. `load` gives the code that parses one the text it always
parsed, a heading and its fields for each line and the finished entries first, so a question blocks and a finding
goes stale by the same rules as before. Code that changes something calls `add_note`, `set_note`, `set_fields`
or, for tasks and gates, `save`.

A workspace that still has the five separate files is read and written as it always was, until
`loop migrate workspace` converts it.

    loop write task|gate --set title="..." --set acceptance="..."   add one, its fields checked (--json for many)
    loop write status <ID> <status> [--note "..."]                  change one
    loop entry <ID>...                                              print entries by id
    loop doubts add, loop record decision|evidence|handoff|memory   the other writers, through this module too

The files come from the repository somebody opened: this module writes two files in a scope's own folder and
nothing through a link.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import stat
import sys
import textwrap
import time
from collections import Counter
from contextlib import contextmanager
from dataclasses import dataclass, replace
from functools import wraps
from pathlib import Path
from typing import Callable

import task_file as tf

LIVE_MARK = "loop:live"
TITLE_WORDS = 15
NOTE_MAX = tf.NOTE_MAX
# What is open in one scope is read by line and by id, never whole at a session start, but it must stay readable.
RECORD_BUDGET = 48_000

KINDS = {"DECISIONS.md": "decisions", "EVIDENCE_LOG.md": "evidence", "DOUBTS.md": "doubts",
         "TASKS.yml": "tasks", "GATES.yml": "gates"}
BLOCKS = ("tasks", "gates")  # entries of several lines; a decision, a question and a finding are one line each
HANDOFF = "HANDOFF.md"
OLD = (*KINDS, HANDOFF)  # any of these as a file, with no record beside it, is a workspace from before the record
DROPPED = {"superseded", "cancelled", "canceled", "retired", "dropped", "withdrawn"}
# The word that finishes an entry is its ledger's own: a task somebody called `resolved` was never verified done.
FINISHED = {"tasks": {"done", "completed", "complete"}, "gates": {"passed"}, "doubts": {"resolved"}, "decisions": set(),
            "evidence": set()}
CLOSED = DROPPED.union(*FINISHED.values())
# Read as done by the readiness check of the scopes, so a task's dependents show as ready: not a word to write by hand.
AS_DONE = {"shipped"}
FIRST_STATUS = {"decisions": "active", "evidence": "active", "doubts": "open"}
LOCK_WAIT = 5.0
LOCK_STALE = 20.0  # every write renews it
# Where an entry's status says by itself whether it is finished. A decision or a finding has no such word.
BY_STATUS = {"tasks", "gates", "doubts"}

# `TASK-004B`, `DQ-M-R01`, `E-RRE098-CAPTURE-1`: capitals first, a number in the last part, and the whole token.
# A ledger's own prefix may also end in a word: `E-RRE105-20261112-PENDING`.
ID = (r"(?:(?:DQ|TASK|ADR|D|E)-(?=[A-Z0-9-]*\d)[A-Z0-9]+(?:-[A-Z0-9]+)*|"
      r"[A-Z][A-Z0-9]*(?:-[A-Za-z0-9]+)*-(?=[A-Za-z]*\d)[A-Za-z0-9]+)(?![A-Za-z0-9]|-[A-Za-z0-9])")
GATE_ID = r"G-[A-Z0-9]+(?:-[A-Z0-9]+)*"
MD_HEAD = re.compile(r"^(?P<hashes>#{1,6})\s+(?P<title>.*)$")
MD_ID = re.compile(rf"^(?P<id>{ID})\s*[:.\-]?\s*(?P<title>.*)$")
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
TASK_HEAD = re.compile(r"^(?P<indent>\s*)-\s+id:\s*(?P<id>\S+)\s*$")
FENCE = re.compile(r"^\s*(?P<mark>```+|~~~+)\s*(?P<info>\S*)")
COMMENT = re.compile(r"^\s*<!--.*-->\s*$")


def is_closed(path: Path | str, status: str) -> bool:
    """Whether this status finishes an entry of this ledger (a path, a file name or a kind)."""
    kind = KINDS.get(Path(path).name, str(path))
    return status in DROPPED or status in FINISHED.get(kind, set())


class WriteError(ValueError):
    """An entry the record will not take: a missing field, a field over its limit, or an id already used."""


@dataclass
class Block:
    """One entry, or the text between entries (`id` empty), exactly as written. `task`: the task a line is on."""

    id: str
    text: str
    date: str = ""
    status: str = ""
    title: str = ""
    path: str = ""
    archived: bool = False
    task: str = ""
    blocking: bool = False  # a question that is open and blocks, as `loop doubts` reads it (set by `search`)


# ------------------------------------------------------------------------------------------- splitting


def short(title: str) -> str:
    words = re.sub(r"[|`*]", " ", title).replace(": ", " - ").replace(" #", " ").split()
    return " ".join(words[:TITLE_WORDS]) + (" ..." if len(words) > TITLE_WORDS else "") or "-"


def field(text: str, *names: str, last: bool = False) -> str:
    """A `- **Name:** value` line. `last`: the parsers let a later `Status` win over an earlier one."""
    for name in names:
        found = re.findall(rf"^\s*[-*]\s+\*\*{name}:?\*\*:?[ \t]*(\S.*?)\s*$", text, re.M | re.I)
        if found:
            return found[-1 if last else 0]
    return ""


def _describe(block: Block, kind: str) -> Block:
    """Fill in an entry's date, status and title from its own text, with the parsers the commands use."""
    text = block.text
    if not block.id:
        first = next((line.strip("# ").strip() for line in text.splitlines() if line.strip("#-<>! ")), "")
        block.title, block.status = short(first), "note"
        block.date = (DATE.search(first) or [""])[0]
        return block
    if kind in BLOCKS:
        from task_context import gate_field, parse_tasks_text

        if kind == "tasks":
            row = (parse_tasks_text(text) or [{}])[0]
        else:
            depth = tf.field_depth(text)  # a criterion's own `status:` is not the gate's
            row = {m.group("key"): m.group("value").strip("\"' ") for line in text.splitlines()[1:]
                   if len(line) - len(line.lstrip()) == depth and (m := gate_field(line))}
        block.title = short(str(row.get("title") or row.get("name") or ""))
        said = str(row.get("status") or "pending").strip().lower()
        block.status = said if is_closed(kind, said) else re.split(r"[\s|]", said)[0]
        if is_closed(kind, block.status) and block.status != said:
            block.status = f"part-{block.status}"  # `done (staging only)`: no command counts that as done
        dates = [str(row.get(k) or "") for k in ("completed_on", "passed_on", "updated", "created")]
        block.date = next((m[0] for value in dates if (m := DATE.search(value))), "")
        return block
    head = next((m for line in text.splitlines() if (m := MD_HEAD.match(line))), None)
    named = MD_ID.match(head.group("title")) if head else None
    block.title = short(named.group("title") if named else "")
    raw = field(text, "Status", last=True)
    if kind == "doubts":
        from doubts import _status_of

        block.status = _status_of(raw)[0] if raw else ""  # "" until _settle has seen the section
    else:
        block.status = re.split(r"[\s,;.(]", raw.strip("*_ ").lower())[0] or "active"
    block.date = (DATE.search(field(text, r"Date[^*:]*", "Checked", "Opened")) or DATE.search(text) or [""])[0]
    return block


def _settle(blocks: list[Block], kind: str) -> list[Block]:
    """What an entry takes from the section it sits in: a date when it has none, and, for a question with no status
    of its own, whether the section is the resolved one."""
    day, done = "", False
    for block in blocks:
        if not block.id:
            heads = [m for line in block.text.splitlines() if (m := MD_HEAD.match(line)) and len(m.group("hashes")) > 1]
            if heads:
                title = heads[-1].group("title")
                day = (DATE.search(title) or [""])[0]
                done = bool(re.search(r"resolved|superseded", title, re.I))
            continue
        block.date = block.date or day
        if kind == "doubts" and not block.status:
            block.status = "resolved" if done or "resolved" in block.title.lower() else "open"
    return blocks


def _fenced(lines: list[str]) -> set[int]:
    """Lines inside a code fence. A fence nobody closed hides nothing: one of them once hid 780 of 800 entries."""
    inside: set[int] = set()
    start = None
    for i, line in enumerate(lines):
        mark = FENCE.match(line)
        if not mark:
            continue
        if start is None or mark.group("info"):
            start = i  # an opening mark while one is open means the first was never closed
            continue
        body = range(start + 1, i)
        if sum(1 for j in body if (h := MD_HEAD.match(lines[j].rstrip())) and MD_ID.match(h.group("title"))) < 3:
            inside.update(body)
            start = None
        else:
            start = i
    return inside


def _md_blocks(lines: list[str], kind: str) -> list[Block]:
    out: list[Block] = []
    current: list[str] = []
    ident, level = "", 0
    fenced = _fenced(lines)
    for i, line in enumerate(lines):
        head = None if i in fenced else MD_HEAD.match(line.rstrip("\n"))
        if head:
            found, depth = MD_ID.match(head.group("title")), len(head.group("hashes"))
            # A heading below an entry's own level belongs to it, unless it opens an entry itself.
            if found or not ident or depth <= level:
                # A comment right above a heading (`<!-- absorbed:kiosk -->`) marks what follows it.
                cut = len(current)
                while cut and (not current[cut - 1].strip() or COMMENT.match(current[cut - 1])):
                    cut -= 1
                cut = next((j for j in range(cut, len(current)) if COMMENT.match(current[j])), len(current))
                if current[:cut]:
                    out.append(_describe(Block(ident, "".join(current[:cut])), kind))
                current, ident, level = current[cut:], found.group("id") if found else "", depth
        current.append(line)
    if current:
        out.append(_describe(Block(ident, "".join(current)), kind))
    return out


def _yaml_cut(lines: list[str], kind: str) -> list[tuple[str, str]]:
    """Tasks or gates as (id, text), with the text between them under an empty id."""
    if kind == "gates":
        from task_context import gate_headers

        starts = {row[0]: str(row[2]) for row in gate_headers([line.rstrip("\n") for line in lines])}
    else:
        # Every `- id:` line starts a task, at whatever indent: the commands read the file that way
        # (`task_context.parse_tasks_text`), and a task appended a step deeper must not ride along in the one above.
        starts = {i: m.group("id").strip("\"'") for i, line in enumerate(lines) if (m := TASK_HEAD.match(line.rstrip("\n")))}
    out: list[tuple[str, str]] = []
    current: list[str] = []
    ident, indent = "", -1
    for i, line in enumerate(lines):
        depth = len(line) - len(line.lstrip())
        leaves = ident and line.strip() and not line.lstrip().startswith("#") and depth <= indent
        if i in starts or leaves:
            if current:
                out.append((ident, "".join(current)))
            current, ident, indent = [], starts.get(i, ""), depth if i in starts else -1
        current.append(line)
    if current:
        out.append((ident, "".join(current)))
    return out


def _split(name: str, text: str) -> list[Block]:
    lines, kind = text.splitlines(keepends=True), KINDS[name]
    if name.endswith(".yml"):
        return [_describe(Block(ident, piece), kind) for ident, piece in _yaml_cut(lines, kind)]
    return _md_blocks(lines, kind)


def blocks_of(name: str, text: str) -> list[Block]:
    """A ledger's text cut into entries and the text between them. Joined again it is the same text."""
    return _settle(_split(name, text), KINDS[name])


# ----------------------------------------------------------------------------------------------- files


def is_link(info: os.stat_result) -> bool:
    """A symbolic link, a junction or a mount point: anything that leads somewhere else (not a cloud placeholder)."""
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_reparse_tag", 0) & 0x20000000)


def _raw(path: Path) -> str:
    """The file's text with LF line endings: a checkout's CRLF is not a change. Read once per version of the file."""
    for wait in (0.05, 0.2, 0.5, None):
        try:
            info = path.stat()
            stamp = (info.st_mtime_ns, info.st_size)
            key = str(path)
            if key not in _TEXT or _TEXT[key][0] != stamp:
                _TEXT[key] = (stamp, decode(path.read_bytes()))
            return _TEXT[key][1]
        except PermissionError:
            # Windows: a reader that arrives while a writer swaps the file in is refused for an instant. That is
            # not a file that is missing: wait it out, and say so if it lasts.
            if wait is None:
                raise
            time.sleep(wait)
    raise AssertionError("unreachable")


_TEXT: dict[str, tuple] = {}


def decode(data: bytes) -> str:
    """UTF-8, or what a Windows editor or shell wrote instead; never a replacement mark for a byte that can be read."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        text = data.decode("utf-16", "replace")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            # `Add-Content` puts one line in the shell's encoding into a UTF-8 file: each line is read for itself.
            text = "\n".join(_line(part) for part in data.removeprefix(b"\xef\xbb\xbf").split(b"\n"))
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _line(data: bytes) -> str:
    for encoding in ("utf-8", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def put(path: Path, text: str) -> bool:
    """Write only a change, whole or not at all. The second run of anything here writes nothing."""
    path = Path(path)
    if path.is_file():
        data = path.read_bytes()
        if decode(data) == text and _is_utf8(data):
            return False
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f".{path.name}.{os.getpid()}.part")
    part.write_text(text, encoding="utf-8", newline="\n")
    for wait in (0.05, 0.2, 0.5, None):
        try:
            part.replace(path)
            break
        except PermissionError:  # Windows: somebody is reading the old file right now
            if wait is None:
                part.unlink(missing_ok=True)
                raise
            time.sleep(wait)
    _TEXT.pop(str(path), None)
    for lock in _LOCKS:  # still at work: a long run of writes is not a killed session
        try:
            os.utime(lock)
        except OSError:
            pass
    return True


def _is_utf8(data: bytes) -> bool:
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False  # the same words in another encoding: written again once, as UTF-8


# ------------------------------------------------------------------------------------------ the layout


def is_ledger(path: Path) -> bool:
    return Path(path).name in KINDS


def workspace_of(path: Path) -> Path:
    """The workspace a ledger name belongs to: a scope's own sits in `plan/products/<slug>/`."""
    parent = Path(path).parent
    if parent.parent.name == "products" and parent.parent.parent.name == "plan":
        return parent.parent.parent.parent
    return parent


def record(path: Path) -> Path:
    """The file that holds what is open in the scope this ledger name belongs to."""
    return Path(path).parent / tf.OPEN_FILE


def archive(path: Path) -> Path:
    """The file that holds what is finished in that scope."""
    return Path(path).parent / tf.ARCHIVE_FILE


def in_record(path: Path) -> bool:
    """Whether the scope this ledger name belongs to keeps its entries in a record. A file that is there and cannot
    be read is not "no record": the error goes up, or a gate would hear that nothing is open and a writer would
    start the older files beside the record."""
    target = record(path)
    try:
        return target.is_file() and tf.is_record(_raw(target))
    except FileNotFoundError:
        return False  # gone between the look and the read


def uses_record(path: Path) -> bool:
    """Whether an entry written under this ledger name goes into its scope's record: the scope has one, or it has
    nothing yet and its workspace does not keep the old separate files."""
    path = Path(path)
    if in_record(path):
        return True
    if any((path.parent / name).is_file() for name in OLD):
        return False
    root = workspace_of(path)
    return root == path.parent or in_record(root / tf.OPEN_FILE) or not any((root / name).is_file() for name in OLD)


def new_layout(workspace: Path) -> bool:
    """Whether this workspace keeps its tasks, and everything about them, in the record. A new one does."""
    return uses_record(Path(workspace) / tf.OPEN_FILE)


def exists(path: Path) -> bool:
    """Whether there is something to read under this name: the file itself or, for a ledger's name and the
    handoff's, the record of its scope."""
    path = Path(path)
    return path.is_file() or (path.name in OLD and in_record(path))


def strays(workspace: Path) -> list[Path]:
    """Old ledger files beside a record. Nothing reads them there: what they hold is in nobody's view."""
    out = []
    for path in ledgers(workspace):
        if path.name == tf.OPEN_FILE and in_record(path):
            out += [path.parent / name for name in OLD if name != tf.OPEN_FILE and (path.parent / name).is_file()]
    return out


def _inside(path: Path, root: Path) -> None:
    """Raises when a folder between the workspace and the file, or the file, is a link: a record stays inside."""
    here = Path(root)
    for part in Path(path).relative_to(here).parts:
        here /= part
        try:
            if is_link(here.lstat()):
                raise OSError(f"{here} is a link; a record stays inside the workspace")
        except FileNotFoundError:
            return


def _store(path: Path, text: str) -> bool:
    """Write one of a scope's two files, never through a link."""
    _inside(path, workspace_of(path))
    return put(path, text)


# One session at a time changes the record of a workspace: an id is chosen, checked and written under one lock.
_HOLDING: Counter[str] = Counter()
_LOCKS: set[Path] = set()


class Busy(OSError):
    """Another session is writing the record of this workspace."""


def _lock_of(path: Path) -> Path:
    return workspace_of(path) / "plan" / ".ledger.lock"


def busy(workspace: Path) -> bool:
    """Whether another session holds the lock right now."""
    lock = _lock_of(Path(workspace) / tf.OPEN_FILE)
    try:
        return lock not in _LOCKS and time.time() - lock.lstat().st_mtime <= LOCK_STALE
    except OSError:
        return False


def _mine(lock: Path, token: str) -> bool:
    try:
        return lock.read_text(encoding="utf-8") == token
    except OSError:
        return False


@contextmanager
def locked(path: Path, *, always: bool = False):
    """Hold the workspace's lock. Only a record has one; a nested call is already inside. `always`: also where no
    record is yet, for the run that is about to write the first one."""
    path = Path(path)
    lock = _lock_of(path)
    key, token = str(lock.absolute()), f"{os.getpid()}-{time.time_ns()}"
    if _HOLDING[key] or not (always or uses_record(path) or in_record(workspace_of(path) / tf.OPEN_FILE)):
        _HOLDING[key] += 1
        try:
            yield
        finally:
            _HOLDING[key] -= 1
        return
    _inside(lock, workspace_of(path))
    lock.parent.mkdir(parents=True, exist_ok=True)
    limit = time.monotonic() + LOCK_WAIT
    while True:
        try:
            handle = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(handle, token.encode())
            os.close(handle)
            break
        except (FileExistsError, PermissionError):
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE:  # its session was killed
                    lock.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() > limit:
                raise Busy("another session is writing the record; nothing was written, try again") from None
            time.sleep(0.05)
    _HOLDING[key] += 1
    _LOCKS.add(lock)
    try:
        yield
    finally:
        _HOLDING[key] -= 1
        _LOCKS.discard(lock)
        for _ in range(20):
            if not _mine(lock, token):
                break  # taken over while this session was asleep: it is somebody else's now
            try:
                lock.unlink(missing_ok=True)
                break
            except PermissionError:
                time.sleep(0.05)


def locking(function: Callable) -> Callable:
    """For a function whose first argument is the ledger's path."""
    @wraps(function)
    def inside(path: Path, *args, **kwargs):
        with locked(Path(path)):
            return function(path, *args, **kwargs)
    return inside


def exclusive(name: str) -> Callable:
    """For a function whose first argument is the workspace: it reads, decides and writes this ledger in one piece."""
    def wrap(function: Callable) -> Callable:
        @wraps(function)
        def inside(workspace: Path, *args, **kwargs):
            with locked(Path(workspace) / name):
                return function(workspace, *args, **kwargs)
        return inside
    return wrap


# ------------------------------------------------------------------------------------------ the record


def _text(path: Path) -> str:
    try:
        return _raw(path)
    except OSError:
        return ""


def _sides(path: Path) -> tuple[str, str]:
    """The scope's two texts: what is open, what is archived."""
    return _text(record(path)), _text(archive(path))


def _cat(blocks: list[Block]) -> str:
    return "".join(b.text if b.text.endswith("\n") else b.text + "\n" for b in blocks if b.text)


def _below(text: str, kind: str) -> str:
    """The lines below a top-level `kind:` when the text has that key; the text itself when it is those lines alone.
    Text that holds anything else at the top is refused: it would be dropped without a word."""
    pieces = tf.parts(text)
    if not any(key == kind for key, _ in pieces):
        return text
    for key, piece in pieces:
        if key != kind and (key or any(line.strip() and not line.lstrip().startswith("#") for line in piece.splitlines())):
            raise WriteError(f"the text holds more than `{kind}:` at the top ({key or piece.strip()[:40]!r}); "
                             f"only {kind} are written under this name")
    return tf.body(text, kind)


def _entries(text: str, name: str, archived: bool = False) -> list[Block]:
    """The tasks or the gates in one file's text, and the text between them."""
    found = blocks_of(name, tf.body(text, KINDS[name]))
    for block in found:
        block.archived = archived
    return found


def _tasks(text: str) -> list[tuple[str, str]]:
    """The tasks in one file's text as (id, text): enough to find the lines written on each."""
    return [(ident, piece) for ident, piece in _yaml_cut(tf.body(text, "tasks").splitlines(keepends=True), "tasks") if ident]


def _notes(text: str, kind: str, archived: bool = False) -> list[tf.Note]:
    """Every line of one kind in one file's text: the scope's own first, then each task's."""
    out = [tf.parse_note(value, kind, "", archived) for value in tf.items(text, kind, 0)]
    for ident, piece in _tasks(text):
        out += [tf.parse_note(value, kind, ident, archived) for value in tf.items(piece, kind, tf.field_depth(piece))]
    return out


def notes(path: Path) -> list[tf.Note]:
    """Every decision, question or finding of a scope, by the ledger name: the archived ones first."""
    kind = KINDS[Path(path).name]
    new, old = _sides(path)
    return _notes(old, kind, True) + _notes(new, kind)


def status_word(kind: str, status: str) -> str:
    """The word of a line's status that says where it stands: `superseded by D-012` is `superseded`, and a
    question's `open (P0 for the pilot)` is `open`. The same reading the old files got."""
    said = status.strip().strip("*_` ").lower()
    if kind == "doubts":
        return next((word for word in ("open", "resolved", "deferred") if said.startswith(word)), "open")
    return re.split(r"[\s,;.(]", said)[0] or "active"


def _as_block(note: tf.Note) -> Block:
    return Block(note.id, note.line + "\n", note.date, status_word(note.kind, note.status), short(note.claim), "",
                 note.archived, note.task)


# How a line reads to the parsers that were written for the old files: a heading, and a field for each part of it.
SHOWN = {"decisions": ("##", "Decision"), "evidence": ("###", "Finding"), "doubts": ("###", "Question")}
FIELDS = {"default": "Default if unavailable", "ask": "Ask", "after": "Depends on", "why": "Why it matters",
          "options": "Options", "blocking": "Blocking", "answer": "Resolution", "type": "Type", "confidence": "Confidence",
          "source": "Source", "review": "Review after", "supersedes": "Supersedes", "scope": "Scope"}


# `Datastore: Postgres`: the topic runs to the first `: `. A title is often a long clause, so it is not cut at a
# number of words; a sentence end inside it means the line opens with a sentence, not with a topic.
TOPIC = re.compile(r"(?P<topic>[^|]{2,200}?): (?P<said>\S.*)")


QUESTION_ID = re.compile(r"DQ[A-Z0-9-]*\d+")  # the ids `doubts.HEADING` reads as questions


def as_entry(note: tf.Note) -> str:
    """One line as the entry an old file held."""
    if not note.id:
        return note.text + "\n\n"
    if note.kind == "doubts" and not QUESTION_ID.fullmatch(note.id):
        # The question parser reads `DQ-...` ids alone. Shown as a question, this line's status and its `blocking`
        # would be read as fields of the question above it, and that question could stop blocking. So it is shown
        # as text between two sections: nothing of it belongs to a question.
        return f"## Kept, not a question\n\n{note.line}\n\n## Questions\n\n"
    hashes, claim = SHOWN[note.kind]
    title, said = short(note.claim), note.claim
    topic = TOPIC.fullmatch(note.claim) if note.kind == "decisions" else None
    if topic and not re.search(r"[.!?;] ", topic.group("topic")):
        # `Datastore: Postgres` is the entry an old file held under the title `Datastore`: two plans are compared
        # on that title, word for word, so it is the heading again, whole, and what was decided is the field.
        title, said = " ".join(re.sub(r"[|`*]", " ", topic.group("topic")).replace(" #", " ").split()), topic.group("said")
    tails = note.tails()
    # What decides when a finding is reviewed stands above its words: its parser takes the first `confidence` it
    # meets in the entry, and the words themselves may hold one ("our confidence in the vendor is low").
    first = [key for key in ("type", "confidence", "review") if note.kind == "evidence" and key in tails]
    out = [f"{hashes} {note.id}: {title}", f"- **Date:** {note.date}", f"- **Status:** {note.status}",
           *(f"- **{FIELDS[key]}:** {tails[key]}" for key in first), f"- **{claim}:** {said}"]
    for key, value in tails.items():
        if key in first:
            continue
        name = "Deferral" if key == "answer" and status_word(note.kind, note.status) == "deferred" else FIELDS[key]
        out.append(f"- **{name}:** {value}")
    if note.task:
        out.append(f"- **Task:** {note.task}")
    return "\n".join(out) + "\n\n"


def _record_read(path: Path) -> list[Block]:
    kind = KINDS[path.name]
    if kind not in BLOCKS:
        return [_as_block(note) for note in notes(path)]
    new, old = _sides(path)
    return _entries(old, path.name, True) + _entries(new, path.name)


def _record_load(path: Path) -> str:
    """Tasks or gates under their key, the archived ones first and the mark between the two sides. Decisions,
    questions or findings as the entries an old file held, in the same order."""
    kind = KINDS[path.name]
    if kind not in BLOCKS:
        found = notes(path)
        past = "".join(as_entry(note) for note in found if note.archived)
        return (past + _live_mark(path) if past else "") + "".join(as_entry(note) for note in found if not note.archived)
    new, old = _sides(path)
    live, past = tf.body(new, kind), tf.body(old, kind)
    if not past.strip():
        return f"{kind}:\n{live}" if live.strip() or kind == "tasks" else ""
    return f"{kind}:\n{past}{'' if past.endswith(chr(10)) else chr(10)}{_live_mark(path)}{live}"


def _put_sides(path: Path, live: list[Block], past: list[Block]) -> bool:
    """Write the tasks or the gates of a scope. An archived entry that is open again comes back, and the side that
    gains is written first: an interruption leaves an entry twice, never nowhere."""
    kind = KINDS[path.name]
    back = {id(b) for b in past if b.id and not is_closed(kind, b.status)}
    live, past = live + [b for b in past if id(b) in back], [b for b in past if id(b) not in back]
    new, old = _sides(path)
    past_text = _cat(past)
    writes = [(record(path), tf.put_body(new or tf.header(), kind, _cat(live)))]
    if old or past_text.strip():
        grows = len(past_text) >= len(tf.body(old, kind))
        writes.insert(0 if grows else 1, (archive(path), tf.put_body(old or tf.header(True), kind, past_text)))
    changed = False
    for target, text in writes:
        changed |= _store(target, text)
    return changed


def _record_save(path: Path, text: str) -> bool:
    kind = KINDS[path.name]
    if kind not in BLOCKS:
        raise WriteError(f"{path.name} is not a file in this workspace: `loop record` and `loop doubts` add a line, "
                         "`loop doubts resolve` changes one")
    past, mark, live = text.partition(_live_mark(path))
    if not mark:  # the open part alone: the archive stays as it is
        past, live = tf.body(_text(archive(path)), kind), text
    return _put_sides(path, blocks_of(path.name, _below(live, kind)), blocks_of(path.name, _below(past, kind)))


def _record_add(path: Path, ident: str, text: str) -> str | None:
    kind = KINDS[path.name]
    if kind not in BLOCKS:
        raise WriteError(f"a line of {path.name} is added with `add_note`")
    found = _record_read(path)
    if any(b.id.lower() == ident.lower() for b in found):
        raise WriteError(f"{ident} already exists; change it with `loop write status`, or use the next free id")
    if any(_same(b.id, b.text) == _same(ident, text) for b in found if b.id):
        return None
    new = _describe(Block(ident, text), kind)
    _put_sides(path, [b for b in found if not b.archived] + [new], [b for b in found if b.archived])
    return tf.OPEN_FILE


def _change(text: str, name: str, ident: str, change: Callable[[str, int], str], nth: int | None = None) -> str | None:
    """One file's text with one task or gate changed by `change(its text, the depth of its fields)`.
    None when it is not there. Two entries somebody gave one id are two entries: `nth` says which one, and with
    none said the change is refused, not made to whichever comes first."""
    blocks = _entries(text, name)
    hits = [b for b in blocks if b.id and b.id == ident]
    if not hits:
        return None
    if nth is None and len(hits) > 1:
        raise WriteError(f"{ident} is written {len(hits)} times in this file: give one of them another id, then run "
                         "this again")
    hit = hits[nth or 0]
    hit.text = change(hit.text, tf.field_depth(hit.text))
    return tf.put_body(text, KINDS[name], _cat(blocks))


def _record_set_fields(path: Path, ident: str, fields: dict[str, str]) -> bool:
    def change(text: str, depth: int) -> str:
        for name, value in fields.items():
            text = tf.put_field(text, name, depth, value, raw=True)
        return text

    new, old = _sides(path)
    changed = _change(new, path.name, ident, change)
    if changed is not None:
        _store(record(path), changed)
        return True
    # Finished and changed again: it is changed where it is, and comes back when the change opens it again.
    changed = _change(old, path.name, ident, change)
    if changed is None:
        return False
    _put_sides(path, _entries(new, path.name), blocks_of(path.name, tf.body(changed, KINDS[path.name])))
    return True


def in_progress(path: Path) -> list[str]:
    """The ids of the tasks somebody is working on in this scope."""
    from task_context import ACTIVE_STATUSES

    return [b.id for b in _entries(_text(record(path)), tf.OPEN_FILE) if b.id and b.status in ACTIVE_STATUSES]


def place(workspace: Path, name: str, task: str | None = None, scope: str | None = None, *,
          own: bool = False) -> tuple[Path, str]:
    """Where a new line goes: the ledger name in the scope that holds its task, and the task.

    `task` names an open task anywhere in the workspace; "-" means the scope's own list. With neither, the line goes
    on the one task in progress when there is exactly one, and to the scope's own list otherwise. `own`: that one
    task is looked for in this scope's record only, so the line stays where this scope's readers find it.
    """
    home = ledger_path(workspace, name, scope)
    if task == "-":
        return home, ""
    roots = [home.parent] + [p.parent for p in ledgers(workspace)
                             if p.name == tf.OPEN_FILE and p.parent != home.parent and in_record(p)]
    if task:
        for root in roots:
            if any(ident == task for ident, _ in _tasks(_text(root / tf.OPEN_FILE))):
                return root / name, task
        raise WriteError(f"{task} is not an open task here. Name an open one, or leave --task out for the "
                         "scope's own list")
    working = [(root, ident) for root in (roots[:1] if scope or own else roots) for ident in in_progress(root / tf.OPEN_FILE)]
    return (working[0][0] / name, working[0][1]) if len(working) == 1 else (home, "")


# What a task says about where it stands, in the order a reader wants it.
STATED = (("progress", "Progress"), ("next", "Next"), ("blocker", "Blocker"), ("blocked_by", "Blocked by"),
          ("worktree", "Worktree"))
WAITING = ("review", "verifying")


def _standing(path: Path) -> list[tuple[int, dict, str]]:
    """The open tasks of a scope that say where they stand, each with its rank: 0 somebody is on it, 1 it waits for
    a review, 2 it only says how far it is or what is in its way. A task that only waits for another is not news."""
    from task_context import ACTIVE_STATUSES, parse_tasks_text

    out = []
    for task in parse_tasks_text("tasks:\n" + tf.body(_text(record(path)), "tasks")):
        status = str(task.get("status") or "").lower()
        rank = 0 if status in ACTIVE_STATUSES else 1 if status in WAITING else 2
        if not is_closed("tasks", status) and (rank < 2 or task.get("progress") or task.get("blocker")):
            out.append((rank, task, status))
    return out


def progress(path: Path, *, title: str = "# Handoff", level: int = 2, width: int = 0, most: int = 0) -> str:
    """Where a scope stands, as the page a handoff file used to be: what the scope says for itself, then every task
    somebody is on, or that says how far it is or what is in its way. "" when nothing is said. `title` and `level`
    (the heading depth of a task) let another page take it in.

    A page that is printed at every start stays short: `width` is the most characters of one statement, and `most`
    the most tasks, the ones somebody is on first. A line then says how many more there are.
    """
    def cut(value) -> str:
        said = ", ".join(value) if isinstance(value, list) else str(value)
        return said if not width or len(said) <= width else said[:width].rsplit(" ", 1)[0] + " ..."

    def own(task: dict, key: str):
        # As it was meant: a quoted value without its quotes and escapes, a block (`|`, `>`) as its text.
        block = "\n".join(task.get("raw", [])) + "\n"
        whole = tf.one_line(block, key, tf.field_depth(block))
        return task.get(key) if whole is None else whole

    text = _text(record(path))
    out = [f"- **{key.capitalize()}:** {cut(value)}" for key in tf.SCALARS if (value := tf.scalar(text, key))]
    rows = _standing(path)
    shown = sorted(rows, key=lambda row: row[0])[:most] if most else rows
    for _, task, status in shown:
        said = [f"- **{label}:** {cut(value)}" for key, label in STATED if (value := own(task, key))]
        out += [*([""] if out else []), f"{'#' * level} {task['id']}: {short(str(task.get('title') or ''))} ({status or 'todo'})",
                *said]
    if len(rows) > len(shown):
        out += ["", f"{len(rows) - len(shown)} more task(s) here say where they stand: `loop entry <ID>` prints one."]
    return "\n".join([*([title, ""] if title else []), *out]) + "\n" if out else ""


def in_short(path: Path) -> str:
    """A scope's standing in one line, for a page that does not list its tasks. "" when nothing is said there."""
    ranks = Counter(rank for rank, _, _ in _standing(path))
    said = [f"{ranks[rank]} {what}" for rank, what in ((0, "in progress"), (1, "waiting for a review"),
                                                       (2, "with a note on where they stand")) if ranks[rank]]
    return ", ".join(said)


def stated(path: Path, key: str, task: str = "") -> str:
    """What the scope says for itself, or what one of its open tasks says: `progress`, `next`, `blocker`."""
    text = _text(record(path))
    if not task:
        return tf.scalar(text, key)
    from task_context import parse_tasks_text

    piece = next((piece for ident, piece in _tasks(text) if ident == task), "")
    whole = tf.one_line(piece, key, tf.field_depth(piece)) if piece else None
    return str((parse_tasks_text(piece) or [{}])[0].get(key) or "") if whole is None else whole


@locking
def state(path: Path, task: str = "", **values: str) -> str:
    """Set `progress`, `next` or `blocker` on an open task or, with no task, for the scope itself. An empty value
    takes the field out. Returns where it was written."""
    path = Path(path)
    unknown = sorted(set(values) - set(tf.SCALARS))
    if unknown:
        raise WriteError(f"unknown field(s): {', '.join(unknown)}. Fields: {', '.join(tf.SCALARS)}")
    values = {key: check(value, key, NOTE_MAX) for key, value in values.items()}
    text = _text(record(path)) or tf.header()
    if not task:
        for key, value in values.items():
            text = tf.put_scalar(text, key, value)
        _store(record(path), text)
        return tf.OPEN_FILE

    def change(piece: str, depth: int) -> str:
        for key, value in values.items():
            piece = tf.put_field(piece, key, depth, value)
        return piece

    text = _change(text, tf.OPEN_FILE, task, change)
    if text is None:
        raise WriteError(f"{task} is not an open task of this scope")
    _store(record(path), text)
    return f"{tf.OPEN_FILE} (on {task})"


@locking
def put_list(path: Path, ident: str, name: str, values: list[str]) -> bool:
    """Write a list field of one open task or gate (`proof`, `acceptance`). False when it is not an open one."""
    path = Path(path)
    changed = _change(_text(record(path)), path.name, ident, lambda text, depth: tf.put_items(text, name, depth, values))
    if changed is None:
        return False
    _store(record(path), changed)
    return True


@locking
def add_item(path: Path, ident: str, name: str, value: str) -> bool:
    """Add one item to a list field of one open task or gate. False when it is not an open one."""
    path = Path(path)
    changed = _change(_text(record(path)), path.name, ident,
                      lambda text, depth: tf.put_items(text, name, depth, [*tf.items(text, name, depth), value]))
    if changed is None:
        return False
    _store(record(path), changed)
    return True


@locking
def add_note(path: Path, ident: str, claim: str, *, day: str, status: str = "", task: str = "", **tails: str) -> str | None:
    """Add one decision, question or finding to the scope's record: on an open task, or in the scope's own list.

    Returns where it went. None when an open line of this kind already says the same.
    """
    path = Path(path)
    kind = KINDS[path.name]
    if kind in BLOCKS:
        raise WriteError(f"{path.name} holds entries of several lines: `loop write` adds one")
    if not re.fullmatch(ID, ident):
        raise WriteError(f"id {ident!r} is not of the form D-012")
    found = notes(path)
    if any(note.id.lower() == ident.lower() for note in found):
        raise WriteError(f"{ident} already exists; use the next free id")
    try:
        line = tf.make_note(ident, day, status or FIRST_STATUS[kind], claim, **tails)
    except ValueError as exc:
        raise WriteError(str(exc)) from None
    said = tf.parse_note(line).claim.lower()
    if any(not note.archived and note.claim.lower() == said for note in found if note.id):
        return None
    new = _text(record(path)) or tf.header()
    if not task:
        _store(record(path), tf.put_list(new, kind, [*tf.items(new, kind, 0), line]))
        return tf.OPEN_FILE
    new = _change(new, tf.OPEN_FILE, task,
                  lambda text, depth: tf.put_items(text, kind, depth, [*tf.items(text, kind, depth), line]))
    if new is None:
        raise WriteError(f"{task} is not an open task of this scope")
    _store(record(path), new)
    return f"{tf.OPEN_FILE} (on {task})"


@locking
def set_note(path: Path, ident: str, status: str, **tails: str) -> bool:
    """Give one line another status where it sits; a tail given (an answer) replaces the one it has.
    False when the scope has no such line."""
    path = Path(path)
    kind = KINDS[path.name]

    def changed(values: list[str]) -> list[str] | None:
        for at, value in enumerate(values):
            note = tf.parse_note(value)
            if note.id and note.id.lower() == ident.lower():
                try:
                    return [*values[:at], tf.with_status(note, status, **tails), *values[at + 1:]]
                except ValueError as exc:
                    raise WriteError(str(exc)) from None
        return None

    # An open one first; a settled one is changed where it is, and upkeep brings it back when that opens it again.
    for target in (record(path), archive(path)):
        text = _text(target)
        own = changed(tf.items(text, kind, 0))
        if own is not None:
            return _store(target, tf.put_list(text, kind, own)) or True
        seen: Counter[str] = Counter()
        for task, piece in _tasks(text):
            seen[task] += 1
            got = changed(tf.items(piece, kind, tf.field_depth(piece)))
            if got is not None:
                # The task that holds the line, not the first of that id.
                new = _change(text, tf.OPEN_FILE, task, lambda block, depth, got=got: tf.put_items(block, kind, depth, got),
                              nth=seen[task] - 1)
                return _store(target, new) or True
    return False


@locking
def settle(path: Path, finished: Callable[[Block], bool], limit: int | None = None) -> list[str]:
    """Move this ledger's finished entries to the scope's archive file, and back the ones that are open again.

    A task goes as its short record (`task_file.compact`) and leaves its unanswered questions with the scope; a
    gate goes whole. A line moves only when it is the scope's own: one written on a task stays with its task.
    `finished(block)` alone decides the side. Returns the ids that moved out.
    """
    path = Path(path)
    kind = KINDS[path.name]
    new, old = _sides(path)
    lifted: list[str] = []
    if not in_record(path):
        return []
    if kind in BLOCKS:
        live, past = _entries(new, path.name), _entries(old, path.name, True)
        out = [b for b in live if b.id and finished(b)][:limit]
        # What leaves is these entries themselves, never "every entry of that id": two entries somebody gave one id
        # are two entries, and the one still open stays.
        leaving = {id(b) for b in out}
        # An entry on both sides under one title is a move cut short: the open copy counts, the other goes. Under
        # two titles they are two entries somebody gave one id, and both stay.
        twice = {(b.id, b.title) for b in live if b.id}
        back = [b for b in past if b.id and (b.id, b.title) not in twice and not finished(b)]
        drop = {id(b) for b in back} | {id(b) for b in past if (b.id, b.title) in twice}
        if not out and not drop:
            return []
        moved = []
        for block in out:
            text = block.text
            if kind == "tasks":
                depth = tf.field_depth(text)
                asked = tf.items(text, "doubts", depth)
                stay = [v for v in asked if (n := tf.parse_note(v)).id and not is_closed("doubts", n.status)]
                if stay:
                    lifted += stay
                    text = tf.put_items(text, "doubts", depth, [v for v in asked if v not in stay])
                text = tf.compact(text)
            moved.append(replace(block, text=text))
        kept = _cat([b for b in past if id(b) not in drop] + moved)
        left = _cat([b for b in live if id(b) not in leaving] + back)
        both = _cat(live + back)
    else:
        # Each line with the words it was written in: a line that stays is not written again, so one somebody
        # wrapped over two lines, and a comment between two lines, stay as they are.
        mine = [(value, tf.parse_note(value, kind)) for value in tf.items(new, kind, 0)]
        theirs = [(value, tf.parse_note(value, kind, "", True)) for value in tf.items(old, kind, 0)]
        out = [pair for pair in mine if pair[1].id and finished(_as_block(pair[1]))][:limit]
        leaving = {id(pair) for pair in out}
        twice = {(n.id, n.claim) for _, n in mine if n.id}
        back = [pair for pair in theirs if pair[1].id and (pair[1].id, pair[1].claim) not in twice
                and not finished(_as_block(pair[1]))]
        drop = {id(pair) for pair in back} | {id(pair) for pair in theirs if (pair[1].id, pair[1].claim) in twice}
        if not out and not drop:
            return []
        kept = [pair[0] for pair in theirs if id(pair) not in drop] + [value for value, _ in out]
        left = [pair[0] for pair in mine if id(pair) not in leaving] + [value for value, _ in back]
        both = [value for value, _ in mine] + [value for value, _ in back]
    put = tf.put_body if kind in BLOCKS else tf.put_list
    opened = put(new or tf.header(), kind, left)
    if lifted:
        opened = tf.put_list(opened, "doubts", [*tf.items(opened, "doubts", 0), *lifted])
    # Never a moment in which an entry is in neither file: what comes back is in the open record before the archive
    # lets go of it, and what leaves is in the archive before the open record lets go of it. A run cut short between
    # two of these writes leaves an entry in both files, which the next run reads as a move cut short and finishes.
    writes = [(archive(path), put(old or tf.header(True), kind, kept)), (record(path), opened)]
    if out and back:
        writes.insert(0, (record(path), put(new or tf.header(), kind, both)))
    elif not out:
        writes.reverse()
    for target, text in writes:
        _store(target, text)
    return [entry.id if kind in BLOCKS else entry[1].id for entry in out]


# ------------------------------------------------------------------------------------ reading and saving


def read(path: Path) -> list[Block]:
    """Every entry of a ledger, with the text between them in a plain file: the archived ones first."""
    path = Path(path)
    if in_record(path):
        return _record_read(path)
    return blocks_of(path.name, load(path))


def live(path: Path) -> list[Block]:
    """The entries that are not archived."""
    return [block for block in read(path) if not block.archived]


def _live_mark(path: Path) -> str:
    return f"# {LIVE_MARK}\n" if path.suffix == ".yml" else f"<!-- {LIVE_MARK} -->\n"


def load(path: Path) -> str:
    """A ledger's full text in either layout: archived entries, a mark, the open ones. "" when there is none."""
    path = Path(path)
    if path.name in OLD and in_record(path):
        return progress(path) if path.name == HANDOFF else _record_load(path)
    if not path.is_file():
        return ""
    return decode(path.read_bytes())  # never a character dropped: a save writes back what was read


@locking
def save(path: Path, text: str) -> bool:
    """Write a ledger's full text back, in the layout it has. Returns whether anything changed.

    In a record this is for tasks and gates. A decision, a question or a finding is one line there, and a line is
    added or changed by itself (`add_note`, `set_note`), never by writing every line again.
    """
    path = Path(path)
    if path.name == HANDOFF and in_record(path):
        raise WriteError(f"{HANDOFF} is not a file in this workspace: `loop record handoff` writes what changed on "
                         "the task it is about")
    if is_ledger(path) and in_record(path):
        return _record_save(path, text)
    if path.is_file() and decode(path.read_bytes()) == text:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return True


@locking
def append(path: Path, text: str) -> None:
    """Add text to the end of a ledger of either layout."""
    save(path, load(path) + text)


def rows(path: Path, *, archived: bool = False) -> list[dict]:
    """The entries of a ledger as `id, date, status, title` and the rest of a `Block`."""
    return [vars(block) for block in read(path) if block.id and block.archived == archived]


def ledgers(workspace: Path) -> list[Path]:
    """Every ledger of the workspace and its scopes that has something in it, by its name."""
    products = Path(workspace) / "plan" / "products"
    scopes = [p for p in sorted(products.glob("*")) if p.is_dir() and not is_link(p.lstat())]
    out: list[Path] = []
    for root in (Path(workspace), *scopes):
        if not in_record(root / tf.OPEN_FILE):
            out += [root / name for name in KINDS if (root / name).is_file()]
            continue
        sides = _sides(root / tf.OPEN_FILE)
        # In a record a ledger is a kind of entry, not a file: named when the scope holds one of that kind.
        out += [root / name for name, kind in KINDS.items() if kind == "tasks"
                or any(tf.body(text, kind).strip() if kind in BLOCKS else _notes(text, kind) for text in sides)]
    return out


def find(workspace: Path, ident: str) -> list[tuple[Path, Block]]:
    """Entries with this id, open or archived, in every ledger."""
    return [(path, block) for path in ledgers(workspace) for block in read(path) if block.id.lower() == ident.lower()]


FOUND_MOST = 40
# How a listing of what is open counts each kind. A decision or a finding has no word that finishes it, so it is
# not listed as open: it is found by its words.
OPEN_SAID = {"tasks": "task(s) not done", "gates": "gate(s) not passed", "doubts": "question(s) not resolved"}


ROOT_SCOPE = "platform"  # the name every scope command gives the workspace's own level


def _asked(workspace: Path) -> dict[tuple[Path, str], tuple[str, bool]]:
    """How `loop doubts` reads every question, by its scope's folder and its id: its status (`open`, `deferred`,
    `resolved`) and whether it blocks. A decision can retire a question whose own line still says open."""
    from doubts import parse

    return {(Path(doubt.source).resolve().parent, doubt.id): (doubt.status, doubt.is_open and doubt.blocking)
            for doubt in parse(workspace, all_scopes=True) if doubt.source}


def search(workspace: Path, words: str, *, kind: str = "", open_only: bool = False,
           scope: str = "") -> list[tuple[Path, Block]]:
    """Entries that hold every one of these words, in any letter case: the open ones first. `kind` keeps one kind
    of entry (`decisions`, `evidence`, `doubts`, `tasks`, `gates`); `scope` one sub-product, or `platform` for the
    workspace's own level. `open_only` leaves out what a status has finished, and of the archive everything but a
    task, a gate or a question that is open again where it sits: a question stands as `loop doubts` reads it, so
    both say the same. With no words it is what is open: every task not done, gate not passed and question not
    resolved."""
    wanted = [word.lower() for word in words.split()]
    if not wanted and not open_only:
        return []
    kinds = {kind} if kind else set(KINDS.values()) if wanted else BY_STATUS
    home = None
    if scope:
        home = (Path(workspace) if scope == ROOT_SCOPE else ledger_path(workspace, tf.OPEN_FILE, scope).parent).resolve()
    asked = _asked(workspace) if open_only and "doubts" in kinds else {}
    found = []
    for path in ledgers(workspace):
        if KINDS[path.name] not in kinds or (home and path.parent.resolve() != home):
            continue
        for block in read(path):
            if not block.id or not all(word in block.text.lower() for word in wanted):
                continue
            by_status = KINDS[path.name] in BY_STATUS
            if KINDS[path.name] == "doubts" and asked:  # a line the question parser never read stands as it says itself
                status, blocking = asked.get((path.parent.resolve(), block.id), (block.status, False))
                block = replace(block, status=status, blocking=blocking)
            if open_only and (is_closed(path, block.status) or (block.archived and not by_status)):
                continue
            found.append((path, block))
    return sorted(found, key=lambda row: row[1].archived)


def where(path: Path, block: Block) -> str:
    """The file an entry is in and, for a line, the task it is written on."""
    path = Path(path)
    if not in_record(path):
        return path.name
    return (tf.ARCHIVE_FILE if block.archived else tf.OPEN_FILE) + (f" - on {block.task}" if block.task else "")


# ------------------------------------------------------------------------------------------- writing


def check(value: str, name: str, limit: int) -> str:
    value = " ".join((value or "").split())
    if len(value) > limit:
        raise WriteError(f"{name} is {len(value)} characters, over the {limit} limit. Shorten it: the line is all "
                         "that is kept.")
    return value


def _same(ident: str, text: str) -> str:
    """What makes two entries the same: every word but their own id and the day they were written."""
    body = re.sub(r"(?m)^\s*[-*]\s+\*\*Date[^*]*\*\*.*$", "", text.replace(ident, "", 1))
    return hashlib.sha256(" ".join(body.lower().split()).encode("utf-8", "replace")).hexdigest()


@locking
def add(path: Path, ident: str, text: str) -> str | None:
    """Add one task or gate, or one entry of a plain file; returns its file. None when the same entry is there."""
    path = Path(path)
    text = text.strip("\n") + "\n"
    if uses_record(path):
        return _record_add(path, ident, text)
    found = blocks_of(path.name, load(path))
    if any(b.id.lower() == ident.lower() for b in found):
        raise WriteError(f"{ident} already exists; change it with `loop write status`, or use the next free id")
    if any(_same(b.id, b.text) == _same(ident, text) for b in found if b.id):
        return None
    if path.suffix == ".yml":
        # Before whatever closes the file (a gates file ends in a code fence).
        at = max((i for i, b in enumerate(found) if b.id), default=len(found) - 1) + 1
    else:
        at = len(found)
        if found:
            found[-1].text = found[-1].text.rstrip("\n") + "\n\n"
    found.insert(at, Block(ident, text))
    if at and not found[at - 1].text.endswith("\n"):
        found[at - 1].text += "\n"
    save(path, "".join(b.text for b in found))
    return path.name


def next_id(path: Path, prefix: str) -> str:
    """The next free number in the series this ledger already uses, archived entries included.

    Free in the whole workspace, not only in this scope: a sub-product's first task is not the platform's
    `TASK-001` again, so a command that names an id (`loop verify done`, `loop worktree add`) means one entry."""
    path = Path(path)
    ids = [b.id for b in read(path) if b.id]
    series = Counter(m.group(1) for i in ids if (m := re.fullmatch(r"(.+)-\d+", i)))
    lead = series.most_common(1)[0][0] if series else prefix
    try:
        here = path.resolve()
        ids += [b.id for other in ledgers(workspace_of(path)) if other.name == path.name and other.resolve() != here
                for b in read(other) if b.id]
    except OSError:
        pass  # a scope that cannot be read keeps its own numbers: this one still gets a number free here
    used = [int(m.group(1)) for i in ids if (m := re.fullmatch(rf"{re.escape(lead)}-(\d+)", i, re.I))]
    return f"{lead}-{max(used, default=0) + 1:03d}"


# -------------------------------------------------------------------------------------- tasks and gates

SHORT = {"title": 200, "name": 200, "phase": 60, "gate": 60, "status": 30, "priority": 10, "owner": 80, "step": 60,
         "track": 60, "scope": 60, "max_files": 10, "max_loc": 10, "type": 40, "test_seam": 300, "origin": 200,
         "note": NOTE_MAX, "why": NOTE_MAX, "problem": NOTE_MAX, "detail": NOTE_MAX, "review_note": NOTE_MAX,
         "progress": NOTE_MAX, "next": NOTE_MAX, "blocker": NOTE_MAX, "worktree": 300, "branch": 120}
LISTS = {"acceptance": 300, "criteria": 300, "references": 200, "blocked_by": 60, "depends_on": 60, "decided_by": 60,
         "tasks": 60}
IN_LINE = ("blocked_by", "depends_on", "decided_by", "tasks")
NEEDS = {"tasks": ("title", "acceptance"), "gates": ("name", "criteria")}


def _scalar(value: str) -> str:
    """Plain when YAML reads it back as the same string, quoted otherwise. A value that opens with `id:` is quoted
    too: as a list item it would read as the start of a task."""
    if (re.fullmatch(r"[A-Za-z0-9_./(<][^#]*", value) and ": " not in value and not value.endswith(":")
            and not value.startswith("id:")):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def yaml_entry(kind: str, ident: str, fields: dict, *, head: str = "") -> str:
    """One task or gate in the ledger's own shape, every field known and within its limit.

    `head` is the first line of an entry already there: the new one takes its indent and its form.
    """
    unknown = sorted(set(fields) - set(SHORT) - set(LISTS))
    if unknown:
        raise WriteError(f"unknown field(s): {', '.join(unknown)}. Fields: {', '.join([*SHORT, *LISTS])}")
    owned = sorted(set(fields) & {"worktree", "branch"})
    if owned:
        # A session start removes the folder a finished task names: only the command that made it may name it.
        raise WriteError(f"{', '.join(owned)} is written by `loop worktree add {ident}`, not given by hand")
    missing = [name for name in NEEDS[kind] if not fields.get(name)]
    if missing:
        raise WriteError(f"{ident} needs {', '.join(missing)}")
    first = NEEDS[kind][0]  # what it is, then where it stands, then the rest as given
    fields = {first: fields[first], "status": "todo" if kind == "tasks" else "blocked", **fields}
    # Read as every reader reads a status: its first word, whatever spaces, quotes or capitals came with it.
    said = " ".join(str(fields["status"]).split()).strip("\"'`*_ ").lower()
    if re.split(r"[\s,;.(]", said)[0] in CLOSED | AS_DONE:
        raise WriteError(f"{ident} cannot be created as {said}: a task is done by `loop verify done`, and a gate "
                         "passes by `loop write status`, with what proved it")
    pad = " " * (len(head) - len(head.lstrip())) if head else "  "
    listed = head.lstrip().startswith("-") if head else kind == "tasks"
    out = [f"{pad}- id: {ident}" if listed else f"{pad}{ident}:"]
    for name, value in fields.items():
        if name in LISTS:
            given = [value] if isinstance(value, str) else value
            items = [check(str(v), name, LISTS[name]) for v in given if str(v).strip()]
            if name in IN_LINE:
                out.append(f"{pad}  {name}: [{', '.join(items)}]")
            else:
                out += [f"{pad}  {name}:", *(f"{pad}    - {_scalar(item)}" for item in items)]
        elif str(value).strip():
            out.append(f"{pad}  {name}: {_scalar(check(str(value), name, SHORT[name]))}")
    return "\n".join(out) + "\n"


def ledger_path(workspace: Path, name: str, scope: str | None = None) -> Path:
    if not scope:
        return Path(workspace) / name
    products = Path(workspace) / "plan" / "products"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", scope) or not (products / scope).is_dir():
        raise WriteError(f"unknown scope: {scope}")
    return products / scope / name


@exclusive("TASKS.yml")
def write_entries(workspace: Path, kind: str, given: list[dict], scope: str | None = None) -> list[str]:
    """Add tasks or gates. All of them are checked before the first is written."""
    name, prefix = ("TASKS.yml", "TASK") if kind == "tasks" else ("GATES.yml", "G")
    path = ledger_path(workspace, name, scope)
    in_one = uses_record(path)
    there = [b for b in read(path) if b.id]
    head = there[0].text.split("\n", 1)[0] if there else ""
    if in_one and kind == "gates" and head.lstrip().startswith("-"):
        head = ""  # a record's gates are a mapping: `- id:` there would read as a task
    taken = {b.id.lower() for b in there}
    ready: dict[str, str] = {}
    for row in given:
        row = dict(row)
        ident = str(row.pop("id", "") or "")
        if kind == "gates" and not re.fullmatch(GATE_ID, ident):
            raise WriteError("a gate needs an id of the form G-BUILD-01")
        if ident and kind == "tasks" and not re.fullmatch(ID, ident):
            raise WriteError(f"id {ident!r} is not of the form {prefix}-012")
        if ident and (ident.lower() in taken or ident in ready):
            raise WriteError(f"{ident} already exists; change it with `loop write status`, or use the next free id")
        ident = ident or next_id(path, prefix)
        while ident in ready:
            lead, number = ident.rsplit("-", 1)
            ident = f"{lead}-{int(number) + 1:03d}"
        ready[ident] = yaml_entry(kind, ident, row, head=head)
    if not in_one and not path.is_file():
        put(path, f"{kind}:\n")
    out = []
    for ident, text in ready.items():
        went = add(path, ident, text)
        out.append(f"{ident} -> {went}" if went else f"{ident} skipped: the same entry is already there")
    return out


@locking
def set_fields(path: Path, ident: str, fields: dict[str, str]) -> bool:
    """Set one-line fields on one task or gate, the rest untouched. A value is written as given: quote it first."""
    path = Path(path)
    if in_record(path):
        return _record_set_fields(path, ident, fields)
    blocks = blocks_of(path.name, load(path))
    hit = max((i for i, b in enumerate(blocks) if b.id == ident), default=-1)
    out = []
    for i, block in enumerate(blocks):
        if i != hit:
            out.append(block.text)
            continue
        lines = block.text.splitlines(keepends=True)
        pad = " " * (len(lines[0]) - len(lines[0].lstrip()) + 2)
        for name, value in fields.items():
            at = next((i for i, line in enumerate(lines) if re.match(rf"{pad}{re.escape(name)}:", line)), None)
            if at is None:
                at = max(i for i, line in enumerate(lines) if line.strip()) + 1
                lines.insert(at, "")
                if not lines[at - 1].endswith("\n"):
                    lines[at - 1] += "\n"
            lines[at] = f"{pad}{name}: {value}\n"
        out.append("".join(lines))
    if hit >= 0:
        save(path, "".join(out))
    return hit >= 0


@exclusive("TASKS.yml")
def set_status(workspace: Path, ident: str, status: str, note: str = "", scope: str | None = None) -> Path:
    """Change a task's or a gate's status. Closing a task stays behind the check that already guards it."""
    status = check(status, "status", SHORT["status"]).lower()
    note = check(note, "note", NOTE_MAX)
    if not re.fullmatch(r"[a-z][a-z_-]*", status):
        raise WriteError(f"status {status!r} is not one word")
    for name in ("TASKS.yml", "GATES.yml"):
        path = ledger_path(workspace, name, scope)
        if not any(b.id == ident for b in read(path)):
            continue
        if name == "TASKS.yml" and status in (CLOSED - DROPPED) | AS_DONE:
            raise WriteError(f"a task is done only through `loop verify done {ident}`")
        if name == "GATES.yml" and status in CLOSED - DROPPED - {"passed"}:
            raise WriteError("a gate is `passed`, with --note naming the evidence that passed it")
        if name == "GATES.yml" and status not in ("blocked", "pending") and not note:
            raise WriteError(f"a {status} gate needs --note naming the evidence or the person behind it")
        if status in DROPPED and not note:
            raise WriteError(f"{ident} closes without being done: --note says why")
        set_fields(path, ident, {"status": status, **({"note": _scalar(note)} if note else {})})
        return path
    raise WriteError(f"{ident} is not a task or a gate here. A doubt closes with `loop doubts resolve` or `defer`; "
                     "a decision with a new one that names it in --supersedes")


# -------------------------------------------------------------------------------------------- command


def _given(pairs: list[str]) -> dict:
    out: dict = {}
    for pair in pairs:
        name, eq, value = pair.partition("=")
        if not eq:
            raise WriteError(f"--set takes field=value, got {pair!r}")
        if name in IN_LINE:
            out.setdefault(name, []).extend(v.strip() for v in value.split(","))
        elif name in LISTS:
            out.setdefault(name, []).append(value)
        else:
            out[name] = value
    return out


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(
        prog="loop write", description="Add tasks and gates, change a status, or print entries by id.",
        epilog="Questions: loop doubts add. Decisions, evidence, handoff and memory: loop record.")
    parser.add_argument("--workspace", default=None)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for kind in ("task", "gate"):
        one = sub.add_parser(kind, help=f"Add one {kind}, or several from a JSON list.")
        one.add_argument("--id", default="")
        one.add_argument("--set", action="append", default=[], metavar="FIELD=VALUE",
                         help=f"Repeat for each field, and for each item of a list. Needed: {', '.join(NEEDS[kind + 's'])}. "
                              f"Others: {', '.join(f for f in [*SHORT, *LISTS] if f not in NEEDS[kind + 's'])}.")
        one.add_argument("--json", default="", help="A file holding a list of entries; - reads stdin.")
        one.add_argument("--scope", default=None)
    status = sub.add_parser("status", help="Change a task's or a gate's status.")
    status.add_argument("id")
    status.add_argument("status")
    status.add_argument("--note", default="")
    status.add_argument("--scope", default=None)
    entry = sub.add_parser("entry", help="Print entries by id, open or archived, or find them by their words.")
    entry.add_argument("ids", nargs="*")
    entry.add_argument("--find", default="", metavar="WORDS",
                       help="List the entries that hold every one of these words: one line each, the open ones first.")
    entry.add_argument("--open", action="store_true",
                       help="What is open: every task not done, gate not passed and question not resolved, one line "
                            "each. With --find: leave out the archive and what a status has finished.")
    entry.add_argument("--kind", default="", choices=["", *KINDS.values()], help="With --find or --open: only this kind of entry.")
    entry.add_argument("--scope", default="", help="With --find or --open: only this sub-product (`platform`: only "
                                                   "the workspace's own level).")
    for one in sub.choices.values():
        one.add_argument("--workspace", default=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    workspace = resolve_workspace(args.workspace)
    try:
        if args.cmd in ("task", "gate"):
            if args.json:
                given = json.loads(sys.stdin.read() if args.json == "-" else Path(args.json).read_text(encoding="utf-8"))
            else:
                given = {**({"id": args.id} if args.id else {}), **_given(args.set)}
            given = given if isinstance(given, list) else [given]
            if not all(isinstance(row, dict) for row in given):
                raise WriteError("--json holds a list of objects, one per entry")
            for line in write_entries(workspace, args.cmd + "s", given, args.scope):
                print(line)
            return 0
        if args.cmd == "status":
            path = set_status(workspace, args.id, args.status, args.note, args.scope)
            shown = record(path) if in_record(path) else path
            print(f"{args.id}: {args.status} ({shown.relative_to(workspace).as_posix()})")
            return 0
    except (ValueError, OSError) as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    if args.find.strip() or args.open:
        listing = not args.find.strip()  # what is open is listed whole; what a search finds is cut at FOUND_MOST
        if args.ids:
            print("refused: name ids, or --find WORDS, or --open: not both", file=sys.stderr)
            return 1
        if listing and args.kind and args.kind not in BY_STATUS:
            print(f"refused: --open lists tasks, gates and questions. No status finishes one of the {args.kind}: "
                  f"find it by its words, `loop entry --find \"<words>\" --kind {args.kind}`", file=sys.stderr)
            return 1
        try:
            found = search(workspace, args.find, kind=args.kind, open_only=args.open, scope=args.scope)
        except ValueError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 1
        for path, block in found if listing else found[:FOUND_MOST]:
            folder = path.parent.relative_to(workspace).as_posix()
            short_line = listing or KINDS[path.name] in BLOCKS
            stands = block.status + (", blocking" if block.blocking else "")
            first = f"{block.id} | {stands} | {block.title}" if short_line else block.text.strip().splitlines()[0]
            print(f"{first}    [{'' if folder == '.' else folder + '/'}{where(path, block)}]")
        if listing:
            count = Counter(KINDS[path.name] for path, _ in found)
            said = ", ".join(f"{count[kind]} {name}" for kind, name in OPEN_SAID.items() if count[kind])
            print((f"{len(found)} open: {said}" if len(count) > 1 else said) + ". `loop entry <ID>` prints one whole."
                  if found else "nothing is open")
            return 0
        if len(found) > FOUND_MOST:
            print(f"... and {len(found) - FOUND_MOST} more: add a word, or --kind, --scope or --open")
        if not found:
            print(f"nothing holds: {args.find}", file=sys.stderr)
        return 0 if found else 1
    if not args.ids:
        print("refused: name an id, --find WORDS, or --open", file=sys.stderr)
        return 1
    missing = 0
    for ident in args.ids:
        found = find(workspace, ident)
        for path, block in found:
            folder = path.parent.relative_to(workspace).as_posix()
            print(f"# {'' if folder == '.' else folder + '/'}{where(path, block)}\n{textwrap.dedent(block.text).strip()}\n")
        if not found:
            missing += 1
            print(f"{ident}: no such entry", file=sys.stderr)
    return 1 if missing else 0


if __name__ == "__main__":
    raise SystemExit(main())
