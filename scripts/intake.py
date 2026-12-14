#!/usr/bin/env python3
"""The intake queue: one list of work in `.loop/queue.jsonl` that people and scheduled runs take from (`loop queue`).

Every change is one appended event, `{op, id, at, run_id, ...}`; the queue is the fold of them, so a torn line or
a lost race never corrupts an item. `add` takes a title, a kind, a source, a ref, a customer flag and a detail:

    kinds    bug, performance, maintenance, check, sweep  -> the agent lane (unattended runs take these)
             feature, experience                          -> the person lane (agents only draft)
    sources  triage, keep-pr-green, plan-task, ratchet, sweep, explore, manual

An item is open, then claimed (a run id and a lease that ends with the job's budget), then delivered (a branch), then
closed by a person; a person may drop an open one. An expired claim is open again. A second `add` with the same
source and ref returns the item already there (or the one a person dropped) instead of adding another.

Unattended (an agent inside a run): `add` is allowed (at most RUN_CAP a run), `claim` takes agent-lane items only,
`release` lets go of the run's own claim, and `deliver`, `close` and `drop` are refused: the runner marks delivery,
and only a person closes or drops. A customer bug closes only with an attended `loop queue close <id>` naming its
delivered branch or a branch merged into the default branch with a commit newer than the item, or with `--why`.
There is no defer.

An item TRIES runs took and ended without delivering (parked, blocked, or done with nothing delivered) waits for a
person: it stays open and keeps its place, but no run claims it again until a person hands it back with an attended
`loop queue release <id>`, so one item a run cannot deliver never blocks the lane behind it.

The claim order: customer bugs, then other bugs, then performance, maintenance, check and sweep items, then the
person lane; oldest first within each. Inside a run's worktree the queue is the main workspace's, like a parked
action. Item text is redacted before it is written, and events carry ids and kinds, never titles. Every write takes
the queue's lock file, so the trim's rewrite never loses an event another process appended.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

LOG = ".loop/queue.jsonl"
KINDS = ("bug", "performance", "maintenance", "check", "sweep", "feature", "experience")  # the claim order
AGENT_KINDS = ("bug", "performance", "maintenance", "check", "sweep")
PERSON_KINDS = ("feature", "experience")
LANES = ("agent", "person")
SOURCES = ("triage", "keep-pr-green", "plan-task", "ratchet", "sweep", "explore", "manual")
OPS = ("add", "claim", "release", "deliver", "close", "drop")
LIVE = ("open", "claimed", "delivered")
STATES = (*LIVE, "closed", "dropped")
# The kinds a job with "intake": "queue" takes when it names none, by its recipe.
DEFAULT_KINDS = {"fix-bug": ("bug",), "issue-triage": ("bug",), "performance": ("performance",),
                 "refactor": ("maintenance",), "docs": ("sweep", "check")}
# A job's "intake": "queue" needs an item (none queued: STOP: nothing queued); "queue-first" takes one when one is
# queued, else runs its request as written.
INTAKES = ("queue", "queue-first")
ID = re.compile(r"^Q-[0-9a-f]{12}$")
MAX_EVENTS = 5000  # the bounded tail; the trim drops the events of closed items, never a live or dropped item
TRIM_TO = 0.8  # a trim drops closed items until the log is this share of MAX_EVENTS, so it rewrites rarely
LOCK_STALE_S = 30.0  # a queue lock older than this was left by a process that died mid-write
RUN_CAP = 50  # items one scheduled run may add
TRIES = 2  # runs that ended without delivering an item before it waits for a person
TITLE_MAX, REF_MAX, DETAIL_MAX, WHY_MAX = 200, 200, 1000, 300
CLAIM_MINUTES = 60  # the lease of a claim made from the command line
# not ready: stopped, or built and awaiting verification (build_phase reads review and verifying that way)
READY_SKIP = ("blocked", "cancelled", "canceled", "dropped", "wontfix", "deferred", "review", "verifying")
AGENT_TASK_TYPES = {"bug": "bug", "chore": "maintenance"}


class QueueError(ValueError):
    """A queue change that cannot be made: an unknown item, a refused step, a bad field."""


# ---------------------------------------------------------------------------- reading


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _when(value: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def lane(kind: object) -> str:
    return "person" if kind in PERSON_KINDS else "agent"


def _home(workspace: Path | str) -> Path:
    """Where the queue lives: the main workspace when called from inside a scheduled run's worktree."""
    from scheduled_run import home_workspace

    return home_workspace(workspace)


def path(workspace: Path | str) -> Path:
    return _home(workspace) / LOG


