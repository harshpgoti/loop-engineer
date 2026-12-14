#!/usr/bin/env python3
"""The schedule spec: which jobs `loop run` may start unattended, when, and on what leash.

`plan/SCHEDULES.json` is committed and approved by a person, so a CI host can read it and a
change to a schedule shows up in a diff. It is JSON because the stdlib has no YAML parser.
Run state (locks, reports, the breaker, the kill switch) stays in `.loop/`, which is local.

Validation fails closed: an unknown key at any level, a finish condition that is only a
duration, a delivery or stop_at that would need a person, or two enabled jobs in one
5-minute slot make `loop schedule check` exit 2 and `loop run` refuse.

`loop schedule render` PRINTS the host setup and installs nothing: turning on background
execution is a person's call, made by installing what was printed or merging the PR that
adds it. Keys a job does not set come from `defaults`, then from BUILTIN, whose delivery is
`none` so a push is always an opt-in written in the spec.

`allow` (in `defaults` and per job) lists Claude permission rules handed to a headless claude
as `--allowedTools`, such as `Bash(git status:*)`; a job's list adds to the defaults' list. A
rule that is a bare `Bash` or `PowerShell`, `Bash(*)`, `Bash(:*)`, or that could match a
command the runner's DENY families hold back fails the check. A job may also set
`branch_from` (the ref its run branch is cut from; default HEAD) and `pr_base` (the draft
PR's base; default origin's default branch); both must be git ref names.

A job may set `factory: true` when it is the factory's own upkeep (checks, evals, sweeps)
rather than product work. Anti-goal 7 keeps those to at most 20% of the scheduled minutes:
`loop schedule check` warns, without failing, when the enabled factory jobs' minutes a
week (fires a week times budget minutes) pass 20% of all enabled jobs' minutes a week. It
also notes each enabled github-actions job: the factory HOLD covers runs on this machine,
and a github-actions run keeps its evidence in its artifact (delivery checks still refuse).

The template's `until-target` job is meant for one-shot use: `loop run until-target --once`.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shlex
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape as _xml

ROOT = Path(__file__).resolve().parents[1]
SPEC = "plan/SCHEDULES.json"
TEMPLATE = ROOT / "templates" / "SCHEDULES.example.json"
KILL_SWITCH = ".loop/AUTOMATION_OFF"
RUNS = ".loop/runs"

TOP_KEYS = ("version", "defaults", "jobs")
DEFAULT_KEYS = ("timezone", "tool", "budget", "delivery", "notify", "breaker", "allow")
JOB_REQUIRED = ("id", "enabled", "request", "recipe", "schedule", "host", "done_when", "stop_at")
JOB_KEYS = JOB_REQUIRED + DEFAULT_KEYS + ("inputs", "branch_from", "pr_base", "factory", "intake", "kinds")
DEFAULTS_ONLY = ("parallel",)  # workspace-wide settings: never merged into a job
PARALLEL = (1, 3)  # FD4: runs of this workspace at once, 1 by default; 1 while any recipe is on HOLD
# A queue job reads .loop/queue.jsonl on the machine that runs it; these hosts start from a fresh checkout.
AWAY_HOSTS = ("github-actions", "claude-cloud")
BUDGET_RANGES = {"minutes": (1, 720), "sessions": (1, 20), "usd": (0, 100)}
BREAKER_KEYS = ("max_failed_in_a_row",)
NESTED = ("budget", "breaker")
BUILTIN = {"timezone": "UTC", "tool": "claude", "budget": {"minutes": 60, "sessions": 4, "usd": 5},
           "delivery": "none", "notify": "none", "breaker": {"max_failed_in_a_row": 3}, "inputs": {}, "allow": []}
# Not a git ref name: a leading - . or /, a trailing / or ., .., //, @{, a component starting with . or
# ending in .lock, or a space, control character or one of ~^:?*[\
BAD_REF = re.compile(r"^[-./]|[/.]$|\.\.|//|@\{|/\.|\.lock(/|$)|[\x00-\x20\x7f~^:?*\[\\]")
KEYS_HELP = ("Keys: defaults and each job may set timezone, tool, budget {minutes, sessions, usd}, delivery "
             "(none|branch|draft-pr), notify, breaker {max_failed_in_a_row} and allow (Claude permission rules "
             "passed as --allowedTools, e.g. \"Bash(git status:*)\"; a job's list adds to the defaults'; never a "
             "bare Bash or PowerShell, nor a rule that could match a DENY family). A job also sets id, enabled, "
             "request, recipe, schedule, host, done_when, stop_at and inputs, and may set branch_from (the ref "
             "its run branch is cut from, default HEAD), pr_base (the draft PR's base, default origin's "
             "default branch) and factory (true for the factory's own upkeep - checks, evals, sweeps - which "
             "`loop schedule check` warns about past 20% of the enabled jobs' minutes a week). A job may set intake "
             "(\"queue\": each run takes the next agent-lane item from `loop queue`, and ends STOP: nothing queued "
             "when there is none; \"queue-first\": it takes one when one is queued, else runs its request as "
             "written) and kinds (the item kinds it takes; default by recipe). defaults may set parallel (1-3, "
             "default 1): how many of this workspace's runs go at once, 1 while any recipe is on HOLD; `loop "
             "schedule check` warns when the enabled jobs on this machine's hosts overlap past it.")

HOSTS = ("github-actions", "cron", "systemd", "launchd", "windows", "claude-loop", "claude-cloud", "codex")
TOOLS = ("claude", "codex", "cursor")
DELIVERIES = ("none", "branch", "draft-pr")
JOB_ID = re.compile(r"^[a-z][a-z0-9-]{1,39}$")
RESERVED_IDS = ("stop", "status", "list")
DURATION_ONLY = re.compile(
    r"^\s*(after|for|in|at most|up to)?\s*\d+(\.\d+)?\s*"
    r"(s|sec|secs|seconds?|m|min|mins|minutes?|h|hr|hrs|hours?|d|days?)\s*\.?\s*$", re.I)
TOOL_SECRET = {"claude": "ANTHROPIC_API_KEY", "codex": "OPENAI_API_KEY", "cursor": "CURSOR_API_KEY"}

MONTHS = {name: i for i, name in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), start=1)}
WEEKDAYS = {name: i for i, name in enumerate(("sun", "mon", "tue", "wed", "thu", "fri", "sat"))}
DAY_NAMES = ("Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat")
PS_DAYS = ("Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday")
FIELDS = (("minute", 0, 59, {}), ("hour", 0, 23, {}), ("day of month", 1, 31, {}),
          ("month", 1, 12, MONTHS), ("day of week", 0, 7, WEEKDAYS))
NEVER_DAYS = 366 * 8 + 2  # a Feb 29 schedule fires within 8 years, even across 2100
FACTORY_SHARE = (1, 5)  # anti-goal 7: factory jobs get at most a fifth of the enabled jobs' minutes a week
YEAR_WEEKS = 52  # fires a week are counted over 52 weeks, so a monthly job counts at its true rate
WINDOWS_MAX_TRIGGERS = 48
LAUNCHD_MAX_ENTRIES = 500


class ScheduleError(ValueError):
    """A spec that cannot be read, a cron that cannot be parsed, or a render that would lie."""


# ---------------------------------------------------------------------------- cron


@dataclass(frozen=True)
class Cron:
    minutes: tuple[int, ...]
    hours: tuple[int, ...]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    day_star: bool
    weekday_star: bool


def _value(token: str, name: str, lo: int, hi: int, names: dict[str, int]) -> int:
    if token in names:
        return names[token]
    if not token.isdigit():
        raise ScheduleError(f"{name} value '{token}' is not a number{' or name' if names else ''}")
    number = int(token)
    if not lo <= number <= hi:
        raise ScheduleError(f"{name} value {number} is outside {lo}-{hi}")
    return number


def _part(part: str, name: str, lo: int, hi: int, names: dict[str, int]) -> set[int]:
    match = re.fullmatch(r"(\*|[0-9a-z]+(?:-[0-9a-z]+)?)(?:/([0-9]+))?", part)
    if not match:
        raise ScheduleError(f"{name} '{part}' is not a number, range, list or step")
    span, step = match.group(1), match.group(2)
    if span == "*":
        first, last = lo, hi
    elif "-" in span:
        first, last = (_value(token, name, lo, hi, names) for token in span.split("-"))
    else:
        if step is not None:
            raise ScheduleError(f"{name} '{part}': a step needs a range or *")
        first = last = _value(span, name, lo, hi, names)
    if first > last:
        hint = " (Sunday is 0 or 7: write mon-sat,sun or 1-7)" if names is WEEKDAYS else ""
        raise ScheduleError(f"{name} range '{span}' runs backwards{hint}")
    if step is not None and int(step) < 1:
        raise ScheduleError(f"{name} step in '{part}' must be at least 1")
    return set(range(first, last + 1, int(step or 1)))


def _field(text: str, name: str, lo: int, hi: int, names: dict[str, int]) -> set[int]:
    values: set[int] = set()
    for part in text.lower().split(","):
        values |= _part(part, name, lo, hi, names)
    return values


def parse_cron(expr: object) -> Cron:
    """Five fields: numbers, `*`, ranges, lists, steps; month and weekday names optional."""
    if not isinstance(expr, str):
        raise ScheduleError("schedule must be a string")
    fields = expr.split()
    if len(fields) != 5:
        raise ScheduleError(f"'{expr}' has {len(fields)} fields, a cron needs 5 "
                            "(minute hour day-of-month month day-of-week)")
    minutes, hours, days, months, weekdays = (
        _field(text, *spec) for text, spec in zip(fields, FIELDS))
    # Vixie cron: a day field that starts with '*' defers to the other; two restricted day
    # fields fire when either matches.
    return Cron(tuple(sorted(minutes)), tuple(sorted(hours)), frozenset(days), frozenset(months),
                frozenset(d % 7 for d in weekdays), fields[2].startswith("*"), fields[4].startswith("*"))


def _day_matches(rule: Cron, day: date) -> bool:
    if day.month not in rule.months:
        return False
    in_month = day.day in rule.days
    in_week = day.isoweekday() % 7 in rule.weekdays
    if rule.day_star or rule.weekday_star:
        return in_month and in_week
    return in_month or in_week


def zone(name: object):
    """`UTC` needs no tz database; any other name must load through zoneinfo."""
    if name == "UTC":
        return timezone.utc
    if not isinstance(name, str) or not name:
        raise ScheduleError("timezone must be a zone name such as UTC or Europe/Berlin")
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(name)
    except (ValueError, KeyError, OSError, ImportError) as exc:
        raise ScheduleError(f"timezone '{name}' does not load through zoneinfo ({type(exc).__name__})") from exc


def _utc(moment: datetime) -> datetime:
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment.astimezone(timezone.utc)


def _fires(rule: Cron, tz, after: datetime, days: int):
    """Fire times after `after`, ascending, in UTC; the cron is read in `tz`."""
    day = after.astimezone(tz).date()
    for _ in range(days):
        if _day_matches(rule, day):
            for hour in rule.hours:
                for minute in rule.minutes:
                    moment = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz).astimezone(timezone.utc)
                    if moment > after:
                        yield moment
        day += timedelta(days=1)


def next_fire(job: dict, after: datetime) -> datetime:
    """The first fire time strictly after `after`, in UTC. A naive `after` is read as UTC."""
    rule = parse_cron(job.get("schedule"))
    for moment in _fires(rule, zone(job.get("timezone", "UTC")), _utc(after), NEVER_DAYS):
        return moment
    raise ScheduleError(f"schedule '{job.get('schedule')}' never fires")


def slot_of(moment: datetime) -> str:
    """The run slot key: the UTC time floored to 5 minutes, so one slot runs once anywhere."""
    moment = _utc(moment)
    return f"{moment:%Y%m%dT%H}{moment.minute // 5 * 5:02d}Z"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------------- the spec


def spec_path(workspace: Path | str) -> Path:
    return Path(workspace) / SPEC


def read_spec(workspace: Path | str) -> dict:
    """The spec as written. Raises ScheduleError when it is missing or not a JSON object."""
    path = spec_path(workspace)
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ScheduleError(f"{SPEC} not found: `loop schedule init` writes one with every job off") from exc
    except (OSError, ValueError) as exc:
        raise ScheduleError(f"{SPEC} is not readable JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ScheduleError(f"{SPEC} must hold a JSON object")
    return data


def merge_job(defaults: object, job: dict) -> dict:
    """BUILTIN, then the spec's defaults, then the job; budget and breaker merge per key."""
    merged = copy.deepcopy(BUILTIN)
    layers = ({k: v for k, v in defaults.items() if k in DEFAULT_KEYS} if isinstance(defaults, dict) else {}, job)
    for layer in layers:
        for key, value in layer.items():
            if key in NESTED and isinstance(merged.get(key), dict) and isinstance(value, dict):
                merged[key] = {**merged[key], **copy.deepcopy(value)}
            elif key == "allow" and isinstance(merged.get(key), list) and isinstance(value, list):
                merged[key] = merged[key] + [rule for rule in value if rule not in merged[key]]
            else:
                merged[key] = copy.deepcopy(value)
    return merged


