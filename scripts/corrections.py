#!/usr/bin/env python3
"""Corrections: each time a person (or a review) says "that was wrong", one line in `.loop/corrections.jsonl`.

A correction is the raw material of the ratchet (docs/FACTORY.md, F1). One occurrence is a note; a class
seen twice with no registered check is a prompt to propose one (skills/hookify-rules/enforcement-ladder.md):
`loop correct` says so, and the morning brief lists it.

One JSON object per line:

    {"id": "C-<12 hex>", "at": "<iso utc>", "text": "...", "class": "<slug>", "evidence": ["..."],
     "escaped": "<sha or ''>", "source": "cli|review|revise-plan|triage", "run_id": "<scheduled run id or ''>"}

`escaped` names the commit that let a bug reach a person (triage records it); the factory report maps it to
the run that made the commit. Inside a scheduled run's worktree the record goes to the main workspace the
runner named, like a parked action, so the person's report sees it. Recording is allowed unattended: it
changes nothing but this log.

The log keeps MAX_RECORDS lines, and the trim never drops an escaped-bug record (the HOLD's evidence): every
escaped record stays, plus the newest others up to the cap. One run records at most RUN_CAP corrections, so a
run cannot flood the log.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

LOG = ".loop/corrections.jsonl"
SOURCES = ("cli", "review", "revise-plan", "triage")
CLASS = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
SHA = re.compile(r"^[0-9a-f]{4,40}$")
LADDER = "skills/hookify-rules/enforcement-ladder.md"
PROPOSE_AT = 2  # a class counts once it has happened twice; one occurrence is a note
MAX_RECORDS = 2000  # the bounded tail, as long as the event log's; escaped records are kept beyond it
RUN_CAP = 100  # corrections one scheduled run may record


class CorrectionError(ValueError):
    """A correction that cannot be recorded: no text, a bad class, source or sha."""


def _home(workspace: Path | str) -> Path:
    """Where the log lives: the main workspace when called from inside a scheduled run's worktree."""
    from scheduled_run import home_workspace

    return home_workspace(workspace)


def path(workspace: Path | str) -> Path:
    return _home(workspace) / LOG


def load(workspace: Path | str) -> list[dict]:
    """Every correction that parses, oldest first. A torn line is skipped (and noted), never fatal."""
    import event_store

    log = path(workspace)
    if not log.is_file():
        return []
    return event_store._lines(log, "corrections.load")  # noqa: SLF001 - the one torn-line reader


def counts(workspace: Path | str) -> Counter:
    """How many times each class was recorded."""
    return Counter(str(item.get("class") or "") for item in load(workspace) if item.get("class"))


def _covered(workspace: Path | str) -> set[str]:
    """Classes a registered check names, proposed or accepted. An unreadable registry covers nothing."""
    import checks

    try:
        registry = checks.load(workspace)
    except checks.CheckError:
        return set()
    return {str(check.get("class") or "") for check in registry["checks"] if isinstance(check, dict)} - {""}


def uncovered(workspace: Path | str) -> list[tuple[str, int]]:
    """(class, count) for every class seen PROPOSE_AT times or more that no check in plan/CHECKS.json names,
    most frequent first."""
    covered = _covered(workspace)
    return sorted(((name, n) for name, n in counts(workspace).items() if n >= PROPOSE_AT and name not in covered),
                  key=lambda pair: (-pair[1], pair[0]))


def propose_line(klass: str, n: int) -> str:
    return f"class {klass} seen {n} times and no check covers it: propose one ({LADDER})"


def _redact(text: object) -> str:
    from pending_writes import _redact as redact  # the runner's redaction, then the safeguard's patterns

    return redact(text)


def _resolve_sha(workspace: Path, sha: str) -> str:
    """The full commit id when the code's repository knows it, else the hex the caller gave."""
    value = str(sha or "").strip().lower()
    if not value:
        return ""
    if not SHA.match(value):
        raise CorrectionError(f"--escaped takes a commit sha (4-40 hex digits), not {sha!r}")
    try:
        import verification

        root = verification.code_root(Path(workspace))
        found = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "--quiet", f"{value}^{{commit}}"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", check=False,
                               timeout=30)
        full = found.stdout.strip()
        if found.returncode == 0 and SHA.match(full):
            return full
    except (OSError, subprocess.SubprocessError):
        pass
    return value