def events(workspace: Path | str) -> list[dict]:
    """Every event that parses, in file order; a torn line is skipped with a degraded note."""
    log = path(workspace)
    if not log.is_file():
        return []
    import event_store

    return event_store._lines(log, "intake.events")  # noqa: SLF001 - the one torn-line-tolerant reader


def _one_line(value: object, limit: int) -> str:
    from pending_writes import _redact as redact  # the runner's redaction, then the safeguard's patterns

    text = redact(" ".join(str(value or "").split()))
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def _holder(item: dict, event: dict) -> bool:
    """A run lets go of, or delivers, only its own claim: the claim's token, else its run id. A person may act
    on any."""
    claim = item.get("claim") or {}
    if event.get("token"):
        return event["token"] == claim.get("token")
    if event.get("run_id"):
        return event["run_id"] == claim.get("run_id")
    return True


def _state_at(item: dict, moment: datetime) -> str:
    """The item's state at `moment`: a claim whose lease has ended counts as open."""
    if item["state"] == "claimed":
        until = _when((item.get("claim") or {}).get("until"))
        if until is None or until <= moment:
            return "open"
    return item["state"]


def waits(item: dict) -> bool:
    """An open item TRIES runs took and gave back undelivered: no run claims it until a person hands it back."""
    return item.get("state") == "open" and int(item.get("tries") or 0) >= TRIES


def fold(log: list[dict], now: datetime | None = None) -> dict[str, dict]:
    """{id: item} from the events. A step that is not valid where it stands (a second claim on a claimed item, a
    run closing anything, a drop after a claim, a run claiming an item that waits for a person) is ignored, so the
    file alone decides who holds what."""
    items: dict[str, dict] = {}
    for seq, event in enumerate(log):
        op, item_id, at = event.get("op"), str(event.get("id") or ""), _when(event.get("at"))
        if op not in OPS or not ID.match(item_id) or at is None:
            continue
        item = items.get(item_id)
        if op == "add":
            if item is None and event.get("kind") in KINDS and event.get("source") in SOURCES and event.get("title"):
                items[item_id] = {
                    "id": item_id, "title": str(event["title"]), "kind": event["kind"], "lane": lane(event["kind"]),
                    "source": event["source"], "ref": str(event.get("ref") or ""),
                    "customer": event.get("customer") is True, "detail": str(event.get("detail") or ""),
                    "added_at": event["at"], "added_by": str(event.get("run_id") or ""), "seq": seq,
                    "state": "open", "claim": {}, "branch": "", "why": "", "tries": 0,
                }
            continue
        if item is None:
            continue
        state, person = _state_at(item, at), not event.get("run_id")
        if op == "claim" and state == "open" and _when(event.get("until")) is not None:
            if not person and (item["lane"] == "person" or item["tries"] >= TRIES):
                continue  # a run never holds a person-lane item, nor one that waits for a person
            item.update(state="claimed", claim={"run_id": str(event.get("run_id") or ""), "at": event["at"],
                                                "until": str(event["until"]), "token": str(event.get("token") or "")})
        elif op == "release" and state == "claimed" and _holder(item, event):
            item.update(state="open", claim={})
            if person:
                item["tries"] = 0
            elif event.get("tried") is True:
                item["tries"] += 1  # the run ended without delivering it
        elif op == "release" and state == "open" and person:
            item["tries"] = 0  # a person hands an item that waits back to the runs
        elif (op == "deliver" and str(event.get("branch") or "")
              and (state == "claimed" and _holder(item, event) or state == "open" and person)):
            item.update(state="delivered", branch=str(event["branch"]), delivered_at=event["at"],
                        delivered_by=str(event.get("run_id") or ""), claim={})
        elif op == "close" and person and state in LIVE:
            item.update(state="closed", closed_at=event["at"], why=str(event.get("why") or ""),
                        branch=str(event.get("branch") or item["branch"]), claim={})
        elif op == "drop" and person and state == "open":
            item.update(state="dropped", dropped_at=event["at"], why=str(event.get("why") or ""), claim={})
    moment = now or _now()
    for item in items.values():
        if item["state"] == "claimed" and _state_at(item, moment) == "open":
            item.update(state="open", expired_claim=item["claim"], claim={})
    return items


def items(workspace: Path | str, now: datetime | None = None) -> dict[str, dict]:
    return fold(events(workspace), now)


def _rank(item: dict) -> tuple:
    customer_bug = item["customer"] and item["kind"] == "bug"
    return (0 if customer_bug else 1, KINDS.index(item["kind"]), str(item["added_at"]), item["seq"])