def expand(spec: dict) -> dict:
    """The spec with defaults merged into each job; anything malformed is left for check()."""
    out = dict(spec)
    jobs = spec.get("jobs")
    if isinstance(jobs, list):
        out["jobs"] = [merge_job(spec.get("defaults"), job) if isinstance(job, dict) else job for job in jobs]
    return out


def load(workspace: Path | str) -> dict:
    """plan/SCHEDULES.json with defaults merged into each job. Raises ScheduleError if unreadable."""
    return expand(read_spec(workspace))


def find_job(spec: dict, job_id: str) -> dict | None:
    for job in spec.get("jobs") or []:
        if isinstance(job, dict) and job.get("id") == job_id:
            return merge_job(spec.get("defaults"), job)
    return None


def _chains() -> dict:
    sys.path.insert(0, str(ROOT / "scripts"))
    import chain_router

    return chain_router.load(ROOT)


# ---------------------------------------------------------------------------- check


def _unknown(data: dict, allowed: tuple[str, ...], where: str) -> list[str]:
    return [f"{where}: unknown key '{key}' (allowed: {', '.join(allowed)})" for key in data if key not in allowed]


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _check_budget(budget: object, where: str) -> list[str]:
    if not isinstance(budget, dict):
        return [f"{where}: budget must be an object with {', '.join(BUDGET_RANGES)}"]
    problems = _unknown(budget, tuple(BUDGET_RANGES), f"{where} budget")
    for key, (lo, hi) in BUDGET_RANGES.items():
        value = budget.get(key)
        number_ok = _is_int(value) or (key == "usd" and isinstance(value, float))
        if not number_ok or not lo <= value <= hi:
            problems.append(f"{where}: budget {key} must be a number from {lo} to {hi} (got {value!r})")
    return problems


def _check_breaker(breaker: object, where: str) -> list[str]:
    if not isinstance(breaker, dict):
        return [f"{where}: breaker must be an object with max_failed_in_a_row"]
    problems = _unknown(breaker, BREAKER_KEYS, f"{where} breaker")
    value = breaker.get("max_failed_in_a_row")
    if not _is_int(value) or value < 1:
        problems.append(f"{where}: breaker max_failed_in_a_row must be a whole number of at least 1 (got {value!r})")
    return problems


def _check_settings(settings: dict, where: str) -> list[str]:
    """The keys a job can inherit from defaults; checked wherever they are written."""
    problems: list[str] = []
    if "timezone" in settings:
        try:
            zone(settings["timezone"])
        except ScheduleError as exc:
            problems.append(f"{where}: {exc}")
    if "tool" in settings and settings["tool"] not in TOOLS:
        problems.append(f"{where}: tool {settings['tool']!r} is not one of {', '.join(TOOLS)}")
    if "delivery" in settings:
        problems += _check_delivery(settings["delivery"], where)
    if "notify" in settings and settings["notify"] != "none":
        problems.append(f"{where}: notify must be none - a scheduled run sends no messages to people yet")
    if "budget" in settings:
        problems += _check_budget(settings["budget"], where)
    if "breaker" in settings:
        problems += _check_breaker(settings["breaker"], where)
    if "allow" in settings:
        problems += _check_allow(settings["allow"], where)
    return problems


def _check_allow(rules: object, where: str) -> list[str]:
    """The rules a headless claude gets as --allowedTools; the runner's DENY list is the one source."""
    if not isinstance(rules, list):
        return [f'{where}: allow must be a list of Claude permission rules such as "Bash(git status:*)"']
    import scheduled_run

    return [f"{where}: allow {rule!r} is refused: {why}" for rule in rules
            if (why := scheduled_run.allow_rule_problem(rule))]


def ref_name_ok(value: object) -> bool:
    """A name git accepts as a ref (HEAD, main, origin/main); never a revision expression or an option."""
    return isinstance(value, str) and value not in ("", "@") and len(value) <= 200 and not BAD_REF.search(value)


def _check_delivery(delivery: object, where: str) -> list[str]:
    if delivery in DELIVERIES:
        return []
    if delivery == "merge":
        return [f"{where}: delivery merge is never allowed - a person merges; use draft-pr and review it"]
    return [f"{where}: delivery {delivery!r} is not one of {', '.join(DELIVERIES)}"]


