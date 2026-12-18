#!/usr/bin/env python3
"""Write a decision or an evidence finding in its final shape, once.

`DOUBTS.md` has had a schema-shaped writer from the start - `doubts.add()`, with
`loop doubts resolve` and an instruction never to hand-edit the status. `DECISIONS.md`
and `EVIDENCE_LOG.md` never got one: skills were told "append the decision", so a model
wrote free-form prose. Those two are exactly the files that reached 225KB and 337KB,
and the one with a writer did not.

Compaction was the answer to that, and it is the wrong shape of answer. It runs after
the fact, rewrites a file that was never right, and has to be trusted not to lose
anything. The Compaction Cliff (arXiv:2608.22752, CIKM '26) measures what that costs
when the compactor is a model: production `/compact` preserved 53% of safety rules in
one round and 10% after five, across four model families. Their recommendation is to
classify and bound at **write** time and pin the critical class unchanged.

So a record is written in two pieces in one operation:

    the claim   -> stays inline, bounded, and is never rewritten again
    the argument -> goes straight to `plan/archive/`, where it was always going to end up

Nothing is moved later because nothing is ever in the wrong place. `loop archive`
remains as a backstop for records written by hand, and on a workspace that uses these
writers it finds nothing to do - which is the point.
"""

from __future__ import annotations

import argparse
import re
from datetime import date
from pathlib import Path

import loop_write
import task_file as tf

DECISIONS_FILE = "DECISIONS.md"
EVIDENCE_FILE = "EVIDENCE_LOG.md"
DECISIONS_DETAIL = "plan/archive/DECISIONS_DETAIL.md"
EVIDENCE_DETAIL = "plan/archive/EVIDENCE_SETTLED.md"

# The inline claim is what every citing file needs to read: what was decided, or what
# was found. 700 bytes is a long paragraph - enough to state a decision and its scope,
# short enough that a hundred of them stay inside the 120KB read ceiling with room to
# spare. Anything longer is the argument, and the argument has somewhere else to be.
CLAIM_MAX = 700

ID_PATTERN = re.compile(r"^[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*-\d+$")


class RecordError(ValueError):
    """A record that would not be readable, or would not stay bounded."""


def _existing_ids(path: Path, prefix: str) -> set[str]:
    if not loop_write.exists(path):
        return set()
    return set(
        re.findall(
            rf"(?m)^#{{2,4}}\s+({re.escape(prefix)}[A-Z0-9-]*\d+)\b",
            loop_write.load(path),
        )
    )