def ordered(state: dict[str, dict], *, states: tuple[str, ...] = ("open",), lane_name: str | None = None,
            kinds: tuple[str, ...] | list[str] | None = None, for_run: bool = False) -> list[dict]:
    """Items in claim order: customer bugs, other bugs, performance, maintenance, check, sweep, then the person
    lane; oldest first within each. `for_run`: without the items that wait for a person."""
    chosen = [item for item in state.values() if item["state"] in states
              and (lane_name is None or item["lane"] == lane_name) and (not kinds or item["kind"] in kinds)
              and not (for_run and waits(item))]
    return sorted(chosen, key=_rank)


def peek(workspace: Path | str, *, lane_name: str = "agent", kinds: tuple[str, ...] | list[str] | None = None,
         now: datetime | None = None, for_run: bool = False) -> dict | None:
    """The item `claim` would take next (`for_run`: a run's claim); changes nothing."""
    found = ordered(items(workspace, now), lane_name=lane_name, kinds=kinds, for_run=for_run)
    return found[0] if found else None


def job_kinds(job: dict) -> tuple[str, ...]:
    """The kinds a job with "intake": "queue" takes: its own list, else its recipe's default, else none."""
    kinds = job.get("kinds")
    if isinstance(kinds, list) and kinds:
        return tuple(str(kind) for kind in kinds)
    return DEFAULT_KINDS.get(str(job.get("recipe") or ""), ())


# ---------------------------------------------------------------------------- writing


def _trim(log: Path, limit: int | None = None) -> None:
    """Past `limit` lines: a dropped item keeps only its add and drop (so a feeder never brings back what a person
    dropped), and the oldest closed items go until the log is TRIM_TO of the limit; an open, claimed or delivered
    item keeps every event (the fold would lose who holds it). Nothing to drop: nothing is rewritten. Run under the
    queue lock, through a temp file, so a crash never leaves half a log."""
    limit = MAX_EVENTS if limit is None else limit
    lines = [line for line in log.read_text(encoding="utf-8", errors="replace").splitlines() if line.strip()]
    if len(lines) <= limit:
        return
    parsed = []
    for line in lines:
        try:
            event = json.loads(line)
        except ValueError:
            event = None
        parsed.append(event if isinstance(event, dict) else None)
    state = fold([event for event in parsed if event is not None])
    dropped = {item_id for item_id, item in state.items() if item["state"] == "dropped"}
    rows = [(line, event) for line, event in zip(lines, parsed) if event is not None
            and not (str(event.get("id") or "") in dropped and event.get("op") not in ("add", "drop"))]
    counts = Counter(str(event.get("id") or "") for _, event in rows)
    over, gone = len(rows) - int(limit * TRIM_TO), set()
    for item in sorted((item for item in state.values() if item["state"] == "closed"), key=lambda item: item["seq"]):
        if over <= 0:
            break
        gone.add(item["id"])
        over -= counts[item["id"]]
    kept = [line for line, event in rows if str(event.get("id") or "") not in gone]
    if len(kept) == len(lines):
        return  # every line belongs to a live or dropped item: a rewrite would change nothing
    temp = log.with_name(log.name + ".tmp")
    temp.write_text("".join(f"{line}\n" for line in kept), encoding="utf-8", newline="\n")
    os.replace(temp, log)


@contextlib.contextmanager
def _locked(log: Path):
    """One writer at a time: `queue.jsonl.lock`, an exclusive create beside the log. Every append and the trim's
    rewrite hold it, so a rewrite never loses an event another process appended. A lock older than LOCK_STALE_S
    was left by a process that died mid-write, and is removed."""
    lock = log.with_name(log.name + ".lock")
    token = uuid.uuid4().hex
    deadline = time.monotonic() + 2 * LOCK_STALE_S
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except (FileExistsError, PermissionError):  # Windows: PermissionError while the last holder deletes it
            if time.monotonic() > deadline:
                raise QueueError(f"{lock.name} stayed held for {2 * LOCK_STALE_S:.0f}s: another queue write is "
                                 "stuck") from None
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE_S:
                    lock.unlink()
                    continue
            except OSError:
                pass  # let go of meanwhile, or still being written: try again
            time.sleep(0.01)
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(token)
        break
    try:
        yield
    finally:
        try:
            if lock.read_text(encoding="utf-8") == token:
                lock.unlink()
        except OSError:
            pass


def _append(log: Path, event: dict) -> None:
    """One line, on a line of its own even after a torn write, then the bounded tail; under the queue lock."""
    log.parent.mkdir(parents=True, exist_ok=True)
    with _locked(log):
        lead = ""
        if log.is_file() and log.stat().st_size:
            with log.open("rb") as handle:
                handle.seek(-1, 2)
                lead = "" if handle.read(1) == b"\n" else "\n"
        with log.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(lead + json.dumps(event, sort_keys=True) + "\n")
        try:
            _trim(log)
        except OSError:
            pass


