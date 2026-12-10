#!/usr/bin/env python3
"""Append-only, idempotent Loop lifecycle event store with payload redaction."""

from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]

# Append-only log with a bounded tail: session lifecycle appends twice per
# session, so an uncapped file grows forever. Oldest events drop first;
# pruning never fails the append. Note: an idempotency key older than the
# window re-appends on retry instead of deduplicating - acceptable for a
# diagnostic log, and the window (~1000 sessions) makes it rare.
MAX_EVENTS = 2000


def _lines(path: Path, where: str) -> list[dict[str, Any]]:
    """Every event that parses. A torn or corrupt line is skipped with a degraded note:
    the log is the session record now, and one bad line must not hide the rest."""
    events: list[dict[str, Any]] = []
    torn = 0
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except ValueError:
            torn += 1
            continue
        if isinstance(item, dict):
            events.append(item)
        else:
            torn += 1
    if torn:
        try:
            from degraded import note

            note(where, ValueError(f"{torn} unreadable line(s) skipped in {path.name}"))
        except Exception:  # noqa: BLE001 - reporting a torn line must never fail the read
            pass
    return events


def _trim(destination: Path) -> None:
    """Keep the newest MAX_EVENTS lines, through a temp file so a crash never leaves half a log."""
    lines = destination.read_text(encoding="utf-8").splitlines()
    if len(lines) <= MAX_EVENTS:
        return
    temp = destination.with_name(destination.name + ".tmp")
    temp.write_text("\n".join(lines[-MAX_EVENTS:]) + "\n", encoding="utf-8", newline="\n")
    os.replace(temp, destination)


def _policy(root: Path = ROOT) -> dict[str, Any]:
    return json.loads((root / "manifests" / "events.json").read_text(encoding="utf-8"))


def _redact(value: Any, sensitive: set[str]) -> Any:
    if isinstance(value, dict):
        return {key: "[REDACTED]" if key.lower() in sensitive else _redact(item, sensitive) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact(item, sensitive) for item in value]
    return value


def append(workspace: Path, event_type: str, payload: dict[str, Any] | None = None, *,
           idempotency_key: str, root: Path = ROOT) -> dict[str, Any]:
    policy = _policy(root)
    if event_type not in policy["events"]:
        raise ValueError(f"unknown event type: {event_type}")
    if not idempotency_key.strip():
        raise ValueError("idempotency key is required")
    destination = workspace / ".loop" / "events.jsonl"
    destination.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, Any] | None = None
    if destination.exists():
        for item in _lines(destination, "event_store.append"):
            if item.get("idempotency_key") == idempotency_key:
                existing = item
                break
    if existing:
        if existing.get("type") != event_type:
            raise ValueError("idempotency key already belongs to another event type")
        return existing
    clean = _redact(payload or {}, set(policy["sensitive_keys"]))
    event_id = hashlib.sha256(f"{event_type}|{idempotency_key}".encode("utf-8")).hexdigest()[:20]
    event = {"version": 1, "id": event_id, "type": event_type,
             "recorded_at": datetime.now(timezone.utc).isoformat(),
             "idempotency_key": idempotency_key, "payload": clean}
    with destination.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(event, sort_keys=True) + "\n")
    try:
        _trim(destination)
    except OSError:
        pass
    return event


def read(workspace: Path, event_type: str | None = None) -> list[dict[str, Any]]:
    path = workspace / ".loop" / "events.jsonl"
    if not path.exists():
        return []
    return [item for item in _lines(path, "event_store.read") if event_type is None or item.get("type") == event_type]
