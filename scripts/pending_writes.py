"""Queue for writes that need a human decision.

Deliberately narrow. A workspace's own memory is written directly at closeout -
routing it here made every session end with a chore, so nobody ever drained the
queue and memory stopped updating. What lands here is what a human actually has
to judge:

- a parent workspace proposing a change into a sub-product (which plan is wrong
  is a judgment call, and one workspace must never silently rewrite another)
- agent-authored skill files
- an irreversible step (deploy, worker merge, push) parked as an action record in
  `.loop/pending/actions/`. A person approves each one by id; the approval is bound to
  what it covers (`action_binding`), so a moved head or a changed source voids it.
- a registered check waiting to be accepted (`check-accept`, staged by `loop checks propose`
  and bound to the check's hash and its proof's baseline). Here the approval is the whole step:
  it marks the check accepted in plan/CHECKS.json, and is refused if the check moved since the
  proposal or its baseline holds a key the proof did not run with.
  Inside a scheduled run's worktree the records live in the main workspace the runner
  named (LOOP_RUN_HOME), so `loop pending list` there shows what the run parked.

Staging is idempotent by content, so a repeated session is a no-op rather than a
new copy (AGENTS.md non-negotiable #8).
"""

from __future__ import annotations
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

import json
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path, PurePosixPath
from uuid import uuid4

import unattended


def pending_root(workspace: Path) -> Path:
    return workspace / ".loop" / "pending"


def pending_memory_dir(workspace: Path) -> Path:
    return pending_root(workspace) / "memory"


def pending_skills_dir(workspace: Path) -> Path:
    return pending_root(workspace) / "skills"


def pending_files_dir(workspace: Path) -> Path:
    return pending_root(workspace) / "files"


def pending_actions_dir(workspace: Path | str) -> Path:
    """The main workspace's folder when called from inside a scheduled run's worktree (one call site, so
    staging, listing and every state change agree on where a record lives)."""
    from scheduled_run import home_workspace

    return pending_root(home_workspace(workspace)) / "actions"


# Product-state files another workspace may *propose* a change to. Nothing else is
# writable across workspaces, and the guard is re-checked at approve time so a
# hand-edited pending file cannot widen it.
PENDING_FILE_ALLOWLIST = {
    "DOUBTS.md",
    "HANDOFF.md",
    "DECISIONS.md",
    "CURRENT_STATE.md",
}
PENDING_FILE_ALLOWED_PREFIXES = ("plan/",)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normalize_file_target(relative_path: str) -> str:
    """Validate a staged file target. Raises ValueError when it is not allowed."""
    raw = str(relative_path or "").strip().replace("\\", "/").lstrip("/")
    if not raw:
        raise ValueError("empty target path")
    path = PurePosixPath(raw)
    if path.is_absolute() or any(part in ("..", "") for part in path.parts):
        raise ValueError(f"target path must stay inside the workspace: {relative_path}")
    normalized = path.as_posix()
    if normalized in PENDING_FILE_ALLOWLIST:
        return normalized
    if any(normalized.startswith(prefix) for prefix in PENDING_FILE_ALLOWED_PREFIXES):
        return normalized
    allowed = ", ".join(sorted(PENDING_FILE_ALLOWLIST)) + ", plan/*"
    raise ValueError(f"target not allowed for cross-workspace writes: {normalized} (allowed: {allowed})")


def content_key(target: str, action: str, content: str) -> str:
    """Stable identity for a proposed write, so re-proposing it is a no-op."""
    digest = sha256("\x00".join((target, action, content.strip())).encode("utf-8"))
    return digest.hexdigest()[:16]


def stage_memory_write(workspace: Path, *, target: str, action: str, content: str, reason: str) -> str | None:
    """Propose a memory write.

    Returns None when an identical proposal is already queued. Staging runs at
    every closeout, and an unapproved proposal is by definition not yet in
    MEMORY.md - so without this guard the same entry re-stages every session and
    the queue grows without bound (AGENTS.md non-negotiable #8, idempotent
    workflows). Identity is the content itself, not a caller-supplied id.
    """
    key = content_key(target, action, content)
    for item in list_pending(workspace):
        if item.get("kind") == "memory" and item.get("content_key") == key:
            return None

    pending_memory_dir(workspace).mkdir(parents=True, exist_ok=True)
    write_id = uuid4().hex[:12]
    payload = {
        "id": write_id,
        "created_at": _now(),
        "target": target,
        "action": action,
        "content": content,
        "content_key": key,
        "reason": reason,
        "status": "pending",
    }
    path = pending_memory_dir(workspace) / f"{write_id}.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return write_id