def _emit(home: Path, op: str, item: dict, run_id: str) -> None:
    """Ids, kinds and flags only: never a title, a ref or a detail."""
    try:
        import event_store

        payload = {"id": item["id"], "kind": item["kind"], "lane": item["lane"], "source": item["source"],
                   "customer": item["customer"], "run_id": run_id}
        event_store.append(home, f"queue.{op}", payload, idempotency_key=f"queue:{op}:{item['id']}:{uuid.uuid4().hex}")
    except Exception as exc:  # noqa: BLE001 - the queue is the record; a missing event is a note
        from degraded import note

        note(f"intake.{op}", exc)


def _run(workspace: Path | str, run_id: str | None) -> str:
    import unattended

    return str(run_id if run_id is not None else unattended.run_id(workspace) or "")


def _refused(workspace: Path | str, action: str) -> None:
    import unattended

    refused = unattended.refusal(workspace, action)
    if refused:
        raise QueueError(refused)


def _unattended(workspace: Path | str) -> bool:
    import unattended

    return unattended.is_unattended(workspace)


def _write(home: Path, op: str, item_id: str, run_id: str, **fields: object) -> dict:
    event = {"op": op, "id": item_id, "at": _iso(_now()), "run_id": run_id, **fields}
    _append(home / LOG, event)
    return event


def _live(home: Path, item_id: str) -> dict:
    item = items(home).get(item_id)
    if item is None:
        raise QueueError(f"no queue item {item_id!r} in {LOG}")
    return item


def add(workspace: Path | str, title: str, kind: str, source: str, *, ref: str = "", customer: bool = False,
        detail: str = "", run_id: str | None = None) -> tuple[dict, bool]:
    """(the item, whether it is new). The same source and ref return the item already open, claimed or delivered,
    or the one a person dropped: a feeder never brings back what a person decided against."""
    if kind not in KINDS:
        raise QueueError(f"--kind is one of {', '.join(KINDS)}, not {kind!r}")
    if source not in SOURCES:
        raise QueueError(f"--source is one of {', '.join(SOURCES)}, not {source!r}")
    clean = _one_line(title, TITLE_MAX)
    if not clean:
        raise QueueError("a queue item needs a title")
    ref = _one_line(ref, REF_MAX)
    home, run = _home(workspace), _run(workspace, run_id)
    state = items(home)
    if ref:
        same = [item for item in state.values() if item["source"] == source and item["ref"] == ref
                and item["state"] in (*LIVE, "dropped")]
        if same:
            return min(same, key=lambda item: item["seq"]), False
    if run and sum(1 for item in state.values() if item["added_by"] == run) >= RUN_CAP:
        raise QueueError(f"run {run} already added {RUN_CAP} queue items, the most one run may")
    item_id = f"Q-{uuid.uuid4().hex[:12]}"
    _write(home, "add", item_id, run, title=clean, kind=kind, source=source, ref=ref, customer=bool(customer),
           detail=_one_line(detail, DETAIL_MAX))
    item = _live(home, item_id)
    _emit(home, "added", item, run)
    return item, True


def claim(workspace: Path | str, *, kinds: tuple[str, ...] | list[str] | None = None, item_id: str = "",
          lane_name: str = "agent", seconds: float = CLAIM_MINUTES * 60, run_id: str | None = None) -> dict | None:
    """Take the next open item (or `item_id`) for `seconds`; None when nothing matches. A run, and anything
    unattended, takes from the agent lane only, and never an item that waits for a person. Two takers racing for
    one item: the first claim in the file holds it, and the other moves on to the next."""
    home, run = _home(workspace), _run(workspace, run_id)
    for_run = bool(run) or _unattended(workspace)
    if for_run:
        lane_name = "agent"
    for _ in range(8):
        pool = ordered(items(home), lane_name=lane_name, kinds=kinds, for_run=for_run)
        if item_id:
            pool = [item for item in pool if item["id"] == item_id]
        if not pool:
            return None
        token = uuid.uuid4().hex
        until = _now() + timedelta(seconds=max(1.0, float(seconds)))
        _write(home, "claim", pool[0]["id"], run, until=_iso(until), token=token)
        held = items(home).get(pool[0]["id"]) or {}
        if held.get("state") == "claimed" and held["claim"].get("token") == token:
            _emit(home, "claimed", held, run)
            return held
    return None