def _check_text(job: dict, key: str, where: str) -> list[str]:
    value = job.get(key)
    if not isinstance(value, str) or not value.strip():
        return [f"{where}: {key} must be a non-empty sentence"]
    if key == "done_when" and DURATION_ONLY.match(value):
        return [f"{where}: done_when is only a duration; a duration is not a finish condition - "
                "name the state that ends the run (the budget already caps time)"]
    return []


def _check_schedule(job: dict, where: str, now: datetime) -> list[str]:
    try:
        parse_cron(job.get("schedule"))
    except ScheduleError as exc:
        return [f"{where}: schedule is not a valid 5-field cron: {exc}"]
    try:
        zone(job.get("timezone", "UTC"))
    except ScheduleError:
        return []  # the timezone rule reports it
    try:
        next_fire(job, now)
    except ScheduleError as exc:
        return [f"{where}: {exc}"]
    return []


def _recipe(chains: dict, intent: object) -> dict | None:
    return next((r for r in chains.get("recipes", []) if r.get("intent") == intent), None)


def _needs_person(chains: dict, entry: dict) -> str:
    """Why a stage can never be an unattended run's last stage, or '' when it can be."""
    library = chains.get("stages", {}).get(entry.get("stage"), {})
    primary = entry.get("primary", library.get("primary", []))
    if library.get("exit") == "deployed" or "deploy" in primary:
        return "it deploys, and a scheduled run never deploys"
    if library.get("exit") == "schedule-ready":
        return "it sets up a schedule, and only a person turns a job on (the unattended router skips it)"
    if entry.get("approval", library.get("approval", False)) is True:
        return "it always asks a person's approval"
    return ""


def _check_recipe(job: dict, chains: dict, where: str) -> list[str]:
    if not isinstance(job.get("recipe"), str):
        return [f"{where}: recipe must be a recipe name (got {job.get('recipe')!r})"]
    if not isinstance(job.get("stop_at"), str):
        return [f"{where}: stop_at must be a stage name (got {job.get('stop_at')!r})"]
    recipe = _recipe(chains, job.get("recipe"))
    if recipe is None:
        known = ", ".join(r.get("intent", "?") for r in chains.get("recipes", []))
        return [f"{where}: recipe {job.get('recipe')!r} is not a recipe in manifests/chains.json ({known})"]
    entries = {entry.get("stage"): entry for entry in recipe.get("stages", [])}
    stop_at = job.get("stop_at")
    if stop_at not in entries:
        return [f"{where}: stop_at {stop_at!r} is not a stage of recipe {job['recipe']} "
                f"({', '.join(map(str, entries))})"]
    why = _needs_person(chains, entries[stop_at])
    return [f"{where}: stop_at {stop_at} is not allowed: {why}"] if why else []


def _check_inputs(inputs: object, where: str) -> list[str]:
    if not isinstance(inputs, dict):
        return [f"{where}: inputs must be an object"]
    problems = []
    for key, value in inputs.items():
        listed = isinstance(value, list) and all(isinstance(item, str) for item in value)
        if not (isinstance(value, (str, bool)) or _is_int(value) or listed):
            problems.append(f"{where}: inputs {key} must be a string, whole number, true/false or a list of strings")
    return problems


def _check_job(job: dict, index: int, chains: dict, seen: set[str], now: datetime) -> list[str]:
    job_id = job.get("id")
    where = f"job {job_id}" if isinstance(job_id, str) and job_id else f"job #{index + 1}"
    problems = _unknown(job, JOB_KEYS, where)
    problems += [f"{where}: {key} is required" for key in JOB_REQUIRED if key not in job]
    if not isinstance(job_id, str) or not JOB_ID.match(job_id):
        problems.append(f"{where}: id must match {JOB_ID.pattern} (got {job_id!r})")
    elif job_id in RESERVED_IDS:
        problems.append(f"{where}: id {job_id} is reserved ({', '.join(RESERVED_IDS)})")
    elif job_id in seen:
        problems.append(f"{where}: id {job_id} is used by two jobs")
    seen.add(job_id if isinstance(job_id, str) else "")
    problems += [f"{where}: {key} must be true or false" for key in ("enabled", "factory")
                 if key in job and not isinstance(job[key], bool)]
    problems += _check_text(job, "request", where) + _check_text(job, "done_when", where)
    if "host" in job and job["host"] not in HOSTS:
        problems.append(f"{where}: host {job['host']!r} is not one of {', '.join(HOSTS)}")
    if "schedule" in job:
        problems += _check_schedule(job, where, now)
    if "recipe" in job:
        problems += _check_recipe(job, chains, where)
    problems += [f"{where}: {key} {job[key]!r} is not a git ref name" for key in ("branch_from", "pr_base")
                 if key in job and not ref_name_ok(job[key])]
    problems += _check_explore(job, where)
    return problems + _check_settings(job, where) + _check_inputs(job.get("inputs", {}), where) + _check_intake(job, where)


def _check_parallel(defaults: dict) -> list[str]:
    if "parallel" not in defaults:
        return []
    value, (lo, hi) = defaults["parallel"], PARALLEL
    if _is_int(value) and lo <= value <= hi:
        return []
    return [f"defaults: parallel must be a whole number from {lo} to {hi} (got {value!r}): how many of this "
            "workspace's runs go at once"]


def _check_intake(job: dict, where: str) -> list[str]:
    """`"intake": "queue"`: the run claims the next agent-lane item of its kinds (scripts/intake.py), and ends
    STOP: nothing queued when there is none. `"queue-first"`: it claims one when one is queued, else runs its
    request as written."""
    import intake

    if "intake" not in job:
        return [f'{where}: kinds needs "intake": "queue" or "queue-first"'] if "kinds" in job else []
    if job["intake"] not in intake.INTAKES:
        return [f'{where}: intake must be "queue" or "queue-first" (got {job["intake"]!r})']

    problems = []
    kinds = job.get("kinds")
    if "kinds" in job and (not isinstance(kinds, list) or not kinds or not all(isinstance(k, str) for k in kinds)):
        problems.append(f"{where}: kinds must be a non-empty list of {', '.join(intake.AGENT_KINDS)}")
    elif "kinds" in job and any(kind not in intake.AGENT_KINDS for kind in kinds):
        bad = ", ".join(sorted({kind for kind in kinds if kind not in intake.AGENT_KINDS}))
        problems.append(f"{where}: kinds {bad} are not agent-lane kinds ({', '.join(intake.AGENT_KINDS)}): a "
                        "scheduled run never takes a feature or experience item")
    elif not intake.job_kinds(job):
        problems.append(f"{where}: recipe {job.get('recipe')!r} has no default kinds for the queue: set kinds "
                        f"({', '.join(intake.AGENT_KINDS)})")
    if job.get("delivery", "none") == "none":
        problems.append(f"{where}: intake takes an item to deliver it, so delivery must be branch or draft-pr")
    if job.get("host") in AWAY_HOSTS:
        problems.append(f"{where}: intake reads .loop/queue.jsonl on this machine, and a {job['host']} run starts "
                        "from a fresh checkout with an empty queue: use a host on this machine (cron, systemd, "
                        "launchd, windows, claude-loop)")
    return problems


def _check_explore(job: dict, where: str) -> list[str]:
    """A job that runs `loop explore` explores the URL a person put in its inputs.url, never one a run finds in an
    issue or a page: enabled with none fails, and a URL that `loop explore` would refuse fails at once. It runs on
    this machine, where explore.command is read and its repros, issue drafts and queued bugs stay."""
    import explore

    if not explore.job_runs_explore(job):
        return []
    problems = []
    if job.get("host") in AWAY_HOSTS:
        problems.append(f"{where}: runs loop explore, which reads explore.command from .loop/dev_config.json and "
                        "leaves its repros, issue drafts and queued bugs in .loop/, and a "
                        f"{job['host']} run starts from a fresh checkout that is thrown away: use a host on this "
                        "machine (cron, systemd, launchd, windows, claude-loop)")
    inputs = job.get("inputs") if isinstance(job.get("inputs"), dict) else {}
    url = inputs.get("url", "")
    if isinstance(url, str) and not url.strip():
        if job.get("enabled") is True:
            problems.append(f"{where}: runs loop explore with an empty inputs.url: name the app's http or https URL "
                            "(a person names it; a run never takes it from an issue or a page)")
        return problems
    problem = explore.url_problem(url)
    if problem:
        problems.append(f"{where}: inputs.url {(explore.shown(url) if isinstance(url, str) else url)!r} {problem}")
    return problems