def _append(path: Path, header: str, block: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else header
    path.write_text(existing.rstrip("\n") + "\n\n" + block.rstrip() + "\n", encoding="utf-8")


def _check_claim(claim: str, kind: str) -> str:
    claim = " ".join(claim.split())
    if not claim:
        raise RecordError(f"a {kind} needs a one-paragraph claim")
    if len(claim) > CLAIM_MAX:
        raise RecordError(
            f"the inline {kind} is {len(claim)} chars, over the {CLAIM_MAX} ceiling.\n"
            f"State the {kind} in a paragraph and pass the reasoning as --detail - it is "
            f"kept in full, in the archive, and cited from here."
        )
    return claim


def _topic_line(title: str, decision: str) -> str:
    """A decision as one line: `Datastore: Postgres`. The title is the topic two plans are compared on, so it stays
    in front of what was decided, unless the decision already opens with it or the two do not fit one line.
    A finding is written the same way: its title says what was looked at."""
    title, decision = " ".join(title.split()).rstrip(":. ").replace(": ", " - "), " ".join(decision.split())
    if not title or not decision:
        return decision or title
    opens = decision.lower().startswith(title.lower())
    return decision if opens or len(title) + len(decision) + 2 > loop_write.NOTE_MAX else f"{title}: {decision}"


URL = re.compile(r"https?://[^\s)>\]\"']+")


def _add_line(workspace: Path, name: str, ident: str, prefix: str, claim: str, day: str, task: str | None,
              scope: str | None, **tails: str) -> dict:
    """One record: the decision or the finding is one line, on the task it belongs to. The line is all that is kept."""
    try:
        path, on = loop_write.place(workspace, name, task, scope)
        ident = ident or loop_write.next_id(path, prefix)
        went = loop_write.add_note(path, ident, claim, day=day, task=on, **tails)
    except loop_write.WriteError as exc:
        raise RecordError(str(exc)) from None
    if went is None:
        raise RecordError("the same line is already recorded; cite that one")
    folder = path.parent.relative_to(workspace).as_posix()
    return {"id": ident, "file": ("" if folder == "." else folder + "/") + went, "inline_bytes": len(claim), "detail": False}


@loop_write.exclusive("DECISIONS.md")
def add_decision(
    workspace: Path,
    *,
    decision_id: str,
    title: str,
    decision: str,
    detail: str = "",
    supersedes: str = "",
    on: str | None = None,
    task: str | None = None,
    scope: str | None = None,
) -> dict:
    """Record a decision: the claim inline, the argument in the archive.

    `hierarchy_drift.decision_entries()` reads the heading and `- **Decision:**`, and
    `doubts.supersessions()` reads `- **Supersedes:**`. Both are written here, so drift
    detection and supersession work on the record the moment it exists.

    In a workspace that keeps one record the decision is one line, on `task` (an open task's id; "-" for the
    scope's own list; left out, the one task in progress). The id may be left out there: the next free one is used.
    """
    stamp = on or date.today().isoformat()
    if loop_write.uses_record(loop_write.ledger_path(workspace, DECISIONS_FILE, scope)):
        if decision_id and not ID_PATTERN.match(decision_id):
            raise RecordError(f"decision id {decision_id!r} is not of the form D-M-070")
        return _add_line(workspace, DECISIONS_FILE, decision_id, "D", _topic_line(title, decision), stamp, task, scope,
                         supersedes=supersedes)
    if not ID_PATTERN.match(decision_id):
        raise RecordError(f"decision id {decision_id!r} is not of the form D-M-070")
    path = workspace / DECISIONS_FILE
    if decision_id in _existing_ids(path, "D-"):
        raise RecordError(f"{decision_id} already exists - amend it in place, or supersede it")

    decision = _check_claim(decision, "decision")

    lines = [f"## {decision_id}: {title.strip()}", f"- **Date:** {stamp}", f"- **Decision:** {decision}"]
    if supersedes.strip():
        lines.append(f"- **Supersedes:** {supersedes.strip()}")
    if detail.strip():
        lines.append(f"- **Detail:** `{DECISIONS_DETAIL}`")
        _append(
            workspace / DECISIONS_DETAIL,
            "# Decision detail - rationale, evidence and consequences\n\n"
            "Written here at the moment the decision was recorded. `DECISIONS.md` keeps the\n"
            "decision, its date and any `Supersedes:`; this keeps the argument.\n",
            f"## {decision_id}: {title.strip()}\n\n- **Date:** {stamp}\n\n{detail.strip()}",
        )

    _append(path, f"# Decision Log\n\nOne decision per entry. Detail in `{DECISIONS_DETAIL}`.\n", "\n".join(lines))
    return {"id": decision_id, "file": DECISIONS_FILE, "inline_bytes": len("\n".join(lines)), "detail": bool(detail.strip())}


@loop_write.exclusive("EVIDENCE_LOG.md")
def add_evidence(
    workspace: Path,
    *,
    evidence_id: str,
    title: str,
    finding: str,
    detail: str = "",
    source_type: str = "",
    confidence: str = "",
    on: str | None = None,
    source: str = "",
    task: str | None = None,
    scope: str | None = None,
) -> dict:
    """Record a finding: the claim inline, the sourcing in the archive.

    `type` and `confidence` stay inline because a reader judges the weight of a finding
    from them before deciding whether to open the sourcing.

    In a workspace that keeps one record the finding is one line with its `source` (a link or a citation), on
    `task` as a decision is. With no source given, the first link in `detail` is the source.
    """
    stamp = on or date.today().isoformat()
    if loop_write.uses_record(loop_write.ledger_path(workspace, EVIDENCE_FILE, scope)):
        if evidence_id and not ID_PATTERN.match(evidence_id):
            raise RecordError(f"evidence id {evidence_id!r} is not of the form E-M-270")
        cited = source.strip() or (URL.search(detail) or [""])[0]
        return _add_line(workspace, EVIDENCE_FILE, evidence_id, "E", _topic_line(title, finding), stamp, task, scope,
                         type=source_type, confidence=confidence, source=cited)
    if not ID_PATTERN.match(evidence_id):
        raise RecordError(f"evidence id {evidence_id!r} is not of the form E-M-270")
    path = workspace / EVIDENCE_FILE
    if evidence_id in _existing_ids(path, "E-"):
        raise RecordError(f"{evidence_id} already exists - add a new finding, or amend it in place")

    finding = _check_claim(finding, "finding")

    lines = [f"### {evidence_id}: {title.strip()}", f"- **Date:** {stamp}", f"- **Finding:** {finding}"]
    if source_type.strip():
        lines.append(f"- **Type:** {source_type.strip()}")
    if confidence.strip():
        lines.append(f"- **Confidence:** {confidence.strip()}")
    if detail.strip():
        lines.append(f"- **Sourcing:** `{EVIDENCE_DETAIL}`")
        _append(
            workspace / EVIDENCE_DETAIL,
            "# Evidence sourcing - citations, method and caveats\n\n"
            "Written here when the finding was recorded. `EVIDENCE_LOG.md` keeps the finding,\n"
            "its type and confidence; this keeps how it was established.\n",
            f"### {evidence_id}: {title.strip()}\n\n- **Date:** {stamp}\n\n{detail.strip()}",
        )

    _append(path, f"# Evidence Log\n\nOne finding per entry. Sourcing in `{EVIDENCE_DETAIL}`.\n", "\n".join(lines))
    return {"id": evidence_id, "file": EVIDENCE_FILE, "inline_bytes": len("\n".join(lines)), "detail": bool(detail.strip())}


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    parser = argparse.ArgumentParser(description="Record a decision or an evidence finding in its final shape.")
    parser.add_argument("kind", choices=("decision", "evidence", "handoff", "memory"))
    parser.add_argument("--workspace")
    parser.add_argument("--id", default="")
    parser.add_argument("--title", default="")
    parser.add_argument("--blocks", default="", help="handoff only: what is in the way. `none` clears it.")
    parser.add_argument("--next", dest="next_action", default="", help="handoff only: the next action. `none` clears it.")
    parser.add_argument("--command", default="", help="handoff only")
    parser.add_argument("--claim", required=True, help="The decision, the finding, or what changed. One paragraph.")
    parser.add_argument("--detail", default="", help="Rationale or sourcing. Not kept where the record is one line.")
    parser.add_argument("--supersedes", default="", help="decision only")
    parser.add_argument("--type", dest="source_type", default="", help="evidence only")
    parser.add_argument("--confidence", default="", help="evidence only")
    parser.add_argument("--source", default="", help="evidence only: the link or the citation behind the finding")
    parser.add_argument("--task", default=None, help="The open task this is about. Left out: the one task in progress.")
    parser.add_argument("--product", action="store_true", help="It is about the product, not one task.")
    parser.add_argument("--scope", default=None, help="A sub-product, when no task says which.")
    parser.add_argument("--date", dest="on", default=None)
    args = parser.parse_args(argv)

    workspace = resolve_workspace(args.workspace)
    task = "-" if args.product else args.task
    try:
        one_record = loop_write.uses_record(loop_write.ledger_path(workspace, tf.OPEN_FILE, args.scope))
        if args.kind == "memory":
            r = add_memory(workspace, note=args.claim, on=args.on)
            print(f"memory bullet written: {r['bullet_bytes']} bytes; "
                  f"{r['pushed']} older bullet(s) pushed to {MEMORY_LOG}")
            return 0
        if args.kind == "handoff":
            r = add_handoff(workspace, changed=args.claim, blocks=args.blocks, next_action=args.next_action,
                            command=args.command, on=args.on, task=task, scope=args.scope)
            if one_record:
                print(f"progress written in {r['file']}")
                return 0
            print(f"handoff entry written: {r['entry_bytes']} bytes; "
                  f"{r['pushed']} older entry(ies) moved out, in full")
            return 0
        if not one_record and (not args.id or not args.title):
            print("refused: --id and --title are required for a decision or a finding")
            return 1
        if args.kind == "decision":
            result = add_decision(
                workspace,
                decision_id=args.id,
                title=args.title,
                decision=args.claim,
                detail=args.detail,
                supersedes=args.supersedes,
                on=args.on,
                task=task,
                scope=args.scope,
            )
        else:
            result = add_evidence(
                workspace,
                evidence_id=args.id,
                title=args.title,
                finding=args.claim,
                detail=args.detail,
                source_type=args.source_type,
                confidence=args.confidence,
                on=args.on,
                source=args.source,
                task=task,
                scope=args.scope,
            )
    except (ValueError, loop_write.Busy) as exc:
        print(f"refused: {exc}")
        return 1

    if one_record:
        dropped = ". --detail is not kept: the line is the record" if args.detail.strip() else ""
        print(f"{result['id']} recorded in {result['file']}{dropped}")
        return 0
    where = " (detail kept in full)" if result["detail"] else ""
    print(f"{result['id']} recorded in {result['file']}: {result['inline_bytes']} bytes inline{where}")
    return 0



# ---------------------------------------------------------------------------
# Bringing records written before the writer existed into the same shape
# ---------------------------------------------------------------------------

# The writer keeps new records small. It does nothing for the ones already on disk:
# on the workspace this was built against, 7 decisions and 99 findings still carried
# their whole argument inline - 227KB between them, most of `EVIDENCE_LOG.md`.
#
# Normalizing is the same operation the writer performs, applied after the fact:
# keep the claim, move the argument, leave a pointer. It is deliberately not gated on
# reachability. That gate protects content still being argued about, and the content
# is the claim - which never moves. What moves is the sourcing, and the sourcing is
# one file away whether the work is open or settled.
#
# Runs once per shape version at session start, then never again.
SHAPE_VERSION = 1
SHAPE_MARKER = ".loop/record-shape.json"

CLAIM_FIELD = {"decision": ("decision",), "evidence": ("finding", "claim")}
POINTER_FIELD = {"decision": "Detail", "evidence": "Sourcing"}
KEEP_FIELDS = {"decision": ("date", "decision", "supersedes"), "evidence": ("date", "finding", "type", "confidence")}

_HEADING = re.compile(r"^(?P<hashes>#{2,4})\s+(?P<id>[A-Z][A-Z0-9-]*\d+)\s*[:.]?\s*(?P<title>.*)$")
_FIELD = re.compile(r"^\s*[-*]\s+\*\*(?P<key>[^:*]+?):?\*\*:?\s*(?P<value>.*)$")


def _split_records(text: str) -> list[dict]:
    """The file as an ordered stream of blocks, each either a record or not.

    Everything is a block, including the prose between records and the lettered
    section headings (`## E. AI capability reality`) that group them - those are not
    records, and an earlier version stashed them in a key it never wrote back, which
    silently dropped four of them. Reconstruction walks this list in order, so a block
    survives whether or not this module knows what to do with it.
    """
    lines = text.splitlines(keepends=True)
    blocks: list[dict] = [{"record": False, "lines": []}]
    for line in lines:
        stripped = line.strip()
        m = _HEADING.match(stripped)
        if m:
            blocks.append({
                "record": True,
                "id": m.group("id"),
                "level": len(m.group("hashes")),
                "lines": [line],
            })
            continue
        current = blocks[-1]
        if current["record"] and stripped.startswith("#"):
            depth = len(stripped) - len(stripped.lstrip("#"))
            if depth <= current["level"]:
                blocks.append({"record": False, "lines": [line]})
                continue
        current["lines"].append(line)
    for b in blocks:
        b["text"] = "".join(b["lines"])
    return [b for b in blocks if b["text"]]


def normalize(workspace: Path, kind: str, *, apply: bool = True) -> dict:
    """Rewrite legacy records into the shape the writer produces."""
    rel = DECISIONS_FILE if kind == "decision" else EVIDENCE_FILE
    detail_rel = DECISIONS_DETAIL if kind == "decision" else EVIDENCE_DETAIL
    path = workspace / rel
    result = {"file": rel, "normalized": [], "before": 0, "after": 0}
    if not path.is_file() or loop_write.in_record(path):
        return result

    text = path.read_text(encoding="utf-8", errors="ignore")
    result["before"] = result["after"] = len(text)
    blocks = _split_records(text)
    if not any(b["record"] for b in blocks):
        return result

    keep = KEEP_FIELDS[kind]
    moved: list[str] = []
    rebuilt: list[str] = []
    for rec in blocks:
        body = rec["text"]
        if not rec["record"]:
            rebuilt.append(body)
            continue
        fields: dict[str, str] = {}
        for line in rec["lines"][1:]:
            fm = _FIELD.match(line)
            if fm:
                fields.setdefault(fm.group("key").strip().lower(), fm.group("value").strip())
        claim = next((fields[k] for k in CLAIM_FIELD[kind] if fields.get(k)), "")
        # No claim field means the record predates the schema entirely. Trimming it
        # would leave a heading with nothing under it, which is how "reuse, don't
        # re-ask" becomes re-asking. Left exactly as written.
        if not claim or len(body) <= CLAIM_MAX + 300:
            rebuilt.append(body)
            continue

        heading = rec["lines"][0].rstrip("\n")
        kept = [heading]
        for key in keep:
            if fields.get(key):
                kept.append(f"- **{key.title()}:** {fields[key]}")
        kept.append(f"- **{POINTER_FIELD[kind]}:** `{detail_rel}`")
        rebuilt.append("\n".join(kept) + "\n")
        moved.append(rec["id"])
        if apply:
            _append(
                workspace / detail_rel,
                f"# {'Decision detail' if kind == 'decision' else 'Evidence sourcing'}\n\n"
                f"Normalized out of `{rel}`; the claim stays there.\n",
                body.rstrip(),
            )

    if not moved:
        return result
    new_text = "\n".join(b.rstrip("\n") for b in rebuilt).rstrip("\n") + "\n"
    result.update(normalized=moved, after=len(new_text))
    if apply:
        path.write_text(new_text, encoding="utf-8")
    return result


def retire_shape_marker(workspace: Path, version: int) -> None:
    """Remove the old standalone marker only after session.json holds its version."""
    import json
    from workspace_gc import local_path

    marker = workspace / SHAPE_MARKER
    try:
        if not local_path(workspace, marker) or not marker.is_file() or marker.stat().st_size > 100:
            return
        raw = marker.read_bytes()
        data = json.loads(raw)
        if (isinstance(data, dict) and set(data) == {"version", "on"}
                and data["version"] == version == SHAPE_VERSION
                and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(data["on"])) and marker.read_bytes() == raw):
            marker.unlink()
    except (OSError, ValueError):
        return