def release(workspace: Path | str, item_id: str, *, run_id: str | None = None, token: str = "",
            tried: bool = False) -> dict:
    """Put a claimed item back: a run only its own claim, a person any. `tried` (the runner's): the run ended
    without delivering it, one of the TRIES after which it waits for a person. A person also hands an open item
    that waits back to the runs (refused unattended)."""
    home, run = _home(workspace), _run(workspace, run_id)
    item = _live(home, item_id)
    if item["state"] == "open" and item["tries"]:
        if run:
            raise QueueError(f"{item_id} is open after {item['tries']} run(s) did not deliver it: only a person "
                             f"hands it back (an attended `loop queue release {item_id}`)")
        _refused(workspace, f"loop queue release {item_id}")
        _write(home, "release", item_id, "")
        item = _live(home, item_id)
        _emit(home, "released", item, "")
        return item
    if item["state"] != "claimed":
        raise QueueError(f"{item_id} is {item['state']}, not claimed: nothing to release")
    if not _holder(item, {"run_id": run, "token": token}):
        raise QueueError(f"{item_id} is claimed by run {item['claim'].get('run_id') or 'a person'}, not this one")
    _write(home, "release", item_id, run, **({"token": token} if token else {}),
           **({"tried": True} if tried and run else {}))
    item = _live(home, item_id)
    _emit(home, "released", item, run)
    return item


def deliver(workspace: Path | str, item_id: str, branch: str, *, run_id: str | None = None, token: str = "") -> dict:
    """Mark an item delivered on `branch`. The runner does this for its run; inside a run it is refused, so an
    agent never marks its own work delivered."""
    _refused(workspace, f"loop queue deliver {item_id}")
    home, run = _home(workspace), _run(workspace, run_id)
    branch = str(branch or "").strip()
    if not _ref_ok(branch):
        raise QueueError(f"--branch takes a branch name, not {branch!r}")
    item = _live(home, item_id)
    if item["state"] not in ("open", "claimed") or (item["state"] == "open" and run):
        raise QueueError(f"{item_id} is {item['state']}: only an open or claimed item is delivered")
    if item["state"] == "claimed" and not _holder(item, {"run_id": run, "token": token}):
        raise QueueError(f"{item_id} is claimed by run {item['claim'].get('run_id') or 'a person'}, not this one")
    _write(home, "deliver", item_id, run, branch=branch, **({"token": token} if token else {}))
    item = _live(home, item_id)
    if item["state"] != "delivered":
        raise QueueError(f"{item_id} was not marked delivered (it is {item['state']})")
    _emit(home, "delivered", item, run)
    return item


def _ref_ok(name: str) -> bool:
    from schedules import ref_name_ok

    return ref_name_ok(name) and not name.startswith("refs/")


def _not_landed(home: Path, branch: str, item: dict) -> str:
    """'' when `branch` (local, or origin's copy) is a fix branch in the default branch (origin's, else main or
    master) whose newest commit is no older than the item; otherwise why not. The default branch itself, or a
    branch merged before the item was queued, holds no fix for it."""
    import checks

    try:
        import verification

        root = verification.code_root(home)
    except Exception:  # noqa: BLE001 - the workspace itself is the fallback
        root = home

    def git(*args: str):
        return checks._git(root, *args)  # noqa: SLF001

    tips = [f"refs/heads/{branch}", f"refs/remotes/origin/{branch}"]
    bases = ["refs/remotes/origin/HEAD", "refs/remotes/origin/main", "refs/remotes/origin/master",
             "refs/heads/main", "refs/heads/master"]
    known = [ref for ref in tips + bases if git("rev-parse", "--verify", "--quiet", ref).returncode == 0]
    default = {"main", "master"} | {git("rev-parse", "--abbrev-ref", ref).stdout.strip().split("/", 1)[-1]
                                     for ref in ("refs/remotes/origin/HEAD",) if ref in known}
    if branch in default or branch == "HEAD":
        return (f"{branch} is the default branch, not a fix branch: name the branch the fix was made on, or say "
                "why (--why \"<where it landed>\")")
    added = _when(item.get("added_at"))
    for tip in (ref for ref in tips if ref in known):
        if not any(git("merge-base", "--is-ancestor", tip, base).returncode == 0
                   for base in bases if base in known):
            continue
        newest = _when(git("log", "-1", "--format=%cI", tip).stdout.strip())
        if added is not None and (newest is None or newest < added.replace(microsecond=0)):
            return (f"{branch} is merged, but its newest commit ({newest.isoformat() if newest else 'unknown'}) is "
                    f"older than {item['id']} ({item['added_at']}), so it holds no fix for it: name the fix branch, "
                    "or say why (--why \"<where it landed>\")")
        return ""
    return (f"{branch} is neither {item['id']}'s delivered branch ({item['branch'] or 'none yet'}) nor merged into "
            "the default branch here; a squash merge or a deleted branch closes with --why \"<where it landed>\"")


