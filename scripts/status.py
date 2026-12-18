#!/usr/bin/env python3
"""Write a quick STATUS.md snapshot for the active product workspace.

A workspace that keeps one record (`TASKS.yml`) gets the snapshot printed and no file, unless `--output` names one
or the run is unattended: then `STATUS.md` is written in the run's own copy of the workspace, for the runner.
When scheduled runs exist, an Overnight section names the runs since the last morning
brief (or the last 24 hours): done, waiting on you, failed, lost, breakers tripped, cost.
A Factory section follows it, product first: Loop changes merged in the last 7 days, reverts,
HOLDs, checks waiting for acceptance and correction classes seen twice with no check.
A workspace with neither gets the same snapshot as before, byte for byte.
"""

from __future__ import annotations

import argparse
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

from workspace_utils import (
    append_session_log,
    bullet,
    console_utf8,
    extract_line,
    keep_report,
    load_config,
    load_template,
    print_report,
    read_text,
    render_template as render,
    resolve_workspace,
)


STATE_FILES = [
    "main_plan.md",
    "MEMORY.md",
    "DOUBTS.md",
    "TASKS.yml",
    "GATES.yml",
    "CURRENT_STATE.md",
    "HANDOFF.md",
    "plan/PROD-GAP.md",
]
# Where a workspace keeps one record, these are lists inside `TASKS.yml`, not files.
IN_THE_RECORD = ("DOUBTS.md", "GATES.yml", "HANDOFF.md")


def find_active_task(tasks_text: str) -> str:
    for line in tasks_text.splitlines():
        lower = line.lower()
        if "status:" in lower and any(token in lower for token in ("in_progress", "active", "doing")):
            return line.strip()
        if lower.startswith("- id:") or lower.startswith("id:"):
            return line.strip()
    return "See `TASKS.yml`."


def find_human_blockers(workspace: Path, prod_gap_text: str) -> list[str]:
    """Blocking doubts, plus the gap report's own human-required section.

    This used to substring-match `- ` bullets for words like "sign" and "account",
    which on a real workspace surfaced the *resolution* text of an already-closed
    doubt and matched "sign" inside "design partner". Blocking doubts are now read
    from the parser, where they carry an id.
    """
    blockers: list[str] = []
    try:
        from doubts import blocking_doubts, selected_scope

        blockers.extend(
            f"`{d.id}` {d.question or d.title}"
            for d in blocking_doubts(workspace, scope=selected_scope(workspace))
        )
    except Exception as _degraded_exc:
        _degraded_note("status.find_human_blockers", _degraded_exc)
        pass

    in_section = False
    for line in prod_gap_text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            in_section = "human-required" in stripped.lower()
            continue
        if in_section and stripped.startswith("- "):
            blockers.append(stripped[2:])
    return blockers[:8]


def recommend_next_command(main_plan: str, current_state: str, gates: str, tasks: str) -> str:
    if "Status: **UNINITIALIZED**" in main_plan:
        return "/plan-loop"
    if "blocked" in gates.lower():
        if "status: blocked" in tasks.lower():
            return "/develop-product"
        return "/loop-engine"
    if "in_progress" in tasks.lower() or "active" in tasks.lower():
        return "/develop-product"
    if "G-RELEASE-01" in gates and "pass" not in gates.lower():
        return "/release-check"
    return "/loop-engine"


def _hierarchy(workspace: Path) -> dict:
    """Sub-product roll-up for the snapshot. Failure-safe - never blocks /status."""
    try:
        from scope_readiness import readiness

        return readiness(workspace)
    except Exception as _degraded_exc:
        _degraded_note("status._hierarchy", _degraded_exc)
        return {"lines": [], "blockers": []}


BRIEF_JOB = "morning-brief"
OVERNIGHT_ANCHOR = "## Human Blockers"