def normalize_all(workspace: Path, *, apply: bool = True, write_marker: bool = True) -> list[dict]:
    """Both record files, once per shape version."""
    import json

    marker = workspace / SHAPE_MARKER
    if marker.is_file():
        try:
            if json.loads(marker.read_text(encoding="utf-8")).get("version", 0) >= SHAPE_VERSION:
                return []
        except (ValueError, OSError):
            pass
    reports = [r for r in (normalize(workspace, k, apply=apply) for k in ("decision", "evidence")) if r["normalized"]]
    if apply and reports and write_marker:
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(json.dumps({"version": SHAPE_VERSION, "on": date.today().isoformat()}) + "\n", encoding="utf-8")
    return reports


# ---------------------------------------------------------------------------
# HANDOFF.md - the ledger that grew to 165KB with no writer at all
# ---------------------------------------------------------------------------

# A handoff entry answers three questions and nothing else: what changed, what that
# blocks, what to do next. Free-form, entries reached ~20KB each - a session narrative
# where three sentences were needed - and the file 165KB in the core read order.
#
# The writer bounds the entry *and* the ledger in one operation: it writes the new
# entry, and pushes the oldest past `HANDOFF_KEEP` into the log at the same moment. So
# the file is at its ceiling after every write, not after a later sweep.
HANDOFF_FILE = "HANDOFF.md"
HANDOFF_LOG = "plan/archive/HANDOFF_LOG.md"
HANDOFF_KEEP = 3
HANDOFF_FIELD_MAX = 500