def close(workspace: Path | str, item_id: str, *, branch: str = "", why: str = "") -> dict:
    """A person closes an item: a delivered one as it is, any live one naming its delivered branch or a merged
    fix branch newer than the item, or with a reason. A customer bug always needs the branch or the reason.
    Refused unattended."""
    _refused(workspace, f"loop queue close {item_id}")
    home = _home(workspace)
    item = _live(home, item_id)
    if item["state"] not in LIVE:
        raise QueueError(f"{item_id} is already {item['state']}")
    branch, why = str(branch or "").strip(), _one_line(why, WHY_MAX)
    if branch:
        if not _ref_ok(branch):
            raise QueueError(f"--branch takes a branch name, not {branch!r}")
        problem = "" if branch == item["branch"] else _not_landed(home, branch, item)
        if problem:
            raise QueueError(problem)
    elif not why:
        if item["customer"] and item["kind"] == "bug":
            raise QueueError(f"{item_id} is a customer bug: close it naming its delivered or merged branch "
                             "(--branch <name>), or say why (--why \"...\")")
        if item["state"] != "delivered":
            raise QueueError(f"{item_id} is {item['state']}, not delivered: close it with --why \"...\", or drop it")
    _write(home, "close", item_id, "", **({"branch": branch} if branch else {}), **({"why": why} if why else {}))
    item = _live(home, item_id)
    _emit(home, "closed", item, "")
    return item


def drop(workspace: Path | str, item_id: str, why: str) -> dict:
    """A person drops an open item, saying why. Refused unattended; there is no defer."""
    _refused(workspace, f"loop queue drop {item_id}")
    home = _home(workspace)
    item = _live(home, item_id)
    if item["state"] != "open":
        raise QueueError(f"{item_id} is {item['state']}: only an open item is dropped (release a claim first)")
    why = _one_line(why, WHY_MAX)
    if not why:
        raise QueueError("say why the item is dropped: --why \"...\"")
    _write(home, "drop", item_id, "", why=why)
    item = _live(home, item_id)
    _emit(home, "dropped", item, "")
    return item


# ---------------------------------------------------------------------------- feeders


def ready_tasks(workspace: Path | str) -> list[dict]:
    """The tasks in TASKS.yml with nothing left to wait for: not done, not in progress, not blocked or cancelled,
    and every TASK id they are blocked by done."""
    import task_context

    tasks = task_context.parse_tasks(_home(workspace))
    status = {task["id"]: str(task.get("status") or "").lower() for task in tasks}
    ready = []
    for task in tasks:
        mine = status[task["id"]]
        if mine in task_context.DONE_STATUSES or mine in task_context.ACTIVE_STATUSES or mine in READY_SKIP:
            continue
        blockers = task.get("blocked_by") or []
        blockers = [blockers] if isinstance(blockers, str) else blockers
        if any(b.startswith("TASK") and status.get(b) not in task_context.DONE_STATUSES for b in blockers):
            continue
        ready.append(task)
    return ready


def task_kind(task: dict) -> str:
    """A task's `type:` (or `kind:`) field: bug and chore go to the agent lane, anything else to the person lane."""
    value = str(task.get("type") or task.get("kind") or "").strip().lower()
    if value in AGENT_TASK_TYPES:
        return AGENT_TASK_TYPES[value]
    return "experience" if value == "experience" else "feature"


def sync_tasks(workspace: Path | str, *, write: bool = True) -> list[tuple[dict, bool]]:
    """One plan-task item per ready task, its ref the task id; [(item or proposal, new)]."""
    out = []
    for task in ready_tasks(workspace):
        title = f"{task['id']}: {task.get('title') or task['id']}"
        kind = task_kind(task)
        if write:
            out.append(add(workspace, title, kind, "plan-task", ref=task["id"]))
        else:
            out.append(({"id": "-", "title": title, "kind": kind, "lane": lane(kind), "source": "plan-task",
                         "ref": task["id"], "customer": False, "state": "proposed"}, True))
    return out


# ---------------------------------------------------------------------------- the brief