def stage_file_write(
    workspace: Path,
    *,
    relative_path: str,
    action: str,
    content: str,
    reason: str,
    origin: dict | None = None,
) -> str | None:
    """Propose a change to a product-state file - typically from another workspace.

    Returns the write id, or None when the same `origin.finding_id` is already
    staged, so a repeated session never piles up duplicate notes.
    """
    target = normalize_file_target(relative_path)
    origin = dict(origin or {})
    finding_id = origin.get("finding_id")
    if finding_id:
        for item in list_pending(workspace):
            if item.get("kind") == "file" and (item.get("origin") or {}).get("finding_id") == finding_id:
                return None

    pending_files_dir(workspace).mkdir(parents=True, exist_ok=True)
    write_id = uuid4().hex[:12]
    payload = {
        "id": write_id,
        "created_at": _now(),
        "relative_path": target,
        "action": action if action in ("append", "replace") else "append",
        "content": content,
        "reason": reason,
        "origin": origin,
        "status": "pending",
    }
    path = pending_files_dir(workspace) / f"{write_id}.json"
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return write_id


# Parked actions: proposed -> approved -> done, or rejected; an open one lapses to expired.
ACTION_TTL_DAYS = 7
ACTION_NAMES = ("deploy", "worker-merge", "push", "pr-ready", "comment", "ticket-create", "ticket-close", "other",
                "check-accept", "issue-draft")
# Actions whose approval is the step itself: approving runs it at once and closes the record (no command to run).
SELF_APPLYING = ("check-accept",)
OPEN_ACTION_STATES = ("proposed", "approved")
_ACTION_ID = re.compile(r"^act-[0-9a-f]{12}$")


class PendingError(ValueError):
    """A parked action that cannot move: unknown, expired, in the wrong state, or nobody is watching."""


def action_binding(*parts: str) -> str:
    """What one approval covers. Any part changing (a new head, another env, a source edit) needs a new one."""
    return sha256("\x1f".join(str(part) for part in parts).encode("utf-8")).hexdigest()[:16]


def _now_dt() -> datetime:
    stamp = datetime.fromisoformat(_now())
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=timezone.utc)


def _expired(record: dict, now: datetime) -> bool:
    """Past expires_at, or no readable expiry at all: an approval with no end date is not one."""
    try:
        expires = datetime.fromisoformat(str(record.get("expires_at") or ""))
    except ValueError:
        return True
    return now >= (expires if expires.tzinfo else expires.replace(tzinfo=timezone.utc))


def _effective_status(record: dict, now: datetime) -> str:
    status = str(record.get("status") or "")
    return "expired" if status in OPEN_ACTION_STATES and _expired(record, now) else status


def _redact(text: object) -> str:
    """Credential values never reach a record on disk: the runner's redaction (the values of this process's
    secret-named variables, whatever their shape, and the chain's patterns), then the patterns the safeguard
    hook blocks on."""
    from safeguard_hook import SECRET_VALUES
    from scheduled_run import redact

    clean = redact(text)
    for label, pattern in SECRET_VALUES:
        clean = pattern.sub(lambda _match, label=label: f"[redacted {label}]", clean)
    return clean


def _read_action(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        _degraded_note("pending_writes._read_action", exc)
        return None
    if not isinstance(data, dict) or data.get("kind") != "action" or data.get("id") != path.stem:
        return None
    return data


def _write_action(workspace: Path | str, record: dict) -> None:
    folder = pending_actions_dir(workspace)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{record['id']}.json"
    tmp = folder / f".{record['id']}.{uuid4().hex[:6]}.tmp"
    tmp.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)


def _all_actions(workspace: Path | str) -> list[dict]:
    folder = pending_actions_dir(workspace)
    if not folder.is_dir():
        return []
    records = (_read_action(path) for path in sorted(folder.glob("act-*.json")))
    return [record for record in records if record is not None]


def _load_action(workspace: Path | str, action_id: str) -> dict:
    """The stored record. The id is checked first, so it can never name a path outside the folder."""
    if not _ACTION_ID.match(str(action_id or "")):
        raise PendingError(f"unknown action: {action_id}")
    path = pending_actions_dir(workspace) / f"{action_id}.json"
    record = _read_action(path) if path.is_file() else None
    if record is None:
        raise PendingError(f"unknown action: {action_id}")
    return record