def _when(value: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _window(rows: list[dict], now: datetime) -> tuple[datetime, str, str]:
    """Since the start of the last morning brief that finished (and which run that was), or the last 24 hours.
    A brief that failed, stopped short or was parked told the person nothing, so it does not move the window."""
    briefs = [(_when(row.get("started_at")), str(row.get("run_id"))) for row in rows
              if row.get("job") == BRIEF_JOB and row.get("state") == "ended" and row.get("exit") == 0]
    briefs = [brief for brief in briefs if brief[0] is not None]
    if briefs:
        since, brief = max(briefs)
        return since, f"the last brief ({since:%Y-%m-%d %H:%MZ})", brief
    return now - timedelta(hours=24), "the last 24 hours", ""


def _since(row: dict, since: datetime, now: datetime) -> bool:
    """Ended at or after `since`, or, still open, started then: a run the last brief saw running is told again."""
    return (_when(row.get("ended_at")) or _when(row.get("started_at")) or now) >= since


def _brief_status(rows: list[dict]) -> str:
    """The STATUS.md the newest finished brief wrote, kept in its run folder (its worktree is not where a person
    looks), or ''."""
    briefs = sorted((row for row in rows if row.get("job") == BRIEF_JOB and row.get("state") == "ended"
                     and row.get("exit") == 0 and row.get("report")),
                    key=lambda row: str(row.get("started_at") or ""), reverse=True)
    for row in briefs:
        kept = Path(str(row["report"])).with_name("STATUS.md")
        if kept.is_file():
            return str(kept)
    return ""


def _refused_ids(rows: list[dict], limit: int = 8) -> str:
    names = [f"`{row.get('run_id')}`: {row.get('reason') or 'refused'}" for row in rows[:limit]]
    more = f" and {len(rows) - limit} more" if len(rows) > limit else ""
    return f" ({', '.join(names)}{more})" if names else ""


def _ids(rows: list[dict], limit: int = 8) -> str:
    names = [f"`{row.get('run_id')}`" for row in rows[:limit]]
    more = f" and {len(rows) - limit} more" if len(rows) > limit else ""
    return f" ({', '.join(names)}{more})" if names else ""


def _waiting(home: Path, recent: list[dict]) -> list[str]:
    """Parked actions still proposed and doubts the runs opened. An action approved or closed since is gone."""
    from pending_writes import list_actions, run_ids as parked_by

    records = {record["id"]: record for record in list_actions(home)}
    run_ids = {str(row.get("run_id")) for row in recent}
    lines: list[str] = []
    for row in recent:
        for item in row.get("parked") or []:
            record = records.get(item.get("id"))
            if item.get("kind") == "action" and record is not None:
                continue
            lines.append(str(item.get("line") or item.get("id")))
    for record in sorted(records.values(), key=lambda r: str(r.get("created_at", ""))):
        if record.get("status") == "proposed" and parked_by(record) & run_ids:
            lines.append(f"action {record['id']} {record.get('action')} {record.get('subject')}: "
                         f"`loop pending approve {record['id']}`")
    return lines


def _tripped(home: Path) -> list[str]:
    import schedules

    try:
        jobs = [job for job in schedules.load(home).get("jobs") or [] if isinstance(job, dict)]
    except (OSError, ValueError):
        jobs = [{"id": path.parent.name} for path in sorted((home / schedules.RUNS).glob("*/state.json"))]
    return [str(job.get("id")) for job in jobs if schedules.breaker_state(home, job).get("tripped")]


def overnight_lines(workspace: Path, now: datetime | None = None) -> list[str]:
    """The Overnight section, or [] when the workspace never had a scheduled run. Inside a run's worktree it
    reads the main workspace, so the morning brief sees last night's runs."""
    import scheduled_run

    home = scheduled_run.home_workspace(workspace)
    now = now or datetime.now(timezone.utc)
    current = os.environ.get("LOOP_RUN_ID", "")
    rows = [row for row in scheduled_run.runs_summary(home, now=now)
            if not row.get("dry_run") and row.get("run_id") != current]
    if not rows:
        return []
    since, label, brief = _window(rows, now)
    recent = [row for row in rows if row.get("run_id") != brief and _since(row, since, now)]
    ended = [row for row in recent if row.get("state") == "ended"]
    done = [row for row in ended if row.get("exit") == 0]
    parked = [row for row in ended if row.get("exit") == 2 and row.get("parked")]
    failed = [row for row in ended if row not in done and row not in parked]
    lost = [row for row in recent if row.get("state") == "lost"]
    running = [row for row in recent if row.get("state") == "running"]
    refused = [row for row in recent if row.get("state") == "refused"]
    brief_status = _brief_status(rows)
    waiting = _waiting(home, recent)
    tripped = _tripped(home)
    cost = sum(float(row.get("usd") or 0) for row in ended if isinstance(row.get("usd"), (int, float)))
    return [
        "## Overnight", "",
        f"Scheduled runs since {label}: {len(recent)}.", "",
        f"- Done: {len(done)}{_ids(done)}",
        f"- Waiting on you: {len(waiting)}{_ids(parked)}",
        *(f"  - {line}" for line in waiting),
        f"- Failed: {len(failed)}{_ids(failed)}",
        f"- Lost (started, never reported): {len(lost)}{_ids(lost)}",
        f"- Refused: {len(refused)}{_refused_ids(refused)}",
        *([f"- Still running: {len(running)}{_ids(running)}"] if running else []),
        f"- Breaker tripped: {', '.join(tripped) if tripped else 'none'}",
        f"- Cost: {cost:.2f} USD",
        *([f"- The last brief's STATUS.md: {brief_status}"] if brief_status else []),
    ]


def queue_lines(workspace: Path, now: datetime | None = None) -> list[str]:
    """The Queue section (`loop queue` in short), or [] when nothing is open and no customer bug waits."""
    import intake

    return intake.brief_lines(workspace, now=now)


def factory_lines(workspace: Path, now: datetime | None = None) -> list[str]:
    """The Factory section (`loop factory` in short), or [] when there is nothing to show."""
    import factory

    return factory.brief_lines(workspace, now=now)


def _section(name: str, make, workspace: Path) -> list[str]:
    try:
        return make(workspace)
    except Exception as _degraded_exc:  # noqa: BLE001 - the rest of the snapshot still renders
        _degraded_note(f"status.{name}", _degraded_exc)
        return []


def _with_overnight(text: str, workspace: Path) -> str:
    """The Overnight, Queue and Factory sections, before Human Blockers; each left out when empty."""
    blocks = [lines for lines in (_section("overnight", overnight_lines, workspace),
                                  _section("queue", queue_lines, workspace),
                                  _section("factory", factory_lines, workspace)) if lines]
    if not blocks:
        return text
    block = "".join("\n".join(lines) + "\n\n" for lines in blocks)
    index = text.find(OVERNIGHT_ANCHOR)
    return text[:index] + block + text[index:] if index >= 0 else text.rstrip("\n") + "\n\n" + block


def summarize(workspace: Path) -> str:
    config = load_config()
    current_name = config.get("current")
    workspace_entry = config.get("workspaces", {}).get(current_name or "", {})
    registered_path = workspace_entry.get("path", str(workspace))

    from memory_paths import main_plan_file

    main_plan = read_text(main_plan_file(workspace))
    current_state = read_text(workspace / "CURRENT_STATE.md")
    tasks = read_text(workspace / "TASKS.yml")
    gates = read_text(workspace / "GATES.yml")
    handoff = read_text(workspace / "HANDOFF.md")
    prod_gap = read_text(workspace / "plan" / "PROD-GAP.md")
    from loop_write import in_record

    one_record = in_record(workspace / "TASKS.yml")
    sources = [item for item in STATE_FILES if not (one_record and item in IN_THE_RECORD)]

    product_name = extract_line(main_plan, "- **Name", "Uninitialized")
    phase = extract_line(current_state, "**Phase", "Unknown")
    active_gate = extract_line(current_state, "**Active gate", "Unknown")
    active_task = find_active_task(tasks)
    if one_record:
        # One record keeps no state page: the task in hand says its phase and its gate.
        from task_context import standing

        now = standing(workspace)
        active_task = now.get("task") or active_task
        phase = now.get("phase") or "Unknown" if phase == "Unknown" else phase
        active_gate = now.get("gate") or "Unknown" if active_gate == "Unknown" else active_gate
    if one_record:
        # The rule below looks for status words in text. In a record that text also holds the lines written on
        # tasks, finished ones included, and every decision line says `| active |`: give it the statuses alone.
        import loop_write

        tasks_said = "\n".join(f"status: {block.status}" for block in loop_write.live(workspace / "TASKS.yml") if block.id)
        gates_said = "\n".join(f"{block.id}: status: {block.status}" for block in loop_write.read(workspace / "GATES.yml") if block.id)
        next_command = recommend_next_command(main_plan, current_state, gates_said, tasks_said)
    else:
        next_command = recommend_next_command(main_plan, current_state, gates, tasks)
    human_blockers = find_human_blockers(workspace, prod_gap)

    # One parser, whole file. The old regex ran over a 3,000-char excerpt and
    # matched any bullet containing "open" - it reported 3 for a file with 13.
    try:
        from doubts import counts as doubt_counts, selected_scope

        open_doubt_count = doubt_counts(workspace, scope=selected_scope(workspace))["open"]
    except Exception:
        open_doubt_count = 0

    hierarchy = _hierarchy(workspace)
    human_blockers.extend(hierarchy["blockers"])

    template = load_template("status.template.md")
    return _with_overnight(render(
        template,
        {
            "UPDATED_DATE": date.today().isoformat(),
            "WORKSPACE_PATH": str(workspace),
            "REGISTERED_NAME": current_name or "embedded/current",
            "REGISTERED_PATH": registered_path,
            "PRODUCT_NAME": product_name,
            "PHASE": phase,
            "ACTIVE_GATE": active_gate,
            "ACTIVE_TASK": active_task,
            "NEXT_COMMAND": next_command,
            "OPEN_DOUBTS_COUNT": str(open_doubt_count),
            "HIERARCHY": "\n".join(hierarchy["lines"]) or "- Standalone product (no linked sub-products).",
            "HUMAN_BLOCKERS": bullet(human_blockers),
            "HANDOFF_EXCERPT": handoff or ("_No progress recorded yet._" if one_record else "_No HANDOFF.md yet._"),
            "SOURCE_FILES": bullet([f"`{item}`" for item in sources]),
        },
    ), workspace)


def main() -> int:
    console_utf8()
    parser = argparse.ArgumentParser(description="Print the status snapshot of a product workspace.")
    parser.add_argument("--workspace", default=None, help="Product workspace path.")
    parser.add_argument("--output", default=None, help="Also write the whole report to this file.")
    args = parser.parse_args()

    workspace = resolve_workspace(args.workspace)
    snapshot = summarize(workspace)
    output = keep_report(workspace, "STATUS.md", snapshot, args.output, run_copy=True)
    append_session_log(workspace, "Status snapshot", ["Updated `STATUS.md`."])
    print_report(output, snapshot, "Product Snapshot", "Overnight", "Queue", "Factory", "Human Blockers", "Next Command")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