@loop_write.exclusive("HANDOFF.md")
def add_handoff(
    workspace: Path,
    *,
    changed: str,
    blocks: str = "",
    next_action: str = "",
    command: str = "",
    on: str | None = None,
    task: str | None = None,
    scope: str | None = None,
) -> dict:
    """Write a handoff entry, and push the oldest out of the ledger in the same write.

    In a workspace that keeps one record there is no handoff file: what changed is the `progress` of the task it
    is about (`task` as for a decision), with its `next` and its `blocker`. A value of `none` clears one of those.
    """
    import state_budget

    for label, value in (("changed", changed), ("blocks", blocks), ("next", next_action)):
        flat = " ".join(value.split())
        if len(flat) > HANDOFF_FIELD_MAX:
            raise RecordError(
                f"--{label} is {len(flat)} chars, over the {HANDOFF_FIELD_MAX} ceiling.\n"
                "A handoff says what changed, what it blocks and what is next. The reasoning "
                "belongs in the decision or evidence record this cites."
            )
    if not changed.strip():
        raise RecordError("a handoff entry needs --changed")

    stamp = on or date.today().isoformat()
    if loop_write.uses_record(loop_write.ledger_path(workspace, tf.OPEN_FILE, scope)):
        try:
            path, on_task = loop_write.place(workspace, tf.OPEN_FILE, task, scope)
            said = {"progress": f"{' '.join(changed.split())} ({', '.join(filter(None, (stamp, command)))})"}
            for key, value in (("next", next_action), ("blocker", blocks)):
                if value.strip():
                    said[key] = "" if value.strip().lower() == "none" else value
            went = loop_write.state(path, task=on_task, **said)
        except loop_write.WriteError as exc:
            raise RecordError(str(exc)) from None
        folder = path.parent.relative_to(workspace).as_posix()
        return {"file": ("" if folder == "." else folder + "/") + went, "entry_bytes": len(said["progress"]), "pushed": 0,
                "size": loop_write.record(path).stat().st_size}
    suffix = f" ({command})" if command else ""
    entry = [f"## New {stamp}{suffix} - {' '.join(changed.split())}", ""]
    if blocks.strip():
        entry.append(f"- **Blocks:** {' '.join(blocks.split())}")
    if next_action.strip():
        entry.append(f"- **Next:** {' '.join(next_action.split())}")
    block = "\n".join(entry).rstrip() + "\n"

    path = workspace / HANDOFF_FILE
    text = loop_write.decode(path.read_bytes()) if path.is_file() else "# Handoff\n"
    head, entries = state_budget.split_ledger(text)

    # Standing sections stay, the new entry goes on top, and anything past the keep
    # window leaves now rather than waiting for a closeout to notice.
    keep = entries[: HANDOFF_KEEP - 1]
    push = entries[HANDOFF_KEEP - 1 :]
    if push:
        _append(
            workspace / HANDOFF_LOG,
            "# Handoff log - entries pushed out of HANDOFF.md\n\n"
            "Written here when the next entry was recorded. Full text, nothing summarized.\n",
            "\n".join(e["text"].rstrip("\n") for e in push),
        )

    rebuilt = head.rstrip("\n") + "\n\n" + block + "\n" + "\n".join(e["text"].rstrip("\n") for e in keep)
    path.write_text(rebuilt.rstrip("\n") + "\n", encoding="utf-8")
    return {"file": HANDOFF_FILE, "entry_bytes": len(block), "pushed": len(push), "size": len(rebuilt)}