def _matches(record: dict, action: str, subject: str, binding: str) -> bool:
    return (record.get("action"), record.get("subject"), record.get("binding")) == (action, subject, binding)


def run_ids(record: dict) -> set[str]:
    """Every run that parked this step: the one that staged it and those that staged it again."""
    more = record.get("run_ids") if isinstance(record.get("run_ids"), list) else []
    return {str(run) for run in [record.get("run_id"), *more] if run}


def stage_action(
    workspace: Path | str,
    *,
    action: str,
    subject: str,
    binding: str,
    command: str,
    reason: str,
    evidence: list[str] | tuple = (),
    run_id: str = "",
) -> dict:
    """Park an irreversible step for a person.

    Allowed while unattended: parking is how an unattended run hands the step over. Staging
    the same step again returns the open record, so a retrying run never queues a copy; a later
    run that parks it again is added to the record's run_ids, so its report still names it. A new
    deploy (or worker merge) supersedes the older proposals for the same target that cover
    something else - attended only, so a run cannot close what a person has not seen.
    """
    if action not in ACTION_NAMES:
        raise PendingError(f"unknown action name: {action} (known: {', '.join(ACTION_NAMES)})")
    if not str(subject or "").strip() or not str(binding or "").strip():
        raise PendingError("a parked action needs a subject and a binding")
    subject = _redact(subject)
    now = _now_dt()
    run_id = str(run_id or unattended.run_id(workspace) or "")
    for record in _all_actions(workspace):
        if _matches(record, action, subject, binding) and _effective_status(record, now) in OPEN_ACTION_STATES:
            if run_id and run_id not in run_ids(record):
                record["run_ids"] = [*(record.get("run_ids") if isinstance(record.get("run_ids"), list) else []),
                                     run_id]
                _write_action(workspace, record)
                _emit_parked(workspace, {**record, "run_id": run_id})
            return record
    record = {
        "id": f"act-{uuid4().hex[:12]}",
        "kind": "action",
        "action": action,
        "subject": subject,
        "binding": binding,
        "command": _redact(command),
        "reason": _redact(reason),
        "evidence": [_redact(item) for item in evidence],
        "run_id": run_id,
        "status": "proposed",
        "created_at": now.isoformat(),
        "expires_at": (now + timedelta(days=ACTION_TTL_DAYS)).isoformat(),
    }
    _write_action(workspace, record)
    if action in SUPERSEDES and not unattended.is_unattended(workspace):
        _supersede(workspace, record, now)
    if run_id:
        _emit_parked(workspace, record)
    return record


# Steps where only the newest proposal for a target can be right: an older one names a stale head or source
# (or, for check-accept, a check hash that no longer holds).
SUPERSEDES = ("deploy", "worker-merge", "check-accept")


def _supersede(workspace: Path | str, record: dict, now: datetime) -> None:
    """Older proposed deploys to the same environment (or merges into the same branch) that cover another chain
    or source would only wait to be approved by mistake: they close as rejected, naming the record that replaced
    them."""
    for old in _all_actions(workspace):
        if (old["id"] != record["id"] and old.get("action") == record["action"]
                and old.get("subject") == record["subject"]
                and old.get("binding") != record["binding"] and _effective_status(old, now) == "proposed"):
            old.update(status="rejected", rejected_at=now.isoformat(), parked_reason=old.get("reason", ""),
                       reason=f"superseded by {record['id']}", superseded_by=record["id"])
            _write_action(workspace, old)


def _emit_parked(workspace: Path | str, record: dict) -> None:
    """run.parked in the log of the workspace the record went to; ids only, never the command."""
    context = unattended.run_context(workspace)
    payload = {"run_id": record["run_id"], "job": context.get("job", ""), "slot": context.get("slot", ""),
               "count": 1, "ids": [record["id"]], "action": record["action"]}
    try:
        import event_store
        from scheduled_run import home_workspace

        event_store.append(home_workspace(workspace), "run.parked", payload,
                           idempotency_key=f"run:{record['run_id']}:parked:{record['id']}")
    except Exception as _degraded_exc:  # noqa: BLE001 - the record is on disk; a missing event is a note
        _degraded_note("pending_writes.run_parked", _degraded_exc)