def _plain_weekly(job: dict) -> bool:
    """A UTC schedule with no day-of-month or month limit: its fires repeat every 7 days exactly."""
    rule, tz = parse_cron(job.get("schedule")), zone(job.get("timezone", "UTC"))
    return tz is timezone.utc and rule.days == frozenset(range(1, 32)) and rule.months == frozenset(range(1, 13))


def _fire_slots(job: dict, start: datetime, span: int) -> set[datetime]:
    """The job's actual fire moments in UTC, floored to their 5-minute slot, over `span` days from `start`."""
    rule, tz = parse_cron(job.get("schedule")), zone(job.get("timezone", "UTC"))
    end = start + timedelta(days=span)
    slots = set()
    for moment in _fires(rule, tz, start - timedelta(minutes=1), span + 2):
        if moment >= end:
            break
        slots.add(moment.replace(minute=moment.minute // 5 * 5, second=0, microsecond=0))
    return slots


def _stagger(jobs: list[dict], now: datetime) -> list[str]:
    """Two enabled jobs that really fire in the same 5-minute slot: compared moment by moment over a common
    window (7 days when both are plain weekly UTC schedules, else a year, which covers daylight saving and
    dates), so a monthly job and a weekly one collide only on the dates they share."""
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    enabled = []
    for job in jobs:
        if job.get("enabled") is not True:
            continue
        try:
            enabled.append((job.get("id"), job, _plain_weekly(job)))
        except (ScheduleError, TypeError):
            continue  # an unreadable schedule or timezone is reported by its own rule
    cache: dict[tuple[int, int], set[datetime]] = {}

    def slots(index: int, span: int) -> set[datetime]:
        if (index, span) not in cache:
            try:
                cache[(index, span)] = _fire_slots(enabled[index][1], start, span)
            except (ScheduleError, TypeError):
                cache[(index, span)] = set()
        return cache[(index, span)]

    problems = []
    for i, (first, _, first_weekly) in enumerate(enabled):
        for j in range(i + 1, len(enabled)):
            second, _, second_weekly = enabled[j]
            span = 7 if first_weekly and second_weekly else 371
            shared = slots(i, span) & slots(j, span)
            if shared:
                moment = min(shared)
                problems.append(f"jobs {first} and {second} both fire in the 5-minute slot "
                                f"{('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')[moment.weekday()]} "
                                f"{moment:%H:%M} UTC (first on {moment:%Y-%m-%d}): stagger them by at least 5 minutes")
    return problems


def check(spec: object, chains_data: dict | None = None, *, now: datetime | None = None) -> list[str]:
    """Every problem in the spec; [] means `loop run` may use it. Takes the raw or loaded spec."""
    if not isinstance(spec, dict):
        return ["the spec must be a JSON object"]
    chains = chains_data if chains_data is not None else _chains()
    now = _utc(now or _now())
    problems = _unknown(spec, TOP_KEYS, "spec")
    version = spec.get("version")
    if not _is_int(version) or version != 1:
        problems.append(f"spec: version must be 1 (got {version!r})")
    defaults = spec.get("defaults", {})
    if isinstance(defaults, dict):
        problems += (_unknown(defaults, DEFAULT_KEYS + DEFAULTS_ONLY, "defaults") + _check_settings(defaults, "defaults")
                     + _check_parallel(defaults))
    else:
        problems.append("spec: defaults must be an object")
    jobs = spec.get("jobs", [])
    if not isinstance(jobs, list):
        return problems + ["spec: jobs must be a list"]
    merged, seen = [], set()
    for index, job in enumerate(jobs):
        if not isinstance(job, dict):
            problems.append(f"job #{index + 1}: must be an object")
            continue
        merged.append(merge_job(defaults, job))
        problems += _check_job(merged[-1], index, chains, seen, now)
    return problems + _stagger(merged, now)


# ---------------------------------------------------------------------------- render


def _compact(values, lo: int, hi: int) -> str:
    """A cron list with runs of three or more written as ranges; the full range is `*`."""
    values = sorted(set(values))
    if values == list(range(lo, hi + 1)):
        return "*"
    parts, run = [], [values[0]]
    for value in values[1:]:
        if value == run[-1] + 1:
            run.append(value)
            continue
        parts.append(f"{run[0]}-{run[-1]}" if len(run) >= 3 else ",".join(map(str, run)))
        run = [value]
    parts.append(f"{run[0]}-{run[-1]}" if len(run) >= 3 else ",".join(map(str, run)))
    return ",".join(parts)


def _numeric(expr: str) -> str:
    """Month and weekday names as numbers, which every host reads the same way."""
    fields = expr.split()
    for index, names in ((3, MONTHS), (4, WEEKDAYS)):
        fields[index] = re.sub(r"[a-z]+", lambda m, n=names: str(n[m.group(0)]), fields[index].lower())
    return " ".join(fields)


def _full(values, lo: int, hi: int) -> bool:
    return set(values) == set(range(lo, hi + 1))


def _shifted(expr: str, rule: Cron, offset: int) -> list[str]:
    """The cron moved by -offset minutes into UTC; one line per day shift and minute set."""
    fields = _numeric(expr).split()
    groups: dict[int, dict[int, set[int]]] = {}
    for hour in rule.hours:
        for minute in rule.minutes:
            shift, rest = divmod(hour * 60 + minute - offset, 1440)
            groups.setdefault(shift, {}).setdefault(rest // 60, set()).add(rest % 60)
    lines = []
    for shift in sorted(groups):
        if shift and not (_full(rule.days, 1, 31) and _full(rule.months, 1, 12)):
            raise ScheduleError(f"'{expr}' cannot be converted to UTC exactly: the shift crosses midnight "
                                "on a day-of-month or month schedule - write it in UTC (timezone UTC)")
        weekdays = fields[4] if shift == 0 or _full(rule.weekdays, 0, 6) else _compact(
            {(day + shift) % 7 for day in rule.weekdays}, 0, 6)
        by_minutes: dict[tuple[int, ...], list[int]] = {}
        for hour, minutes in sorted(groups[shift].items()):
            by_minutes.setdefault(tuple(sorted(minutes)), []).append(hour)
        for minutes, hours in by_minutes.items():
            lines.append(f"{_compact(minutes, 0, 59)} {_compact(hours, 0, 23)} {fields[2]} {fields[3]} {weekdays}")
    return lines


def _offset_text(minutes: int) -> str:
    sign = "+" if minutes >= 0 else "-"
    return f"UTC{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def utc_crons(job: dict, now: datetime | None = None) -> tuple[list[str], list[str]]:
    """(cron lines in UTC, note lines). Hosts disagree on local time, so every render is UTC."""
    expr, name = job["schedule"], job.get("timezone", "UTC")
    rule = parse_cron(expr)
    if name == "UTC":
        return [_numeric(expr)], []
    tz = zone(name)
    moment = next_fire(job, _utc(now or _now()))
    offset = int(moment.astimezone(tz).utcoffset().total_seconds() // 60)
    notes = [f"times are UTC, converted from {name} at {_offset_text(offset)} (its offset on {moment:%Y-%m-%d})"]
    year = moment.year
    if len({datetime(year, month, 1, tzinfo=tz).utcoffset() for month in (1, 4, 7, 10)}) > 1:
        notes.append(f"warning: {name} observes daylight saving, so after the clocks change this runs an hour "
                     "earlier or later in local time; render again after each change, or set timezone UTC")
    else:
        notes.append(f"{name} has no daylight saving, so the conversion holds all year")
    return _shifted(expr, rule, offset), notes


def _min_gap(crons: list[str], now: datetime) -> int:
    """The shortest gap between two fires, in minutes: over eight days, or over about 400 days when fewer than
    two fires fall in those eight (a monthly or yearly schedule whose crons still fire close together)."""
    start = _utc(now)
    for days in (8, 400):
        fires = sorted({m for c in crons for m in _fires(parse_cron(c), timezone.utc, start, days + 1)
                        if m < start + timedelta(days=days)})
        if len(fires) >= 2:
            break
    gaps = [int((b - a).total_seconds() // 60) for a, b in zip(fires, fires[1:])]
    return min(gaps) if gaps else 7 * 1440


def _launcher(windows: bool = False) -> str:
    return str(ROOT / "loop.cmd") if windows else (ROOT / "loop").as_posix()


AGENT_GH_ENV = "LOOP_RUN_AGENT_GH_TOKEN"  # scheduled_run.AGENT_GH_ENV: the agent's GH_TOKEN, and nothing else
AGENT_GH_SECRET = "LOOP_AGENT_GH_TOKEN"
AGENT_GH_COMMENT = "fine-grained, read-only: issues and pull requests read"
PR_WORDS = re.compile(r"\bpull[ -]?requests?\b|\bprs?\b", re.I)


def reads_github(job: dict) -> bool:
    """Whether the job's agent reads GitHub itself: an issue-triage job, a job allowed `gh` commands, or a
    fix-bug job on a pull request. Its github-actions workflow passes the agent a read-only token for that."""
    if job.get("recipe") == "issue-triage":
        return True
    if any(isinstance(rule, str) and rule.replace(" ", "").startswith("Bash(gh") for rule in job.get("allow") or []):
        return True
    if job.get("recipe") != "fix-bug":
        return False
    text = " ".join([str(job.get("request") or ""), str(job.get("done_when") or ""),
                     json.dumps(job.get("inputs") or {}, sort_keys=True)])
    return bool(PR_WORDS.search(text))


def delivery_warnings(spec: dict) -> list[str]:
    """A warning when a job pushes from github-actions: every push-triggered workflow then runs on its branch,
    with whatever secrets it can reach. Not a check failure: the person decides how their CI is set up."""
    jobs = [str(job.get("id")) for job in spec.get("jobs") or [] if isinstance(job, dict)
            and job.get("host") == "github-actions" and job.get("delivery") in ("branch", "draft-pr")]
    if not jobs:
        return []
    return [f"warning: {', '.join(jobs)} push loop/auto/ branches from github-actions: every workflow triggered by "
            "push must exclude loop/auto/** (branches-ignore) or hold no secrets outside protected environments"]


GHA_HOLD = ("the HOLD covers runs on this machine; a github-actions run keeps its evidence in its artifact, though "
            "delivery checks still refuse it")


def hold_notes(spec: dict) -> list[str]:
    """One line per enabled github-actions job: the factory HOLD reads run records, corrections and HOLD.json on
    this machine, and a github-actions run's checkout is thrown away (its REPORT.md, with the corrections it
    recorded, stays in the run's artifact). Not a check failure, and kept apart from the warnings."""
    return [f"note: {job.get('id')} runs on github-actions: {GHA_HOLD}" for job in spec.get("jobs") or []
            if isinstance(job, dict) and job.get("enabled") is True and job.get("host") == "github-actions"]


def _year_minutes(job: dict, start: date) -> int:
    """The job's budget minutes over 52 weeks from `start`: the days its cron matches (a count its timezone does
    not change), times its fires a day, times its budget minutes. Whole numbers, so the 20% line is exact."""
    rule = parse_cron(job.get("schedule"))
    zone(job.get("timezone", "UTC"))  # an unreadable timezone is left out, as its own rule reports it
    minutes = (job.get("budget") or {}).get("minutes")
    if not _is_int(minutes):
        raise ScheduleError("budget minutes is not a whole number")
    days = sum(_day_matches(rule, start + timedelta(days=offset)) for offset in range(YEAR_WEEKS * 7))
    return days * len(rule.hours) * len(rule.minutes) * minutes


def factory_warnings(spec: dict, now: datetime | None = None) -> list[str]:
    """Anti-goal 7, product work first: a warning when the enabled `factory: true` jobs take more than 20% of all
    enabled jobs' minutes a week (fires a week times budget minutes). Not a check failure: the person decides."""
    start = _utc(now or _now()).date()
    total = factory = 0
    names = []
    for job in expand(spec).get("jobs") or []:  # a job's budget may come from defaults or BUILTIN
        if not isinstance(job, dict) or job.get("enabled") is not True:
            continue
        try:
            minutes = _year_minutes(job, start)
        except (ScheduleError, TypeError, ValueError, AttributeError):
            continue  # an unreadable schedule or budget is reported by its own rule
        total += minutes
        if job.get("factory") is True:
            factory += minutes
            names.append(str(job.get("id")))
    share, whole = FACTORY_SHARE
    if not total or factory * whole <= total * share:
        return []
    return [(f"warning: factory jobs ({', '.join(names)}) take {factory / total:.0%} of the enabled jobs' minutes a "
             f"week ({factory / YEAR_WEEKS:.0f} of {total / YEAR_WEEKS:.0f}), past the {share / whole:.0%} that keeps "
             "product work first: run them less often, give them a smaller budget, or schedule more product work")]


DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def parallel_warnings(spec: dict, now: datetime | None = None) -> list[str]:
    """FD4: a warning when enabled jobs on this machine's hosts can be running at once past `defaults.parallel`:
    over the coming week, a fire that lands while other jobs' budget windows (fire to fire plus budget minutes)
    are still open, more of them than the seats allow. The run that finds no free seat ends STOP: busy and waits
    for its next fire, so a job that keeps landing there never runs. Not a check failure: the person decides."""
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    limit = defaults.get("parallel", 1)
    limit = limit if _is_int(limit) and PARALLEL[0] <= limit <= PARALLEL[1] else 1
    start = _utc(now or _now()).replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=7)
    windows = []  # (fire, end of its budget window, job id)
    for job in expand(spec).get("jobs") or []:
        if not isinstance(job, dict) or job.get("enabled") is not True or job.get("host") in AWAY_HOSTS:
            continue  # an away host's run holds no seat on this machine
        try:
            rule, tz = parse_cron(job.get("schedule")), zone(job.get("timezone", "UTC"))
            minutes = (job.get("budget") or {}).get("minutes")
            if not _is_int(minutes):
                continue
            for moment in _fires(rule, tz, start - timedelta(days=1), 9):  # a budget is at most 12 hours
                if moment >= end:
                    break
                if moment + timedelta(minutes=minutes) > start:
                    windows.append((moment, moment + timedelta(minutes=minutes), str(job.get("id"))))
        except (ScheduleError, TypeError, ValueError, AttributeError):
            continue  # an unreadable schedule, timezone or budget is reported by its own rule
    found: dict[tuple[str, ...], str] = {}
    for moment, _, job_id in sorted(windows):
        if moment < start:
            continue
        running = sorted({other for began, ends, other in windows if other != job_id and began <= moment < ends})
        key = tuple(sorted({job_id, *running}))
        if len(running) + 1 > limit and key not in found:
            found[key] = (f"warning: {job_id} fires {DAYS[moment.weekday()]} {moment:%H:%M} UTC while "
                          f"{', '.join(running)} can still be running (inside its budget minutes), more than "
                          f"defaults.parallel {limit} at once: the run that finds no free seat ends STOP: busy "
                          "(exit 1) and waits for its next fire; stagger them, or raise parallel")
    return list(found.values())


def _render_github(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid, delivery = job["id"], job["delivery"]
    secret = TOOL_SECRET[job["tool"]]
    warn = ["# warning: GitHub runs a schedule at most every 5 minutes; this cron fires more often"] \
        if _min_gap(crons, now) < 5 else []
    lines = [
        f"# .github/workflows/loop-{jid}.yml, printed by `loop schedule render --host github-actions {jid}`.",
        "# Nothing was installed: a person reviews this file and adds it through a pull request they merge.",
        "# GitHub reads cron in UTC, runs schedules on the default branch only, and may start them late.",
        *[f"# {note}" for note in notes], *warn,
        f"name: loop-{jid}",
        "on:",
        "  schedule:",
        *[f'    - cron: "{cron}"' for cron in crons],
        "  workflow_dispatch: {}",
        "concurrency:",
        f"  group: loop-{jid}",
        "  cancel-in-progress: false",
        "permissions:",
        f"  contents: {'write' if delivery in ('branch', 'draft-pr') else 'read'}",
        *(["  pull-requests: write"] if delivery == "draft-pr" else []),
        "jobs:",
        "  run:",
        "    runs-on: ubuntu-latest",
        f"    timeout-minutes: {job['budget']['minutes'] + 10}",
        "    steps:",
        "      - uses: actions/checkout@v4",
        "        with:",
        "          fetch-depth: 0",
        *(["          # the token stays out of .git/config, where the agent could read it; the runner's own push",
           "          # gets it from LOOP_RUN_GIT_TOKEN below, and the agent's environment never carries it"]
          if delivery in ("branch", "draft-pr") else
          ["          # the token stays out of .git/config, where the agent could read it"]),
        "          persist-credentials: false",
        "      # the breaker's count lives in .loop/, which a fresh checkout does not have: carry it between runs",
        "      - name: Restore the breaker state",
        "        uses: actions/cache/restore@v4",
        "        with:",
        f"          path: .loop/runs/{jid}/state.json",
        f"          key: loop-state-{jid}-${{{{ github.run_id }}}}",
        f"          restore-keys: loop-state-{jid}-",
        "      # install the pinned loop runtime (see docs/DISTRIBUTION.md)",
        "      - name: Install the pinned loop runtime",
        "        run: |",
        '          echo "Replace this step: install the pinned loop runtime (docs/DISTRIBUTION.md) '
        'and add its bin/ to $GITHUB_PATH" >&2',
        "          exit 1",
        "      - name: Commit identity for the run branch",
        "        run: |",
        '          git config user.name "github-actions[bot]"',
        '          git config user.email "41898282+github-actions[bot]@users.noreply.github.com"',
        f"      - name: loop run {jid}",
        f"        run: loop run {jid} --host github-actions",
        "        env:",
        f"          {secret}: ${{{{ secrets.{secret} }}}}",
        "          # the kill switch for a host that cannot write files: set the repository variable to off",
        "          LOOP_AUTOMATION: ${{ vars.LOOP_AUTOMATION }}",
        *(["          LOOP_RUN_GIT_TOKEN: ${{ github.token }}"] if delivery in ("branch", "draft-pr") else []),
        *(["          GH_TOKEN: ${{ github.token }}"] if delivery == "draft-pr" else []),
        *([f"          # {AGENT_GH_COMMENT}; the runner hands it to the agent as GH_TOKEN",
           f"          {AGENT_GH_ENV}: ${{{{ secrets.{AGENT_GH_SECRET} }}}}"] if reads_github(job) else []),
        "      - name: Save the breaker state",
        "        if: always()",
        "        uses: actions/cache/save@v4",
        "        with:",
        f"          path: .loop/runs/{jid}/state.json",
        f"          key: loop-state-{jid}-${{{{ github.run_id }}}}",
        "      - name: Upload the run report",
        "        if: always()",
        "        uses: actions/upload-artifact@v4",
        "        with:",
        f"          name: loop-run-{jid}",
        "          path: .loop/runs/",
        "          include-hidden-files: true",
    ]
    return "\n".join(lines) + "\n"


def _local_clock_note(host: str) -> str:
    return f"# {host} reads these times on the machine's clock: they are UTC, so shift them if the clock is not UTC."


def _render_cron(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    log = f".loop/runs/{jid}/cron.log"
    command = (f"cd {shlex.quote(workspace.as_posix())} && mkdir -p .loop/runs/{jid} && "
               f"{shlex.quote(_launcher())} run {jid} --host cron >> {log} 2>&1").replace("%", r"\%")
    lines = [f"# crontab line for loop job {jid} (add it with `crontab -e`); nothing was installed.",
             _local_clock_note("cron"), "# Plain cron skips a run the machine slept through.",
             *[f"# {note}" for note in notes], *[f"{cron} {command}" for cron in crons]]
    return "\n".join(lines) + "\n"


def _on_calendar(rule: Cron) -> list[str]:
    def cal(values, lo, hi):
        return "*" if _full(values, lo, hi) else ",".join(f"{v:02d}" for v in sorted(values))

    clock = f"{cal(rule.hours, 0, 23)}:{cal(rule.minutes, 0, 59)}:00 UTC"
    months, days = cal(rule.months, 1, 12), cal(rule.days, 1, 31)
    weekdays = ",".join(DAY_NAMES[d] for d in sorted(rule.weekdays))
    if _full(rule.weekdays, 0, 6):
        return [f"*-{months}-{days} {clock}"]
    if rule.day_star or rule.weekday_star:
        return [f"{weekdays} *-{months}-{days} {clock}"]
    return [f"*-{months}-{days} {clock}", f"{weekdays} *-{months}-* {clock}"]


def _render_systemd(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    calendars = [line for cron in crons for line in _on_calendar(parse_cron(cron))]
    lines = [
        f"# systemd user units for loop job {jid}; nothing was installed. Save both files, then run:",
        f"#   systemctl --user daemon-reload && systemctl --user enable --now loop-{jid}.timer",
        "# Persistent=true runs a slot the machine slept through at the next boot or wake.",
        *[f"# {note}" for note in notes],
        "",
        f"# ~/.config/systemd/user/loop-{jid}.service",
        "[Unit]",
        f"Description=Loop scheduled job {jid}",
        "",
        "[Service]",
        "Type=oneshot",
        f"WorkingDirectory={workspace.as_posix()}",
        f'ExecStart="{_launcher()}" run {jid} --host systemd',
        f"TimeoutStartSec={job['budget']['minutes'] + 10}min",
        "",
        f"# ~/.config/systemd/user/loop-{jid}.timer",
        "[Unit]",
        f"Description=Schedule for loop job {jid}",
        "",
        "[Timer]",
        *[f"OnCalendar={calendar}" for calendar in calendars],
        "Persistent=true",
        "",
        "[Install]",
        "WantedBy=timers.target",
    ]
    return "\n".join(lines) + "\n"


def _calendar_entries(rule: Cron) -> list[dict[str, int]]:
    """launchd StartCalendarInterval dicts: a key per restricted field, all keys must match."""
    base = [("Minute", rule.minutes, 0, 59), ("Hour", rule.hours, 0, 23), ("Month", rule.months, 1, 12)]
    by_day = base + [("Day", rule.days, 1, 31)]
    by_week = base + [("Weekday", rule.weekdays, 0, 6)]
    if _full(rule.weekdays, 0, 6):
        shapes = [by_day]
    elif rule.day_star or rule.weekday_star:
        shapes = [by_day + by_week[-1:]]
    else:
        shapes = [by_day, by_week]
    entries: list[dict[str, int]] = []
    for shape in shapes:
        combos: list[dict[str, int]] = [{}]
        for key, values, lo, hi in shape:
            if not _full(values, lo, hi):
                combos = [{**combo, key: value} for combo in combos for value in sorted(values)]
            if len(combos) > LAUNCHD_MAX_ENTRIES:
                raise ScheduleError(f"launchd needs over {LAUNCHD_MAX_ENTRIES} calendar entries for this schedule; "
                                    "use a simpler schedule or another host")
        entries += [combo for combo in combos if combo not in entries]
    return entries


def _render_launchd(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    ws = _xml(workspace.as_posix())
    entries = [entry for cron in crons for entry in _calendar_entries(parse_cron(cron))]
    calendar = ["    <dict>" + "".join(f"<key>{k}</key><integer>{v}</integer>" for k, v in entry.items()) + "</dict>"
                for entry in entries]
    args = [_launcher(), "run", jid, "--host", "launchd"]
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">',
        f"<!-- ~/Library/LaunchAgents/loop.{jid}.plist; nothing was installed. Load it with:",
        f"     launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/loop.{jid}.plist",
        "     launchd runs a slot the Mac slept through when it wakes.",
        f"     {_local_clock_note('launchd')[2:]}",
        *[f"     {note}" for note in notes],
        "-->",
        '<plist version="1.0">',
        "<dict>",
        f"  <key>Label</key><string>loop.{jid}</string>",
        "  <key>ProgramArguments</key>",
        "  <array>" + "".join(f"<string>{_xml(arg)}</string>" for arg in args) + "</array>",
        f"  <key>WorkingDirectory</key><string>{ws}</string>",
        "  <key>StartCalendarInterval</key>",
        "  <array>",
        *calendar,
        "  </array>",
        f"  <key>StandardOutPath</key><string>{ws}/.loop/runs/{jid}/launchd.log</string>",
        f"  <key>StandardErrorPath</key><string>{ws}/.loop/runs/{jid}/launchd.log</string>",
        "</dict>",
        "</plist>",
    ]
    return "\n".join(lines) + "\n"


def _ps(text: str) -> str:
    return "'" + text.replace("'", "''") + "'"


def _windows_triggers(rule: Cron, cron: str) -> list[str]:
    if not (_full(rule.days, 1, 31) and _full(rule.months, 1, 12)):
        raise ScheduleError(f"'{cron}' limits the day of month or the month; New-ScheduledTaskTrigger has only "
                            "daily and weekly triggers - use a weekly schedule or another host")
    days = "" if _full(rule.weekdays, 0, 6) else ",".join(PS_DAYS[d] for d in sorted(rule.weekdays))
    kind = f"-Weekly -DaysOfWeek {days}" if days else "-Daily"
    return [f"    (New-ScheduledTaskTrigger {kind} -At '{hour:02d}:{minute:02d}')"
            for hour in rule.hours for minute in rule.minutes]


def _render_windows(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    triggers = [line for cron in crons for line in _windows_triggers(parse_cron(cron), cron)]
    if len(triggers) > WINDOWS_MAX_TRIGGERS:
        raise ScheduleError(f"Task Scheduler allows {WINDOWS_MAX_TRIGGERS} triggers per task and this schedule "
                            f"needs {len(triggers)}; use a simpler schedule or another host")
    lines = [
        f"# Windows Task Scheduler setup for loop job {jid}; nothing was installed. Run it in PowerShell.",
        _local_clock_note("Task Scheduler"),
        "# -StartWhenAvailable runs a slot the machine slept through; IgnoreNew never starts a second copy.",
        *[f"# {note}" for note in notes],
        f"$action = New-ScheduledTaskAction -Execute {_ps(_launcher(windows=True))} "
        f"-Argument {_ps(f'run {jid} --host windows')} -WorkingDirectory {_ps(str(workspace))}",
        "$triggers = @(",
        *triggers,
        ")",
        "$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew "
        f"-ExecutionTimeLimit (New-TimeSpan -Minutes {job['budget']['minutes'] + 10})",
        f"Register-ScheduledTask -TaskPath '\\Loop\\' -TaskName {_ps('loop-' + jid)} "
        "-Action $action -Trigger $triggers -Settings $settings",
    ]
    return "\n".join(lines) + "\n"


def _interval(minutes: int) -> str:
    return f"{minutes // 60}h" if minutes % 60 == 0 else f"{minutes}m"


def _render_claude_loop(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    lines = [
        f"# Claude Code /loop for loop job {jid}: type the last line in an open Claude Code session in",
        f"#   {workspace.as_posix()}",
        "# /loop repeats on a fixed interval only while the session stays open, and does not keep the",
        "# cron's clock times; the interval below is the shortest gap between two of its fires.",
        *[f"# {note}" for note in notes],
        f"/loop {_interval(_min_gap(crons, now))} Run `loop run {jid} --host claude-loop` "
        "and report the first line of the REPORT.md it writes.",
    ]
    return "\n".join(lines) + "\n"


def _render_claude_cloud(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    lines = [
        "# claude-cloud: manual setup, unverified. A cloud scheduled task starts an agent on a fresh clone;",
        "# whether the pinned loop runtime installs there is not verified - prove it with a --dry-run first.",
        f"# In Claude Code, ask /schedule for a task named loop-{jid} on this cron (UTC) with the prompt below.",
        *[f"# {note}" for note in notes],
        *[f"# cron (UTC): {cron}" for cron in crons],
        f"Run `loop run {jid} --host claude-cloud` and follow what it prints.",
    ]
    return "\n".join(lines) + "\n"


def _render_codex(job: dict, crons: list[str], notes: list[str], workspace: Path, now: datetime) -> str:
    jid = job["id"]
    lines = [
        "# codex: manual setup, unverified. Codex app and cloud schedules are not verified here; the",
        '# verified route is an OS or GitHub Actions schedule with "tool": "codex" (render --host cron).',
        *[f"# {note}" for note in notes],
        *[f"# cron (UTC): {cron}" for cron in crons],
        f"loop run {jid} --host codex",
    ]
    return "\n".join(lines) + "\n"


RENDERERS = {
    "github-actions": _render_github, "cron": _render_cron, "systemd": _render_systemd,
    "launchd": _render_launchd, "windows": _render_windows, "claude-loop": _render_claude_loop,
    "claude-cloud": _render_claude_cloud, "codex": _render_codex,
}


def render(job: dict, host: str, workspace: Path | str, *, now: datetime | None = None) -> str:
    """The host's setup text for one job. Prints only: it never writes or installs anything."""
    if host not in RENDERERS:
        raise ScheduleError(f"host {host!r} is not one of {', '.join(HOSTS)}")
    now = _utc(now or _now())
    crons, notes = utc_crons(job, now)
    if job.get("enabled") is not True:
        notes.append(f"note: {job['id']} is disabled, so `loop run` refuses it until `loop schedule on {job['id']}`")
    return RENDERERS[host](job, crons, notes, Path(workspace), now)


# ---------------------------------------------------------------------------- run state


def kill_switch(workspace: Path | str) -> Path:
    return Path(workspace) / KILL_SWITCH


def breaker_state(workspace: Path | str, job: dict) -> dict:
    """{failed_in_a_row, max, tripped}; the runner writes the file, this only reads it."""
    breaker = job.get("breaker") if isinstance(job.get("breaker"), dict) else {}
    limit = breaker.get("max_failed_in_a_row", BUILTIN["breaker"]["max_failed_in_a_row"])
    path = Path(workspace) / RUNS / str(job.get("id")) / "state.json"
    unreadable = {"failed_in_a_row": None, "max": limit, "tripped": True, "unreadable": True}
    try:
        failed = json.loads(path.read_text(encoding="utf-8")).get("failed_in_a_row")
    except FileNotFoundError:
        return {"failed_in_a_row": 0, "max": limit, "tripped": _is_int(limit) and limit <= 0}
    except (OSError, ValueError, AttributeError):
        return unreadable
    if not _is_int(failed):  # a state file without a count is a state file someone broke: fail closed
        return unreadable
    return {"failed_in_a_row": failed, "max": limit, "tripped": _is_int(limit) and failed >= limit}


def dry_run_report(workspace: Path | str, job_id: str) -> Path | None:
    """A REPORT.md of this job whose first line is `STOP: dry-run`, newest first."""
    for path in sorted((Path(workspace) / RUNS / job_id).glob("*/REPORT.md"), reverse=True):
        try:
            with path.open(encoding="utf-8") as handle:
                if handle.readline().strip() == "STOP: dry-run":
                    return path
        except OSError:
            continue
    return None


def dry_run_refusals(report: Path) -> list[str]:
    """The `- would refuse (<code>): ...` lines of a dry-run report: each is a problem a real run stops on."""
    try:
        text = report.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return [line.strip() for line in text.splitlines() if line.strip().startswith("- would refuse")]


def _write_json(path: Path, data: object) -> None:
    """Atomic, and in the file's own line endings: a CRLF spec stays CRLF, so the diff is the change only."""
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        newline = "\r\n" if b"\r\n" in path.read_bytes() else "\n"
    except OSError:
        newline = "\n"
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temp.write_bytes((json.dumps(data, indent=2) + "\n").replace("\n", newline).encode("utf-8"))
    os.replace(temp, path)


# ---------------------------------------------------------------------------- CLI


def _say(text: str, *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    print(text.encode(encoding, "replace").decode(encoding), file=stream)


def _cmd_check(workspace: Path, args: argparse.Namespace) -> int:
    try:
        spec = load(workspace)
        problems = check(spec)
    except ScheduleError as exc:
        spec, problems = {}, [str(exc)]
    warnings = (delivery_warnings(spec) + factory_warnings(spec) + parallel_warnings(spec)
                if isinstance(spec, dict) else [])
    notes = hold_notes(spec) if isinstance(spec, dict) else []
    if args.json:
        _say(json.dumps({"ok": not problems, "spec": SPEC, "problems": problems, "warnings": warnings,
                         "notes": notes}, indent=2))
        return 2 if problems else 0
    if problems:
        _say(f"schedule check: {len(problems)} problem(s) in {SPEC}")
        for problem in problems:
            _say(f"- {problem}")
    else:
        jobs = spec.get("jobs", [])
        _say(f"schedule check: ok ({len(jobs)} jobs, {sum(j.get('enabled') is True for j in jobs)} enabled)")
    for warning in warnings + notes:
        _say(warning)
    return 2 if problems else 0


def _list_rows(workspace: Path, spec: dict, now: datetime) -> list[dict]:
    rows = []
    for job in spec.get("jobs") or []:
        if not isinstance(job, dict):
            continue
        try:
            upcoming = next_fire(job, now).strftime("%Y-%m-%d %H:%MZ") if job.get("enabled") is True else "-"
        except (ScheduleError, TypeError):
            upcoming = "invalid schedule"
        breaker = breaker_state(workspace, job)
        state = "unreadable" if breaker.get("unreadable") else (
            f"{'tripped' if breaker['tripped'] else 'ok'} {breaker['failed_in_a_row']}/{breaker['max']}")
        rows.append({"id": str(job.get("id")), "enabled": job.get("enabled") is True,
                     "schedule": str(job.get("schedule")), "host": str(job.get("host")),
                     "next_fire": upcoming, "breaker": state})
    return rows


def _cmd_list(workspace: Path, args: argparse.Namespace) -> int:
    try:
        spec = load(workspace)
    except ScheduleError as exc:
        _say(str(exc), err=True)
        return 2
    rows = _list_rows(workspace, spec, _now())
    if args.json:
        _say(json.dumps({"automation_off": kill_switch(workspace).exists(), "jobs": rows}, indent=2))
        return 0
    if kill_switch(workspace).exists():
        _say(f"automation is OFF ({KILL_SWITCH}): `loop run` refuses every job until `loop schedule on`")
    header = ("id", "enabled", "schedule", "host", "next fire (UTC)", "breaker")
    table = [header] + [(r["id"], "on" if r["enabled"] else "off", r["schedule"], r["host"], r["next_fire"],
                         r["breaker"]) for r in rows]
    widths = [max(len(row[i]) for row in table) for i in range(len(header))]
    for row in table:
        _say("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())
    return 0


def _cmd_init(workspace: Path, args: argparse.Namespace) -> int:
    path = spec_path(workspace)
    if path.exists():
        _say(f"{SPEC} already exists; init never overwrites it", err=True)
        return 2
    template = json.loads(TEMPLATE.read_text(encoding="utf-8"))
    for job in template.get("jobs", []):
        job["enabled"] = False
    _write_json(path, template)
    _say(f"wrote {SPEC} with {len(template.get('jobs', []))} jobs, every one off. Next: edit it, "
         "`loop schedule check`, then `loop run <job> --dry-run`.")
    ignored = _ignore_loop_state(workspace)
    if ignored:
        _say(ignored)
    return 0


LOOP_IGNORES = {".loop", ".loop/", "/.loop", "/.loop/", "**/.loop", "**/.loop/", ".loop/*", "/.loop/*", ".loop/**"}


def _ignore_loop_state(workspace: Path) -> str:
    """Runs keep locks, reports, worktrees and parked actions in .loop/; a schedule committed without the
    ignore line would let a plain `git add -A` carry them into a commit. Says what it did, or ''."""
    path = workspace / ".gitignore"
    try:
        raw = path.read_bytes() if path.is_file() else b""
    except OSError as exc:
        return f"could not read .gitignore ({exc}): add .loop/ to it so run state stays on this machine"
    text = raw.decode("utf-8", errors="replace")
    if any(line.strip() in LOOP_IGNORES for line in text.splitlines()):
        return ""
    newline = "\r\n" if "\r\n" in text else "\n"
    lead = newline if text and not text.endswith("\n") else ""
    try:
        path.write_bytes(raw + f"{lead}.loop/*{newline}!.loop/dev_config.json{newline}".encode("utf-8"))
    except OSError as exc:
        return f"could not write .gitignore ({exc}): add .loop/ to it so run state stays on this machine"
    return ("added .loop/* to .gitignore (all but .loop/dev_config.json, which a hosted run needs for its test "
            "command): run state, locks and parked actions stay on this machine")


def _cmd_render(workspace: Path, args: argparse.Namespace) -> int:
    try:
        spec = load(workspace)
        problems = check(spec)
        job = find_job(spec, args.job)
        if problems or job is None:
            for problem in problems or [f"no job {args.job} in {SPEC}"]:
                _say(problem, err=True)
            return 2
        _say(render(job, args.host or job["host"], workspace).rstrip("\n"))
    except ScheduleError as exc:
        _say(str(exc), err=True)
        return 2
    return 0


def _set_enabled(workspace: Path, job_id: str, enabled: bool) -> tuple[dict | None, dict | None, bool]:
    """(spec, the job, whether its enabled flag changed)."""
    raw = read_spec(workspace)
    target = next((j for j in raw.get("jobs") or [] if isinstance(j, dict) and j.get("id") == job_id), None)
    changed = target is not None and target.get("enabled") is not enabled
    if target is not None:
        target["enabled"] = enabled
    return raw, target, changed


def _env_off_note() -> str:
    """LOOP_AUTOMATION=off still refuses every run in this process, whatever the file says."""
    if os.environ.get("LOOP_AUTOMATION", "").strip().lower() == "off":
        return ("note: LOOP_AUTOMATION=off is still set in this environment (or the host's), so `loop run` "
                "refuses every job there until it is unset")
    return ""


def _cmd_off(workspace: Path, args: argparse.Namespace) -> int:
    if not args.job:
        switch = kill_switch(workspace)
        switch.parent.mkdir(parents=True, exist_ok=True)
        switch.write_text(f"automation turned off at {_now():%Y-%m-%dT%H:%M:%SZ} by `loop schedule off`\n",
                          encoding="utf-8")
        _say(f"automation is OFF: `loop run` refuses every job while {KILL_SWITCH} exists (`loop schedule on` clears it)")
        return 0
    try:
        raw, target, changed = _set_enabled(workspace, args.job, False)
    except ScheduleError as exc:
        _say(str(exc), err=True)
        return 2
    if target is None:
        _say(f"no job {args.job} in {SPEC}", err=True)
        return 2
    if not changed:
        _say(f"{args.job} was already off in {SPEC}; nothing written")
        return 0
    _write_json(spec_path(workspace), raw)
    _say(f"{args.job} is off in {SPEC}; commit the change so every host sees it")
    return 0


def _cmd_on(workspace: Path, args: argparse.Namespace) -> int:
    still_off = _env_off_note()
    if not args.job:
        switch = kill_switch(workspace)
        if switch.exists():
            switch.unlink()
            _say(f"automation is back ON: {KILL_SWITCH} removed")
        else:
            _say("automation was not off")
        if still_off:
            _say(still_off)
        return 0
    try:
        raw, target, changed = _set_enabled(workspace, args.job, True)
        problems = check(raw) if target is not None else [f"no job {args.job} in {SPEC}"]
    except ScheduleError as exc:
        problems, changed = [str(exc)], False
    if problems:
        _say(f"{args.job} stays off: the spec would not pass `loop schedule check`", err=True)
        for problem in problems:
            _say(f"- {problem}", err=True)
        return 2
    report = dry_run_report(workspace, args.job)
    if report is None:
        _say(f"{args.job} stays off: no dry-run report yet. Run `loop run {args.job} --dry-run` and read its "
             f"{RUNS}/{args.job}/<slot>/REPORT.md first", err=True)
        return 2
    refused = dry_run_refusals(report)
    if refused:
        _say(f"{args.job} stays off: its newest dry run ({RUNS}/{args.job}/{report.parent.name}/REPORT.md) says a real "
             f"run would be refused. Fix this, run `loop run {args.job} --dry-run` again, then `loop schedule on`:",
             err=True)
        for line in refused:
            _say(line, err=True)
        return 2
    host = merge_job(raw.get("defaults"), target)["host"]
    if not changed:
        _say(f"{args.job} was already on in {SPEC}; nothing written")
    else:
        _write_json(spec_path(workspace), raw)
        _say(f"{args.job} is on in {SPEC}; commit the change. Nothing is installed yet - next run:")
        _say(f"  loop schedule render --host {host} {args.job}")
    if still_off:
        _say(still_off)
    if kill_switch(workspace).exists():
        _say(f"note: automation is OFF ({KILL_SWITCH}): `loop run` refuses every job until `loop schedule on`")
    return 0


def _cmd_reset(workspace: Path, args: argparse.Namespace) -> int:
    if not JOB_ID.match(args.job):
        _say(f"{args.job!r} is not a job id", err=True)
        return 2
    path = workspace / RUNS / args.job / "state.json"
    try:
        state = json.loads(path.read_text(encoding="utf-8"))
        state = state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        state = {}
    state["failed_in_a_row"] = 0
    _write_json(path, state)
    _say(f"breaker for {args.job} reset: failed_in_a_row is 0")
    return 0


COMMANDS = {"check": _cmd_check, "list": _cmd_list, "init": _cmd_init, "render": _cmd_render,
            "off": _cmd_off, "on": _cmd_on, "reset": _cmd_reset}
GUARDED = ("on", "off", "reset", "init")


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--workspace", default=argparse.SUPPRESS)
    parser = argparse.ArgumentParser(prog="loop schedule", description="Check, list and render scheduled jobs.",
                                     epilog=KEYS_HELP, parents=[common])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", parents=[common], help="validate plan/SCHEDULES.json (exit 2 on problems)").add_argument(
        "--json", action="store_true")
    sub.add_parser("list", parents=[common], help="jobs, next fire and breaker state").add_argument(
        "--json", action="store_true")
    sub.add_parser("init", parents=[common], help="write plan/SCHEDULES.json from the template, every job off")
    render_cmd = sub.add_parser("render", parents=[common], help="print a host's setup; installs nothing")
    render_cmd.add_argument("--host", choices=HOSTS, default=None)
    render_cmd.add_argument("job")
    for name, text in (("off", "no job: the kill switch; a job: disable it"),
                       ("on", "no job: clear the kill switch; a job: enable it after a dry run")):
        sub.add_parser(name, parents=[common], help=text).add_argument("job", nargs="?")
    sub.add_parser("reset", parents=[common], help="zero a job's breaker").add_argument("job")
    return parser


def main(argv: list[str] | None = None) -> int:
    """`loop schedule check|list|init|render|off|on|reset`; on, off, reset and init need a person."""
    sys.path.insert(0, str(ROOT / "scripts"))
    import unattended
    from workspace_utils import resolve_workspace

    args = _parser().parse_args(argv)
    workspace = resolve_workspace(getattr(args, "workspace", None))
    if args.cmd in GUARDED:
        reason = unattended.refusal(workspace, f"loop schedule {args.cmd}")
        if reason:
            _say(reason, err=True)
            return 2
    return COMMANDS[args.cmd](workspace, args)


if __name__ == "__main__":
    raise SystemExit(main())