def _is_escaped(line: str) -> bool:
    try:
        item = json.loads(line)
    except ValueError:
        return False
    return isinstance(item, dict) and bool(str(item.get("escaped") or "").strip())


def _trim(log: Path, limit: int | None = None) -> None:
    """Keep every escaped-bug record and the newest others, `limit` lines in all when the escaped ones leave
    room, through a temp file so a crash never leaves half a log."""
    limit = MAX_RECORDS if limit is None else limit
    lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    if len(lines) <= limit:
        return
    escaped = {index for index, line in enumerate(lines) if _is_escaped(line)}
    others = [index for index in range(len(lines)) if index not in escaped]
    room = max(0, limit - len(escaped))
    kept = escaped | set(others[len(others) - room:] if room else [])
    temp = log.with_name(log.name + ".tmp")
    temp.write_text("".join(f"{lines[index]}\n" for index in sorted(kept)), encoding="utf-8", newline="\n")
    os.replace(temp, log)


def _append(log: Path, record: dict) -> None:
    """One line, on a line of its own even after a torn write, then the bounded tail (escaped records kept)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    lead = ""
    if log.is_file() and log.stat().st_size:
        with log.open("rb") as handle:
            handle.seek(-1, 2)
            lead = "" if handle.read(1) == b"\n" else "\n"
    with log.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(lead + json.dumps(record, sort_keys=True) + "\n")
    try:
        _trim(log)
    except OSError:
        pass


def record(workspace: Path | str, text: str, klass: str, *, evidence: list[str] | tuple = (), escaped: str = "",
           source: str = "cli", run_id: str | None = None) -> dict:
    """Append one correction and return it. Allowed unattended; the record carries the run's id."""
    import unattended

    clean = " ".join(str(text or "").split())
    if not clean:
        raise CorrectionError("a correction needs the text of what went wrong")
    klass = str(klass or "").strip().lower()
    if not CLASS.match(klass):
        raise CorrectionError(f"--class takes a slug (a-z, 0-9 and '-', up to 64), not {klass!r}")
    if source not in SOURCES:
        raise CorrectionError(f"--source is one of {', '.join(SOURCES)}, not {source!r}")
    run = str(run_id if run_id is not None else unattended.run_id(workspace) or "")
    if run and sum(1 for item in load(workspace) if str(item.get("run_id") or "") == run) >= RUN_CAP:
        raise CorrectionError(f"run {run} already recorded {RUN_CAP} corrections, the most one run may: record "
                              "the class once with its evidence instead of once per site")
    entry = {
        "id": f"C-{uuid.uuid4().hex[:12]}",
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "text": _redact(clean),
        "class": klass,
        "evidence": [_redact(item) for item in evidence if str(item).strip()],
        "escaped": _resolve_sha(Path(workspace), escaped),
        "source": source,
        "run_id": run,
    }
    home = _home(workspace)
    _append(home / LOG, entry)
    try:
        import event_store

        event_store.append(home, "correction.recorded",
                           {"id": entry["id"], "class": klass, "source": source, "escaped": entry["escaped"],
                            "run_id": entry["run_id"]}, idempotency_key=f"correction:{entry['id']}")
    except Exception as exc:  # noqa: BLE001 - the correction is on disk; a missing event is a note
        from degraded import note

        note("corrections.record", exc)
    return entry


def cli(workspace: Path, args) -> int:
    """`loop correct "<text>" --class <slug> [--evidence ...] [--escaped <sha>] [--source ...]`."""
    try:
        entry = record(workspace, args.text, args.klass, evidence=args.evidence or [], escaped=args.escaped or "",
                       source=args.source)
    except CorrectionError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    n = counts(workspace)[entry["class"]]
    print(f"recorded {entry['id']}: class {entry['class']} seen {n} time{'s' if n != 1 else ''}")
    if n >= PROPOSE_AT and entry["class"] not in _covered(workspace):
        print(propose_line(entry["class"], n))
    return 0