def list_actions(workspace: Path | str, *, status: str | None = None) -> list[dict]:
    """Every parked action, newest first. An open one past its expiry reads as expired: it can no longer be approved or used."""
    now = _now_dt()
    rows = [dict(record, status=_effective_status(record, now)) for record in _all_actions(workspace)]
    rows = [row for row in rows if status is None or row["status"] == status]
    return sorted(rows, key=lambda row: (str(row.get("created_at", "")), str(row["id"])), reverse=True)


def approve_action(workspace: Path | str, action_id: str) -> dict:
    """A person's yes to one parked action. Never while unattended: approving is itself a parked step."""
    refused = unattended.refusal(workspace, "loop pending approve")
    if refused:
        raise PendingError(refused)
    record = _load_action(workspace, action_id)
    now = _now_dt()
    status = _effective_status(record, now)
    if status == "expired":
        raise PendingError(f"{action_id} expired at {record.get('expires_at')}: run the step again to park a fresh one")
    if status != "proposed":
        raise PendingError(f"{action_id} is {status or 'unreadable'}: only a proposed action can be approved")
    if record.get("action") in SELF_APPLYING:
        return _apply_self(workspace, record, now)
    record.update(status="approved", approved_at=now.isoformat())
    _write_action(workspace, record)
    return record


def _apply_self(workspace: Path | str, record: dict, now: datetime) -> dict:
    """A check-accept approval accepts the check in the same step, so the person runs one command. Refused,
    with nothing changed, when the check's hash moved since the proposal (checks.accept says why)."""
    import checks

    try:
        check = checks.accept(workspace, record)
    except checks.CheckError as exc:
        raise PendingError(f"{record['id']} refused: {exc}") from exc
    record.update(status="approved", approved_at=now.isoformat())
    _write_action(workspace, record)
    return complete_action(workspace, record["id"], evidence=f"accepted at hash {check.get('accepted_hash', '')}")


def approved_action(workspace: Path | str, *, action: str, subject: str, binding: str) -> dict | None:
    """The approved, unexpired, not yet done record for exactly this step, or None."""
    now = _now_dt()
    for record in _all_actions(workspace):
        if _matches(record, action, subject, binding) and _effective_status(record, now) == "approved":
            return record
    return None


def complete_action(workspace: Path | str, action_id: str, *, evidence: str = "") -> dict:
    """Close an approved action once its step ran, so the same approval cannot run it twice."""
    record = _load_action(workspace, action_id)
    if record.get("status") == "done":
        return record
    if record.get("status") != "approved":
        raise PendingError(f"{action_id} is {record.get('status')}: only an approved action can be completed")
    record.update(status="done", done_at=_now_dt().isoformat())
    if evidence:
        record["evidence"] = [*record.get("evidence", []), _redact(evidence)]
    _write_action(workspace, record)
    return record


def reject_action(workspace: Path | str, action_id: str) -> dict:
    """A person's no. The record stays, so the run report can still say what was parked and why. Never
    while unattended: a run that could reject what it parked could hide it from the person."""
    refused = unattended.refusal(workspace, "loop pending reject")
    if refused:
        raise PendingError(refused)
    record = _load_action(workspace, action_id)
    if record.get("status") == "rejected":
        return record
    if record.get("status") == "done":
        raise PendingError(f"{action_id} already ran: a done action cannot be rejected")
    record.update(status="rejected", rejected_at=_now_dt().isoformat())
    _write_action(workspace, record)
    return record