# ---------------------------------------------------------------------------
# memories/MEMORY.md - the last core-read file without a writer
# ---------------------------------------------------------------------------

# Every other file in the session read order now bounds itself at write. This one
# still relied on rotation cleaning up afterwards, and sat at 186% of the 2,200-byte
# ceiling `memory_paths` has declared from the start.
#
# A memory bullet is what a future session must know, not the account of how this one
# found out. 300 bytes is a sentence and its consequence; the reasoning belongs in the
# decision or evidence record the bullet cites.
MEMORY_LOG = "plan/archive/MEMORY_LOG.md"
MEMORY_BULLET_MAX = 300
MEMORY_KEEP = 6


def add_memory(workspace: Path, *, note: str, on: str | None = None) -> dict:
    """Write a memory bullet, and push the oldest out in the same write."""
    import state_budget
    from memory_paths import MEMORY_CHAR_LIMIT, memory_file

    flat = " ".join(note.split())
    if not flat:
        raise RecordError("a memory bullet needs a note")
    if len(flat) > MEMORY_BULLET_MAX:
        raise RecordError(
            f"the bullet is {len(flat)} chars, over the {MEMORY_BULLET_MAX} ceiling.\n"
            "A memory bullet is what a future session must know. The reasoning belongs "
            "in the decision or evidence record it cites - `loop record decision`."
        )

    stamp = on or date.today().isoformat()
    bullet = f"- **{stamp}** {flat}\n"

    path = memory_file(workspace)
    text = path.read_text(encoding="utf-8", errors="ignore") if path.is_file() else "# Memory\n\n## Recent\n"
    head, entries = state_budget.split_bullets(text)

    keep = entries[: MEMORY_KEEP - 1]
    push = entries[MEMORY_KEEP - 1 :]
    # Trim further if the head plus the kept bullets would still breach the ceiling -
    # the head carries hand-written sections that are never rotated.
    while keep and len(head) + len(bullet) + sum(len(e["text"]) for e in keep) > MEMORY_CHAR_LIMIT:
        push.insert(0, keep.pop())
    if push:
        _append(
            workspace / MEMORY_LOG,
            "# Memory log - bullets pushed out of memories/MEMORY.md\n\n"
            "Written here when the next bullet was recorded. Full text, nothing summarized.\n",
            "".join(e["text"].rstrip("\n") + "\n" for e in push),
        )

    rebuilt = head.rstrip("\n") + "\n\n" + bullet + "".join(e["text"].rstrip("\n") + "\n" for e in keep)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(rebuilt.rstrip("\n") + "\n", encoding="utf-8")
    return {"file": str(path.name), "bullet_bytes": len(bullet), "pushed": len(push), "size": len(rebuilt)}

if __name__ == "__main__":
    raise SystemExit(main())