def brief_lines(workspace: Path | str, now: datetime | None = None) -> list[str]:
    """The Queue section of `loop status`, or [] when nothing is open and no customer bug waits. Ids and refs only:
    a title can quote a report."""
    state = items(workspace, now)
    live = [item for item in state.values() if item["state"] in LIVE]
    customer = ordered(state, states=LIVE, kinds=("bug",))
    customer = [item for item in customer if item["customer"]]
    if not customer and not any(item["state"] == "open" for item in live):
        return []

    def count(lane_name: str, state_name: str) -> int:
        return sum(1 for item in live if item["lane"] == lane_name and item["state"] == state_name)

    shown = ", ".join(f"`{item['id']}` {item['state']}" + (" and waits for you" if waits(item) else "")
                      + (f" ({item['ref']})" if item["ref"] else "")
                      for item in customer[:8]) + (f" and {len(customer) - 8} more" if len(customer) > 8 else "")
    delivered = count("agent", "delivered")
    waiting = sum(1 for item in live if item["lane"] == "agent" and waits(item))
    return [
        "## Queue", "",
        *([f"- Customer bugs waiting: {len(customer)} ({shown}); only you close one"] if customer else []),
        f"- Agent lane: {count('agent', 'open')} open, {count('agent', 'claimed')} claimed, {delivered} delivered"
        + (" (`loop queue close <id>` once merged)" if delivered else ""),
        *([f"- Waiting for you: {waiting} open item(s) {TRIES} runs could not deliver; no run takes one again until "
           "`loop queue release <id>` hands it back (`loop queue list` names them)"] if waiting else []),
        f"- Person lane: {count('person', 'open')} open",
    ]


# ---------------------------------------------------------------------------- command line


def _line(item: dict) -> str:
    extra = []
    if item.get("customer"):
        extra.append("customer")
    if item.get("ref"):
        extra.append(f"ref {item['ref']}")
    if item.get("state") == "claimed":
        claim = item.get("claim") or {}
        extra.append(f"claimed by {claim.get('run_id') or 'a person'} until {claim.get('until')}")
    if item.get("branch"):
        extra.append(f"branch {item['branch']}")
    if waits(item):
        extra.append(f"waits for you: {item['tries']} runs did not deliver it; `loop queue release {item['id']}` "
                     "hands it back to the runs")
    tail = f" ({', '.join(extra)})" if extra else ""
    return (f"{item['id']}  {item.get('state', '?'):9}  {item['lane']:6}  {item['kind']:11}  {item['source']}: "
            f"{item['title']}{tail}")


def _not_claimed(workspace: Path, item_id: str) -> str:
    """Why `loop queue claim <id>` took nothing: the item is in the person lane (unattended), waits for a person
    (a run), is not open, or does not exist."""
    item = items(workspace).get(item_id)
    if item is None:
        return f"no queue item {item_id!r} in {LOG}"
    for_run = _unattended(workspace) or bool(_run(workspace, None))
    if item["lane"] == "person" and for_run:
        return (f"{item_id} is in the person lane ({item['kind']}): an unattended run never claims it; a person "
                "takes it")
    if item["state"] != "open":
        return f"{item_id} is {item['state']}: only an open item is claimed"
    if waits(item) and for_run:
        return (f"{item_id} waits for a person: {item['tries']} runs did not deliver it, and only a person hands it "
                f"back (`loop queue release {item_id}`)")
    return (f"nothing queued to claim with id {item_id}: it is a {item['lane']}-lane {item['kind']} item, so "
            f"--lane and --kinds must match it")


def _public(item: dict) -> dict:
    """The item as `--json` shows it: no file position, and no claim token (it is what proves a claim)."""
    out = {key: value for key, value in item.items() if key != "seq"}
    for key in ("claim", "expired_claim"):
        if isinstance(out.get(key), dict):
            out[key] = {k: v for k, v in out[key].items() if k != "token"}
    return out


def cli(workspace: Path, args) -> int:
    """`loop queue add | list | next | claim | release | deliver | close | drop | sync-tasks`."""
    command = args.queue_cmd
    as_json = getattr(args, "json", False)
    try:
        if command == "add":
            item, new = add(workspace, args.title, args.kind, args.source, ref=args.ref or "",
                            customer=bool(args.customer), detail=args.detail or "")
            if as_json:
                print(json.dumps({**_public(item), "new": new}, indent=2))
            elif new:
                print(f"added {item['id']} ({item['lane']} lane, {item['kind']})")
            else:
                print(f"{item['id']} is already queued for {item['source']} {item['ref']} ({item['state']}); "
                      "not added again")
            return 0
        if command == "list":
            state = items(workspace)
            wanted = STATES if args.all else LIVE
            rows = ordered(state, states=wanted, lane_name=args.lane)
            if as_json:
                print(json.dumps([_public(item) for item in rows], indent=2))
            elif not rows:
                print(f"Nothing queued in {LOG}.")
            for item in rows if not as_json else []:
                print(_line(item))
            return 0
        if command == "next":
            for_run = _unattended(workspace)
            item = peek(workspace, lane_name="agent" if for_run else args.lane, kinds=args.kinds or None,
                        for_run=for_run)
            if as_json:
                print(json.dumps(_public(item) if item else None, indent=2))
            else:
                print(_line(item) if item else "nothing queued")
            return 0 if item else 1
        if command == "claim":
            item = claim(workspace, kinds=args.kinds or None, item_id=args.id or "", lane_name=args.lane,
                         seconds=args.minutes * 60)
            if item is None:
                print(_not_claimed(workspace, args.id) if args.id else "nothing queued to claim", file=sys.stderr)
                return 1
            print(json.dumps(_public(item), indent=2) if as_json else f"claimed {_line(item)}")
            return 0
        if command == "release":
            print(f"released {_line(release(workspace, args.id))}")
            return 0
        if command == "deliver":
            print(f"delivered {_line(deliver(workspace, args.id, args.branch))}")
            return 0
        if command == "close":
            print(f"closed {_line(close(workspace, args.id, branch=args.branch or '', why=args.why or ''))}")
            return 0
        if command == "drop":
            print(f"dropped {_line(drop(workspace, args.id, args.why or ''))}")
            return 0
        if command == "sync-tasks":
            found = sync_tasks(workspace, write=not args.dry_run)
            for item, new in found:
                verb = "would add" if args.dry_run else ("added" if new else "already queued")
                print(f"{verb} {item['id']} ({item['lane']} lane, {item['kind']}): {item['title']}")
            if not found:
                print("No ready tasks in TASKS.yml.")
            return 0
    except QueueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2 if "refused in an unattended run" in str(exc) else 1
    print(f"unknown queue command: {command}", file=sys.stderr)
    return 2