def list_pending(workspace: Path) -> list[dict]:
    items: list[dict] = []
    for folder, kind in (
        (pending_memory_dir(workspace), "memory"),
        (pending_skills_dir(workspace), "skill"),
        (pending_files_dir(workspace), "file"),
    ):
        if not folder.exists():
            continue
        for path in sorted(folder.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            data["kind"] = kind
            data["_path"] = str(path)
            if data.get("status") == "pending":
                items.append(data)
    items.extend(row for row in list_actions(workspace) if row["status"] in (*OPEN_ACTION_STATES, "expired"))
    return items


def _memory_target_path(workspace: Path, target: str) -> Path:
    from memory_paths import memory_file, soul_file, user_file

    if target == "user":
        return user_file(workspace)
    if target == "soul":
        return soul_file(workspace)
    return memory_file(workspace)


def _backup_target(path: Path, workspace: Path) -> None:
    """Pre-overwrite copy under `.loop/backups/`, pruned to 10 per file."""
    try:
        if not path.exists():
            return
        from datetime import datetime, timezone

        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dest_dir = workspace / ".loop" / "backups" / "pending-apply"
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"{path.stem}-{stamp}.md"
        dest.write_text(path.read_text(encoding="utf-8", errors="ignore"), encoding="utf-8")
        for old in sorted(dest_dir.glob(f"{path.stem}-*.md"))[:-10]:
            old.unlink(missing_ok=True)
    except Exception as _degraded_exc:
        _degraded_note("pending_writes._backup_target", _degraded_exc)
        pass


def _memory_replace_poison(before: str, content: str) -> str | None:
    """Refuse corrupted curator snapshots. Returns the reason, or None if safe."""
    headers = sum(1 for line in content.splitlines() if line.strip() == "# Memory")
    if headers > 1:
        return f"stacks {headers}x `# Memory` headers"
    if "§" not in before and "§" in content:
        return "injects § into a file that never used it"
    if len(before.strip()) > 500 and len(content.strip()) < len(before.strip()) // 2:
        return f"collapses {len(before.strip())} -> {len(content.strip())} chars (>50% loss)"
    return None


def approve_pending(
    workspace: Path,
    write_id: str | None = None,
    approve_all: bool = False,
    kind: str | None = None,
) -> list[str]:
    """Apply what a person approved. Refused while unattended; `approve_all` never approves an
    action record, because an irreversible step is approved one id at a time."""
    from memory_paths import user_skills_dir

    refused = unattended.refusal(workspace, "loop pending approve")
    if refused:
        raise PendingError(refused)
    if write_id and str(write_id).startswith("act-") and not approve_all:
        if kind not in (None, "action"):
            return []
        record = approve_action(workspace, write_id)
        if record.get("action") == "check-accept":
            import checks

            try:
                check = checks.find(checks.load(workspace), str(record["subject"]))
            except checks.CheckError:
                check = None
            return [f"accepted check {record['subject']} ({record['id']}): plan/CHECKS.json marks it accepted, and "
                    "`loop check` now blocks on it - commit the registry and the baseline together, from the "
                    f"workspace: {checks.commit_line(str(record['subject']), check)}"]
        return [f"approved action {record['id']} ({record['action']} {record['subject']}) - now run: {record['command']}"]

    results: list[str] = []
    skipped_actions = 0
    for item in list_pending(workspace):
        if kind and item.get("kind") != kind:
            continue
        if item["kind"] == "action":
            if approve_all and item.get("status") == "proposed":
                skipped_actions += 1
            continue
        if not approve_all and item.get("id") != write_id:
            continue
        if item["kind"] == "memory":
            target_path = _memory_target_path(workspace, str(item.get("target", "memory")))
            target_path.parent.mkdir(parents=True, exist_ok=True)
            if item.get("action") == "replace":
                before = target_path.read_text(encoding="utf-8", errors="ignore") if target_path.exists() else ""
                poison = _memory_replace_poison(before, str(item.get("content", "")))
                if poison is not None:
                    results.append(f"rejected poisoned memory write {item['id']}: {poison}")
                    Path(item["_path"]).unlink(missing_ok=True)
                    if not approve_all:
                        break
                    continue
                _backup_target(target_path, workspace)
                target_path.write_text(item["content"], encoding="utf-8")
                results.append(f"approved memory write {item['id']}")
            else:
                existing = target_path.read_text(encoding="utf-8") if target_path.exists() else ""
                entry = item["content"].strip()
                if entry and entry in existing:
                    results.append(f"skipped memory write {item['id']} (already present)")
                else:
                    _backup_target(target_path, workspace)
                    if "§" in existing:
                        sep = "\n§\n" if existing.strip() else ""
                        target_path.write_text(existing.rstrip() + sep + entry + "\n", encoding="utf-8")
                    else:
                        # Plain-markdown files stay plain-markdown: never leak
                        # the § separator into them (it fragments on next run).
                        bullet = entry if entry.startswith(("-", "*", "#")) or (entry and entry[0].isdigit()) else "- " + entry
                        sep = "\n" if existing.strip() else ""
                        target_path.write_text(existing.rstrip() + sep + bullet + "\n", encoding="utf-8")
                    results.append(f"approved memory write {item['id']}")
        elif item["kind"] == "file":
            try:
                target = normalize_file_target(str(item.get("relative_path", "")))
            except ValueError as exc:
                results.append(f"rejected file write {item['id']}: {exc}")
                Path(item["_path"]).unlink(missing_ok=True)
                if not approve_all:
                    break
                continue
            target_path = (workspace / target).resolve()
            if not str(target_path).startswith(str(workspace.resolve())):
                results.append(f"rejected file write {item['id']}: resolves outside workspace")
                Path(item["_path"]).unlink(missing_ok=True)
                if not approve_all:
                    break
                continue
            import loop_write

            if target_path.name in loop_write.OLD and loop_write.uses_record(target_path):
                # The record has no such file: writing one would leave text nothing reads, and in a sub-product
                # that has nothing yet it would turn the scope into one of the older layout. The note stays parked,
                # and a person records it with the command that writes that list.
                results.append(f"kept file write {item['id']}: {target} is a list inside TASKS.yml here. Record it with "
                               "`loop doubts add`, `loop record decision` or `loop record handoff`, then "
                               f"`loop pending reject {item['id']}`")
                if not approve_all:
                    break
                continue
            target_path.parent.mkdir(parents=True, exist_ok=True)
            if item.get("action") == "replace":
                target_path.write_text(item["content"], encoding="utf-8")
            else:
                existing = target_path.read_text(encoding="utf-8") if target_path.exists() else ""
                entry = item["content"].strip()
                sep = "\n\n" if existing.strip() else ""
                target_path.write_text(existing.rstrip() + sep + entry + "\n", encoding="utf-8")
            results.append(f"approved file write {item['id']} -> {target}")
        else:
            rel = item.get("relative_path", f"draft-{item['id']}.md")
            dest = user_skills_dir(workspace) / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(item["content"], encoding="utf-8")
            results.append(f"approved skill write {item['id']} -> skills/{rel}")
        Path(item["_path"]).unlink(missing_ok=True)
        if not approve_all:
            break
    if skipped_actions:
        results.append(f"skipped {skipped_actions} parked action(s): an irreversible step is approved "
                       "one id at a time - loop pending approve <id>")
    return results


def dedupe_pending(workspace: Path, *, dry_run: bool = False) -> list[str]:
    """Collapse queued writes that propose identical content, keeping the oldest.

    Queues built before staging became idempotent hold the same proposal dozens
    of times. Dropping the copies loses no information and makes the remainder
    reviewable, which is the point of a queue that needs a human.
    """
    results: list[str] = []
    seen: set[tuple[str, str]] = set()
    for item in sorted(list_pending(workspace), key=lambda i: str(i.get("created_at", ""))):
        kind = str(item.get("kind", ""))
        if kind == "action":
            continue  # deduped at stage time by action, subject and binding
        if kind == "memory":
            key = item.get("content_key") or content_key(
                str(item.get("target", "")), str(item.get("action", "")), str(item.get("content", ""))
            )
        elif kind == "file":
            key = content_key(
                str(item.get("relative_path", "")), str(item.get("action", "")), str(item.get("content", ""))
            )
        else:
            key = content_key(str(item.get("relative_path", "")), "skill", str(item.get("content", "")))

        if (kind, key) in seen:
            if not dry_run:
                Path(item["_path"]).unlink(missing_ok=True)
            results.append(f"{'would drop' if dry_run else 'dropped'} duplicate {kind} write {item['id']}")
            continue
        seen.add((kind, key))
    return results


def reject_pending(
    workspace: Path,
    write_id: str | None = None,
    reject_all: bool = False,
    kind: str | None = None,
) -> list[str]:
    """Drop what a person said no to. Refused while unattended, like approving."""
    refused = unattended.refusal(workspace, "loop pending reject")
    if refused:
        raise PendingError(refused)
    if write_id and str(write_id).startswith("act-") and not reject_all:
        if kind not in (None, "action"):
            return []
        record = reject_action(workspace, write_id)
        return [f"rejected action {record['id']} ({record['action']} {record['subject']})"]
    results: list[str] = []
    for item in list_pending(workspace):
        if kind and item.get("kind") != kind:
            continue
        if not reject_all and item.get("id") != write_id:
            continue
        if item["kind"] == "action":
            record = reject_action(workspace, item["id"])
            results.append(f"rejected action {record['id']} ({record['action']} {record['subject']})")
            continue
        Path(item["_path"]).unlink(missing_ok=True)
        results.append(f"rejected {item['kind']} write {item['id']}")
        if not reject_all:
            break
    return results
