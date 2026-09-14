#!/usr/bin/env python3
"""Loud failures: a runtime step that fell back on an exception says so.

59 of 105 `except Exception` handlers in the runtime swallowed the error and returned a
default. In the routers that meant a phase computed on a failure looked exactly like a
phase computed on real state - `build_phase` read "no source tree" on any exception,
which routes a built product back to scaffold. "Error swallowing and dilution" is a
named class of silent failure in production agent runtimes, and those failures lived
longest in the seams between components (arXiv:2606.14589).

`note()` records where and what. `manifest_lines()` renders what this process
collected as a `## Degraded` block in the session manifest, where the agent reads it
before acting on anything the failing step computed. Dependency-free and never raises,
so any module can call it from inside an exception handler.
"""

from __future__ import annotations

import atexit
import os
import sys

_NOTES: list[dict] = []
MAX_NOTES = 50
_REPORTER = {"registered": False}


def _report_at_exit() -> None:
    """One stderr line per process, so a degraded CLI run is visible outside the manifest."""
    if not _NOTES or os.environ.get("LOOP_QUIET_DEGRADED") == "1":
        return
    try:
        listed = "; ".join(f"{n['where']} ({n['error']})" for n in _NOTES[:5])
        more = f"; +{len(_NOTES) - 5} more" if len(_NOTES) > 5 else ""
        print(f"loop: {len(_NOTES)} runtime step(s) fell back on an error: {listed}{more}", file=sys.stderr)
    except Exception:  # noqa: BLE001
        return


def note(where: str, exc: BaseException) -> None:
    try:
        entry = {"where": str(where), "error": f"{type(exc).__name__}: {exc}"[:240]}
        if entry not in _NOTES:
            _NOTES.append(entry)
        if len(_NOTES) > MAX_NOTES:
            del _NOTES[:-MAX_NOTES]
        if not _REPORTER["registered"]:
            atexit.register(_report_at_exit)
            _REPORTER["registered"] = True
    except Exception:  # noqa: BLE001 - recording a failure must never become one
        return


def notes() -> list[dict]:
    return list(_NOTES)


def clear() -> None:
    _NOTES.clear()


def manifest_lines() -> list[str]:
    if not _NOTES:
        return []
    lines = [
        "",
        "## Degraded",
        "",
        "A runtime step fell back on an error. Anything it computed may be wrong - fix it, or "
        "say why the result still holds (`docs/shared/needs-a-decision.md`).",
        "",
    ]
    lines.extend(f"- `{item['where']}` - {item['error']}" for item in _NOTES[:10])
    if len(_NOTES) > 10:
        lines.append(f"- ... and {len(_NOTES) - 10} more")
    return lines