def add_parser(sub) -> None:
    """The `queue` subcommands, shared by `loop queue` and `python scripts/intake.py`."""
    def ws(parser):
        parser.add_argument("--workspace", default=argparse.SUPPRESS)
        return parser

    queue_sub = sub.add_subparsers(dest="queue_cmd", required=True)
    obj = ws(queue_sub.add_parser("add", help="Queue one item; the same source and ref return the item already there."))
    obj.add_argument("title")
    obj.add_argument("--kind", required=True, choices=KINDS)
    obj.add_argument("--source", required=True, choices=SOURCES)
    obj.add_argument("--ref", default="", help="What it comes from: an issue, a task id, a check and key.")
    obj.add_argument("--customer", action="store_true", help="A person outside the team reported it.")
    obj.add_argument("--detail", default="")
    obj.add_argument("--json", action="store_true")
    obj = ws(queue_sub.add_parser("list", help="Open, claimed and delivered items in claim order (--all: every item)."))
    obj.add_argument("--lane", choices=LANES, default=None)
    obj.add_argument("--all", action="store_true")
    obj.add_argument("--json", action="store_true")
    obj = ws(queue_sub.add_parser("next", help="The item a claim would take next; changes nothing (exit 1: none)."))
    obj.add_argument("--lane", choices=LANES, default="agent")
    obj.add_argument("--kinds", nargs="+", choices=KINDS, default=None)
    obj.add_argument("--json", action="store_true")
    obj = ws(queue_sub.add_parser("claim", help="Take the next item, or one by id, for --minutes "
                                                "(agent lane only, unattended)."))
    obj.add_argument("id", nargs="?", default="")
    obj.add_argument("--lane", choices=LANES, default="agent")
    obj.add_argument("--kinds", nargs="+", choices=KINDS, default=None)
    obj.add_argument("--minutes", type=int, default=CLAIM_MINUTES)
    obj.add_argument("--json", action="store_true")
    ws(queue_sub.add_parser("release", help="Put a claimed item back (a run: only its own claim); a person also "
                                            "hands back an item that waits for one.")).add_argument("id")
    obj = ws(queue_sub.add_parser("deliver", help="Mark an item delivered on a branch; refused unattended."))
    obj.add_argument("id")
    obj.add_argument("--branch", required=True)
    obj = ws(queue_sub.add_parser("close", help="Close an item; refused unattended. A customer bug needs "
                                                "--branch or --why."))
    obj.add_argument("id")
    obj.add_argument("--branch", default="", help="Its delivered branch, or a branch merged into the default branch.")
    obj.add_argument("--why", default="")
    obj = ws(queue_sub.add_parser("drop", help="Drop an open item, saying why; refused unattended."))
    obj.add_argument("id")
    obj.add_argument("--why", required=True)
    obj = ws(queue_sub.add_parser("sync-tasks", help="Queue the ready TASKS.yml tasks (bug and chore: agent lane)."))
    obj.add_argument("--dry-run", action="store_true")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loop queue", description="The intake queue in .loop/queue.jsonl.")
    parser.add_argument("--workspace", default=None)
    add_parser(parser)
    args = parser.parse_args(argv)
    from workspace_utils import console_utf8, resolve_workspace

    console_utf8()
    return cli(resolve_workspace(getattr(args, "workspace", None)), args)


if __name__ == "__main__":
    raise SystemExit(main())
