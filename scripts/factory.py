#!/usr/bin/env python3
"""`loop factory report`, `hold` and `release <recipe>`: what Loop's own changes did to the product, and the HOLD.

Only product outcomes are counted (anti-goal 3), product changes first: Loop changes merged into the default
branch, reverts within 14 days, escaped bugs and USD per merged change; then checks, speed, waiting and runs by
stop reason. Everything is read from git, the run records (`.loop/runs/**/run.json`), the pending queue and the
corrections log, never from what an agent says about its own work.

Attribution needs no commit trailer (a trailer needs a commit hook, which would replace the project's own). At
delivery the runner records the branch's commits, base to head, their patch ids, and the whole branch's patch id
in run.json. A commit on the default branch maps to a run by sha (a fast-forward), then by a commit's patch id (a
rebase), then by the branch's patch id (a squash); a merge commit maps when any commit it brings in does, and
lands when it does. Patch ids count only for runs that delivered and for commits authored after the run started.
The default branch is found locally (origin/HEAD, init.defaultBranch, main, master), never over the network; when
run records carry commits and it cannot be read, every recipe counts as held, naming the cause.

A HOLD (FD3) stops a recipe's unattended jobs: a revert rate above 2% over the window, any safety event (a
delivery refused for tampering, or a push target that changed), or any escaped bug. It is evaluated by
`loop factory report` and `loop factory hold`, and by `loop run` for the job's recipe before a worktree exists.
It is written to `.loop/factory/HOLD.json`; `loop run` refuses the recipe (exit 3) until a person runs
`loop factory release <recipe>`, which is refused unattended. A released recipe holds again only on evidence newer
than its release. A HOLD never touches an attended command.
"""

from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import scheduled_run  # noqa: E402
import unattended  # noqa: E402
from degraded import note as _degraded_note  # noqa: E402 - loud fallbacks

RUNS = ".loop/runs"
HOLD_FILE = scheduled_run.HOLD_FILE
RELEASED_FILE = ".loop/factory/released.json"
SPEC = "plan/SCHEDULES.json"
WEEKS = 4
BRIEF_DAYS = 7
REVERT_DAYS = 14
MAX_REVERT_RATE = 0.02
REVERTS = re.compile(r"This reverts commit ([0-9a-f]{7,64})")
UNKNOWN = "unknown"
CLAUDE = "claude"  # the one tool whose sessions report their cost
MAX_WALK = 20000  # first-parent commits read per default-branch ref; dates are filtered after


class HoldError(ValueError):
    """HOLD.json exists and cannot be read: every recipe counts as held until a person looks."""


# ---------------------------------------------------------------------------- small helpers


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


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _say(text: str, *, err: bool = False) -> None:
    stream = sys.stderr if err else sys.stdout
    encoding = getattr(stream, "encoding", None) or "utf-8"
    print(text.encode(encoding, "replace").decode(encoding), file=stream, flush=True)


def _git(cwd: Path, *args: str, timeout: float = 120) -> subprocess.CompletedProcess:
    """The runner's git: never prompts, and follows no variable that points at another repository."""
    return scheduled_run._git(cwd, *args, timeout=timeout)  # noqa: SLF001 - one git helper for both


class _GitProblem(RuntimeError):
    """A git call the attribution needs failed or timed out: its inputs cannot be read, so they never read as
    nothing happened."""


def _verb(args: tuple[str, ...] | list[str]) -> str:
    """The git subcommand in `args`, past any `-c key=value` pairs."""
    words = list(args)
    while words[:1] == ["-c"]:
        words = words[2:]
    return words[0] if words else "?"


def _failed(args: tuple[str, ...] | list[str], code: int, err: str) -> str:
    tail = (str(err or "").strip().splitlines() or [""])[-1][:160]
    what = "timed out" if code == 124 else f"exited {code}"
    return f"`git {_verb(args)}` {what}" + (f" ({tail})" if tail else "")


def _git_checked(cwd: Path, *args: str, timeout: float = 120) -> str:
    """stdout of a git call that must work: a failure or a timeout raises _GitProblem, naming it."""
    done = _git(cwd, *args, timeout=timeout)
    if done.returncode != 0:
        raise _GitProblem(_failed(args, done.returncode, done.stderr))
    return done.stdout


def _git_bytes(cwd: Path, *args: str, data: bytes | None = None, strict: bool = False) -> bytes:
    """Raw bytes in and out, so a patch id is taken over the diff exactly as git wrote it. `strict` raises
    _GitProblem on a failure or a timeout instead of noting it and returning nothing."""
    try:
        done = subprocess.run(["git", "-C", str(cwd), *args], input=data, capture_output=True, check=False,
                              env=scheduled_run._git_env(), timeout=300)  # noqa: SLF001
    except (OSError, subprocess.TimeoutExpired) as exc:
        if strict:
            raise _GitProblem(_failed(args, 124 if isinstance(exc, subprocess.TimeoutExpired) else 1, str(exc))) \
                from exc
        _degraded_note("factory.git", exc)
        return b""
    if done.returncode != 0:
        if strict:
            raise _GitProblem(_failed(args, done.returncode, done.stderr.decode("utf-8", "replace")))
        return b""
    return done.stdout


# Patch ids must not depend on a person's diff config: the runner records them and the report recomputes them,
# maybe years and machines apart. Prefixes are pinned both ways (diff.noprefix would drop a/ and b/).
DIFF_CONFIG = ("-c", "diff.noprefix=false", "-c", "diff.mnemonicPrefix=false")
DIFF = ("--no-color", "--no-ext-diff", "--no-renames", "--src-prefix=a/", "--dst-prefix=b/")


def patch_ids(cwd: Path, *revs: str, strict: bool = False) -> dict[str, str]:
    """{commit sha: stable patch id} for the non-merge commits `revs` names (`git log` arguments)."""
    log = _git_bytes(cwd, *DIFF_CONFIG, "log", "-p", "--no-merges", "--pretty=medium", "--no-abbrev-commit",
                     "--no-decorate", "--no-show-signature", *DIFF, *revs, "--", strict=strict)
    if not log:
        return {}
    ids = {}
    out = _git_bytes(cwd, "patch-id", "--stable", data=log, strict=strict)
    for line in out.decode("ascii", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2:
            ids[parts[1]] = parts[0]
    return ids


def branch_patch_id(cwd: Path, base: str, head: str = "HEAD") -> str:
    """The stable patch id of the whole branch, `git diff <base> <head> | git patch-id --stable`, or ''."""
    diff = _git_bytes(cwd, *DIFF_CONFIG, "diff", *DIFF, base, head, "--")
    if not diff:
        return ""
    out = _git_bytes(cwd, "patch-id", "--stable", data=diff).decode("ascii", "replace").split()
    return out[0] if out else ""


def attribution(cwd: Path, base: str, head: str = "HEAD") -> dict:
    """What the runner records at delivery so a landed commit maps back to the run: the branch's commits from
    base to head, each commit's patch id, and the whole branch's patch id."""
    listed = _git(cwd, "rev-list", "--reverse", f"{base}..{head}")
    commits = [sha for sha in listed.stdout.split() if sha] if listed.returncode == 0 else []
    return {"commits": commits, "patch_id": branch_patch_id(cwd, base, head) if commits else "",
            "commit_patch_ids": patch_ids(cwd, f"{base}..{head}") if commits else {}}


# ---------------------------------------------------------------------------- the inputs


def home_of(workspace: Path | str) -> Path:
    return scheduled_run.home_workspace(Path(workspace))


def run_records(home: Path) -> list[dict]:
    """Every real run's run.json (dry runs left out), oldest folder first."""
    rows = []
    for path in sorted((home / RUNS).glob("*/*/run.json")):
        data = _read_json(path)
        if data and data.get("run_id") and not data.get("dry_run"):
            rows.append(data)
    return rows


def _spec_jobs(home: Path) -> tuple[list[dict], dict]:
    spec = _read_json(home / SPEC) or {}
    jobs = spec.get("jobs") if isinstance(spec.get("jobs"), list) else []
    defaults = spec.get("defaults") if isinstance(spec.get("defaults"), dict) else {}
    return [job for job in jobs if isinstance(job, dict) and job.get("id")], defaults


def _job_recipes(home: Path) -> dict[str, str]:
    """{job id: recipe} from the spec, for run records written before run.json carried the recipe."""
    jobs, _ = _spec_jobs(home)
    return {str(job.get("id")): str(job.get("recipe")) for job in jobs if isinstance(job.get("recipe"), str)}


def _job_tools(home: Path) -> dict[str, str]:
    """{job id: tool} from the spec (the job's, else the defaults', else claude), for run records written before
    run.json carried the tool."""
    jobs, defaults = _spec_jobs(home)
    fallback = defaults.get("tool") if isinstance(defaults.get("tool"), str) else CLAUDE
    return {str(job.get("id")): str(job.get("tool") if isinstance(job.get("tool"), str) else fallback)
            for job in jobs}


def recipe_of(run: dict, recipes: dict[str, str]) -> str:
    return str(run.get("recipe") or recipes.get(str(run.get("job"))) or UNKNOWN)


def corrections_of(home: Path) -> list[dict]:
    import corrections

    return [row for row in corrections.load(home) if isinstance(row, dict)]


def _repo(home: Path) -> Path | None:
    top = _git(home, "rev-parse", "--show-toplevel")
    return Path(top.stdout.strip()) if top.returncode == 0 and top.stdout.strip() else None


def default_branch(repo: Path) -> str | None:
    """The default branch, found locally only (the report and the brief never reach the network): origin/HEAD,
    else init.defaultBranch, else None (the caller tries main, then master)."""
    head = _git(repo, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD")
    if head.returncode == 124:
        raise _GitProblem(_failed(("symbolic-ref",), 124, head.stderr))
    if head.returncode == 0 and head.stdout.strip().startswith("origin/"):
        return head.stdout.strip()[len("origin/"):]
    init = _git(repo, "config", "--get", "init.defaultBranch")
    if init.returncode == 124:
        raise _GitProblem(_failed(("config",), 124, init.stderr))
    return (init.stdout.strip() or None) if init.returncode == 0 else None


def _default_refs(repo: Path) -> tuple[str, list[str], list[str]]:
    """(branch, refs, names tried): the default branch and the refs that hold it here, origin's copy and the local
    branch, either of which may be ahead. The resolved name is tried first, then main, then master, so a
    dangling origin/HEAD (a rename, then a prune) still finds the branch."""
    name = default_branch(repo)
    tried = list(dict.fromkeys(candidate for candidate in (name, "main", "master") if candidate))
    for candidate in tried:
        refs = []
        for ref in (f"refs/remotes/origin/{candidate}", f"refs/heads/{candidate}"):
            found = _git(repo, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
            if found.returncode == 124:
                raise _GitProblem(_failed(("rev-parse",), 124, found.stderr))
            if found.returncode == 0:
                refs.append(ref)
        if refs:
            return candidate, refs, tried
    return name or "", [], tried


LOG_FORMAT = "%x1e%H%x1f%P%x1f%ct%x1f%at%x1f%B"


def _log(repo: Path, *args: str) -> list[dict]:
    """Commits `git log` lists (newest first, at most MAX_WALK): sha, parents, committed (`at`), authored, body."""
    out = _git_checked(repo, "log", "--no-show-signature", f"--max-count={MAX_WALK}", f"--format={LOG_FORMAT}",
                       *args, "--", timeout=300)
    commits = []
    for chunk in out.split("\x1e"):
        parts = chunk.split("\x1f", 4)
        if len(parts) != 5 or not parts[0].strip():
            continue
        try:
            at = datetime.fromtimestamp(int(parts[2].strip()), timezone.utc)
            authored = datetime.fromtimestamp(int(parts[3].strip()), timezone.utc)
        except ValueError:
            continue
        commits.append({"sha": parts[0].strip(), "parents": parts[1].split(), "at": at, "authored": authored,
                        "body": parts[4]})
    return commits


class Attribution:
    """Commits that landed on the default branch since a moment, each mapped to the run that made it, if any.

    The walk is the first-parent line (`git log --first-parent`, at most MAX_WALK commits, dates filtered here, so
    one commit with a wrong clock cuts nothing off). A first-parent commit maps by sha (a fast-forward), then by a
    commit's patch id (a rebase), then by the branch's (a squash). A first-parent merge maps to a run when any
    commit it brings in (`F^1..F`) does, and those commits land when the merge does. Patch ids count only for
    runs that delivered, and only for commits authored on or after the run started.

    `problem` names why the default branch could not be read (no ref resolves, or a git call failed or timed
    out); the HOLD then treats its inputs as unreadable."""

    def __init__(self, repo: Path | None, runs: list[dict], since: datetime):
        self.repo, self.branch, self.problem = repo, "", ""
        self._tips: set[str] = set()
        self.notes: list[str] = []
        self.by_sha: dict[str, str] = {}
        self.by_commit_pid: dict[str, list[str]] = {}
        self.by_branch_pid: dict[str, list[str]] = {}
        self.started: dict[str, datetime] = {}
        for run in runs:
            rid = str(run["run_id"])
            for sha in run.get("commits") or []:
                self.by_sha.setdefault(str(sha).lower(), rid)
            started = _when(run.get("started_at"))
            if run.get("delivered") is not True or started is None:
                continue  # a run that never delivered cannot have landed as a copy
            self.started[rid] = started
            pids = run.get("commit_patch_ids") if isinstance(run.get("commit_patch_ids"), dict) else {}
            for pid in pids.values():
                if pid:
                    self.by_commit_pid.setdefault(str(pid), []).append(rid)
            if run.get("patch_id"):
                self.by_branch_pid.setdefault(str(run["patch_id"]), []).append(rid)
        self.commits: list[dict] = []  # landed in the window: {sha, parents, at (landing), authored, body, ...}
        self.mapped: dict[str, dict] = {}  # landed sha -> {run_id, how, at, first_parent}
        self._runs_of: dict[str, str] = {}
        self._listed: set[str] = set()
        if not (self.by_sha or self.by_commit_pid or self.by_branch_pid):
            return
        if repo is None:
            self.problem = ("the workspace's git repository could not be read (`git rev-parse --show-toplevel` "
                            "failed), so the run records' commits cannot be traced")
            return
        try:
            self.branch, refs, tried = _default_refs(repo)
            if not refs:
                self.problem = (f"no default-branch ref resolves (tried {', '.join(tried)} under refs/remotes/origin "
                                "and refs/heads): set origin/HEAD (`git remote set-head origin --auto`) or "
                                "init.defaultBranch")
                return
            for ref in refs:
                self._walk(ref, since)
        except _GitProblem as exc:
            self.problem = f"a git call failed while reading the default branch: {exc}"
            self.commits, self.mapped = [], {}

    # -------------------------------------------------------------------- the walk

    def _patch_ids(self, *revs: str) -> dict[str, str]:
        return patch_ids(self.repo, *revs, strict=True) if (self.by_commit_pid or self.by_branch_pid) else {}

    def _walk(self, ref: str, since: datetime) -> None:
        tip = _git_checked(self.repo, "rev-parse", "--verify", f"{ref}^{{commit}}").strip()
        if tip in self._tips:
            return  # origin's copy and the local branch at one commit: one walk
        self._tips.add(tip)
        chain = _log(self.repo, "--first-parent", tip)
        if len(chain) >= MAX_WALK:
            self.notes.append(f"the walk of {ref} stopped at {MAX_WALK} first-parent commits; older ones were not read")
        inside = [index for index, commit in enumerate(chain) if commit["at"] >= since]
        if not inside:
            return
        segment = chain[:inside[-1] + 1]
        oldest = segment[-1]
        bound = [f"^{oldest['parents'][0]}"] if oldest["parents"] else []
        graph = {commit["sha"]: commit for commit in segment}
        if any(len(commit["parents"]) > 1 for commit in segment):
            everything = _log(self.repo, tip, *bound)
            if len(everything) >= MAX_WALK:
                self.notes.append(f"the commits merged into {ref} in the window pass {MAX_WALK}; the rest were not "
                                  "read")
            graph.update({commit["sha"]: commit for commit in everything})
        pids = self._patch_ids(tip, *bound)
        seen: set[str] = set()  # the window's commits reachable from the line so far (oldest first)
        for commit in reversed(segment):
            brought = []
            stack = list(reversed(commit["parents"][1:]))
            while stack:
                sha = stack.pop()
                if sha in seen or sha not in graph:
                    continue
                seen.add(sha)
                brought.append(graph[sha])
                stack.extend(reversed(graph[sha]["parents"]))
            seen.add(commit["sha"])
            if commit["at"] < since:
                continue
            for item in brought:  # they land when the merge does
                hit = self._match(item, pids.get(item["sha"], ""))
                if hit:
                    self._map(item["sha"], hit, commit["at"], False)
                self._list({**item, "at": commit["at"], "first_parent": False})
            hit = self._match(commit, pids.get(commit["sha"], ""))
            if hit is None and brought:
                merged = next((self.mapped[item["sha"]]["run_id"] for item in brought if item["sha"] in self.mapped),
                              "")
                hit = (merged, "merge") if merged else None
            if hit:
                self._map(commit["sha"], hit, commit["at"], True)
            self._list({**commit, "first_parent": True})

    def _list(self, commit: dict) -> None:
        if commit["sha"] not in self._listed:
            self._listed.add(commit["sha"])
            self.commits.append(commit)

    def _map(self, sha: str, hit: tuple[str, str], at: datetime, first_parent: bool) -> None:
        known = self.mapped.get(sha)
        if known is None or (first_parent, -at.timestamp()) > (known["first_parent"], -known["at"].timestamp()):
            self.mapped[sha] = {"run_id": hit[0], "how": hit[1], "at": at, "first_parent": first_parent}

    def _by_pid(self, table: dict[str, list[str]], pid: str, authored: datetime | None) -> str:
        """The first delivered run with this patch id that started on or before the commit was authored."""
        if not pid or authored is None:
            return ""
        return next((rid for rid in table.get(pid, []) if self.started.get(rid) and authored >= self.started[rid]), "")

    def _match(self, commit: dict, pid: str) -> tuple[str, str] | None:
        """By sha (a fast-forward, or the run's own commit brought in by a merge), then a commit's patch id (a
        rebase), then the whole branch's (a squash)."""
        sha = commit["sha"]
        if sha in self.by_sha:
            return self.by_sha[sha], "sha"
        rid = self._by_pid(self.by_commit_pid, pid, commit.get("authored"))
        if rid:
            return rid, "rebase"
        rid = self._by_pid(self.by_branch_pid, pid, commit.get("authored"))
        return (rid, "squash") if rid else None

    # -------------------------------------------------------------------- lookups

    def landings(self) -> dict[str, dict]:
        """{run id: {commit, how, at}}: when each run reached the default branch. That is the earliest of its
        commits on the first-parent line (a fast-forward, a rebase or squash commit, or the merge commit that
        brought it in), so a run merged with a merge commit lands at the merge, not when its commits were made."""
        first: dict[str, dict] = {}
        for sha, hit in sorted(self.mapped.items(), key=lambda item: (item[1]["at"], not item[1]["first_parent"])):
            first.setdefault(hit["run_id"], {"commit": sha, "how": hit["how"], "at": hit["at"]})
        return first

    def landed(self, prefix: str) -> tuple[str, dict] | None:
        """The mapped default-branch commit a (possibly short) sha names."""
        prefix = prefix.lower()
        return next(((sha, hit) for sha, hit in self.mapped.items() if sha.startswith(prefix)), None)

    def full(self, prefix: str) -> str:
        """The full sha a (possibly short) sha names among landed and run commits, else the prefix itself."""
        prefix = prefix.lower()
        hit = self.landed(prefix)
        return hit[0] if hit else next((sha for sha in self.by_sha if sha.startswith(prefix)), prefix)

    def run_of(self, sha: str) -> str:
        """The run a commit came from: a landed commit (a merge that brought the run in included), a run's own
        commit, or any commit in the repository whose patch id a delivered run recorded and that was authored
        after the run started (so an escaped bug's or a revert's sha maps however the change landed). '' when
        none. Raises _GitProblem when git cannot answer."""
        sha = str(sha or "").strip().lower()
        if not re.fullmatch(r"[0-9a-f]{7,64}", sha):
            return ""
        if sha not in self._runs_of:
            hit = self.landed(sha)
            own = (rid for full, rid in self.by_sha.items() if full.startswith(sha))
            rid = hit[1]["run_id"] if hit else next(own, "")
            if not rid and self.repo is not None and (self.by_commit_pid or self.by_branch_pid):
                rid = self._copied(sha)
            self._runs_of[sha] = rid
        return self._runs_of[sha]

    def _copied(self, sha: str) -> str:
        found = _git(self.repo, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}")
        if found.returncode == 124:
            raise _GitProblem(_failed(("rev-parse",), 124, found.stderr))
        full = found.stdout.strip()
        if found.returncode != 0 or not full:
            return ""
        stamp = _git_checked(self.repo, "log", "-1", "--no-show-signature", "--format=%at", full).strip()
        try:
            authored = datetime.fromtimestamp(int(stamp), timezone.utc)
        except ValueError:
            return ""
        pid = patch_ids(self.repo, "-1", full, strict=True).get(full, "")
        return self._by_pid(self.by_commit_pid, pid, authored) or self._by_pid(self.by_branch_pid, pid, authored)


# ---------------------------------------------------------------------------- what landed, and the evidence


def evidence(home: Path, since: datetime, *, escaped: bool = True) -> dict:
    """Merged Loop changes, reverts within 14 days, safety events and escaped bugs since `since`, per run.

    A revert is a landed commit whose message says `This reverts commit <sha>` for a commit that maps to a run
    (looked up as run_of does), within 14 days of that run's landing; a revert that is itself the same run's
    commit (an agent undoing its own step on the branch) is not one. Escaped bugs count once per run, at the
    earliest correction that named it. `problem` is set when the default branch could not be read."""
    runs = run_records(home)
    recipes = _job_recipes(home)
    by_id = {str(run["run_id"]): run for run in runs}
    with_commits = [run for run in runs if run.get("commits") or run.get("patch_id")]
    attr = Attribution(_repo(home) if with_commits else None, with_commits, since)

    first = attr.landings()
    merged = [{"run_id": rid, "recipe": recipe_of(by_id.get(rid, {}), recipes), **hit}
              for rid, hit in first.items() if hit["at"] >= since]
    in_window = {row["run_id"] for row in merged}

    reverts: dict[str, dict] = {}
    bugs: dict[str, dict] = {}
    problem = attr.problem
    try:
        for commit in sorted(attr.commits, key=lambda item: item["at"]):  # oldest first: a run's first revert counts
            for target in REVERTS.findall(commit["body"]):
                rid = attr.run_of(target)
                if not rid or rid not in in_window or rid in reverts:
                    continue
                if attr.mapped.get(commit["sha"], {}).get("run_id") == rid:
                    continue  # the run reverting its own commit: no landed change was undone
                days = (commit["at"] - first[rid]["at"]).total_seconds() / 86400  # from when the run landed
                if 0 <= days <= REVERT_DAYS:
                    reverts[rid] = {"run_id": rid, "recipe": recipe_of(by_id.get(rid, {}), recipes),
                                    "commit": attr.full(target), "revert": commit["sha"], "at": commit["at"],
                                    "days": round(days, 2)}
        for row in corrections_of(home) if escaped and not problem else []:
            at = _when(row.get("at"))
            sha = str(row.get("escaped") or "").strip()
            if not sha or at is None:
                continue
            rid = attr.run_of(sha)
            if not rid:
                continue
            known = bugs.get(rid)
            if known is None or at < known["at"]:
                bugs[rid] = {"id": str(row.get("id") or ""), "run_id": rid,
                             "recipe": recipe_of(by_id.get(rid, {}), recipes), "sha": sha,
                             "class": str(row.get("class") or ""), "at": at, "records": (known or {}).get("records", 0)}
            bugs[rid]["records"] += 1
    except _GitProblem as exc:
        problem = problem or f"a git call failed while tracing reverts and escaped bugs: {exc}"

    safety = []
    for run in runs:
        reasons = [str(reason) for reason in run.get("safety") or [] if str(reason).strip()]
        at = _when(run.get("ended_at")) or _when(run.get("started_at"))
        if reasons and at is not None and at >= since:
            safety.append({"run_id": str(run["run_id"]), "recipe": recipe_of(run, recipes), "reasons": reasons,
                           "at": at})

    return {"branch": attr.branch, "runs": runs, "recipes": recipes, "tools": _job_tools(home), "merged": merged,
            "reverts": list(reverts.values()), "safety": safety,
            "escaped": [bug for bug in bugs.values() if bug["at"] >= since], "problem": problem,
            "notes": list(attr.notes)}


def _rate(reverted: int, merged: int) -> float | None:
    return reverted / merged if merged else None


def _cost_unknown(run: dict, tools: dict[str, str]) -> bool:
    """A run whose spend is not all counted: a session killed before it reported (usd_unknown), or a tool other
    than claude, whose sessions report no cost at all."""
    tool = run.get("tool") if isinstance(run.get("tool"), str) else tools.get(str(run.get("job")), CLAUDE)
    return run.get("usd_unknown") is True or tool != CLAUDE


def _per_recipe(found: dict, window_runs: list[dict]) -> dict[str, dict]:
    table: dict[str, dict] = {}

    def row(recipe: str) -> dict:
        return table.setdefault(recipe, {"merged": 0, "reverted": 0, "escaped": 0, "safety": 0, "runs": 0, "usd": 0.0,
                                         "usd_partial": 0})

    for item in found["merged"]:
        row(item["recipe"])["merged"] += 1
    for item in found["reverts"]:
        row(item["recipe"])["reverted"] += 1
    for item in found["escaped"]:
        row(item["recipe"])["escaped"] += 1
    for item in found["safety"]:
        row(item["recipe"])["safety"] += 1
    for run in window_runs:
        entry = row(recipe_of(run, found["recipes"]))
        entry["runs"] += 1
        entry["usd"] += float(run["usd"]) if isinstance(run.get("usd"), (int, float)) else 0.0
        entry["usd_partial"] += 1 if _cost_unknown(run, found.get("tools") or {}) else 0
    for entry in table.values():
        entry["usd"] = round(entry["usd"], 4)
        entry["revert_rate"] = _rate(entry["reverted"], entry["merged"])
        entry["usd_per_merged"] = round(entry["usd"] / entry["merged"], 4) if entry["merged"] else None
    return dict(sorted(table.items()))


# ---------------------------------------------------------------------------- HOLD


def read_holds(home: Path) -> dict[str, dict]:
    path = home / HOLD_FILE
    if not path.exists():
        return {}
    data = _read_json(path)
    if data is None or not all(isinstance(entry, dict) for entry in data.values()):
        raise HoldError(f"{HOLD_FILE} is unreadable")
    return data


class EvidenceError(HoldError):
    """The HOLD's inputs cannot be read: run records carry commits, but the default branch cannot be traced (no
    ref resolves, or a git call failed or timed out). Every recipe counts as held, as for an unreadable HOLD."""


def release_times(home: Path, now: datetime) -> tuple[dict[str, datetime], list[str]]:
    """({recipe: last release}, why some were ignored). A release time later than now is ignored: written by
    hand or by a skewed clock, it would hide every piece of evidence until then. Now is the later of the
    evaluation's clock and this machine's, so a release a person made is never later than now."""
    data = _read_json(home / RELEASED_FILE) or {}
    times, ignored = {}, []
    now = max(now, _now())
    for recipe, value in data.items():
        moment = _when(value)
        if moment is None:
            continue
        if moment > now:
            ignored.append(f"the release of {recipe} at {value} is later than now ({_iso(now)}), so it is ignored")
            continue
        times[recipe] = moment
    return times, ignored


def _released(home: Path, now: datetime | None = None) -> dict[str, datetime]:
    times, ignored = release_times(home, now or _now())
    for why in ignored:
        _degraded_note("factory.released", ValueError(why))
    return times


def _unreadable(found: dict) -> None:
    if found.get("problem"):
        raise EvidenceError(f"the factory evidence could not be read: {found['problem']}")


def trips(found: dict, recipe: str, released: datetime | None = None) -> tuple[list[str], list[str]]:
    """(reasons, evidence) that put `recipe` on HOLD; nothing older than its last release counts as new."""
    def new(item: dict) -> bool:
        return released is None or item["at"] > released

    reasons: list[str] = []
    proof: list[str] = []
    merged = sum(1 for item in found["merged"] if item["recipe"] == recipe)
    reverts = [item for item in found["reverts"] if item["recipe"] == recipe]
    rate = _rate(len(reverts), merged)
    if rate is not None and rate > MAX_REVERT_RATE and any(new(item) for item in reverts):
        reasons.append(f"revert rate {rate:.1%} ({len(reverts)} of {merged} merged Loop changes reverted within "
                       f"{REVERT_DAYS} days) is above {MAX_REVERT_RATE:.0%}")
        proof += [f"commit {item['revert'][:12]} reverts {item['commit'][:12]} from run {item['run_id']}"
                  for item in reverts]
    safety = [item for item in found["safety"] if item["recipe"] == recipe and new(item)]
    if safety:
        reasons.append(f"{len(safety)} run(s) with a safety event")
        proof += [f"run {item['run_id']}: {reason}" for item in safety for reason in item["reasons"]]
    bugs = [item for item in found["escaped"] if item["recipe"] == recipe and new(item)]
    if bugs:
        reasons.append(f"{len(bugs)} escaped bug(s) traced to Loop changes")
        proof += [f"correction {item['id']}: escaped in {item['sha'][:12]} from run {item['run_id']}" for item in bugs]
    return reasons, proof


def _emit(home: Path, kind: str, payload: dict, key: str) -> None:
    try:
        import event_store

        event_store.append(home, kind, payload, idempotency_key=key)
    except Exception as exc:  # noqa: BLE001 - the HOLD file is the record; a missing event is a note
        _degraded_note(f"factory.{kind}", exc)


def evaluate(workspace: Path | str, *, weeks: int = WEEKS, now: datetime | None = None,
             recipe: str | None = None, found: dict | None = None) -> dict[str, dict]:
    """Every HOLD after this evaluation: a recipe that trips is written to HOLD.json with factory.hold. A recipe
    already held stays as it is until a person releases it."""
    home = home_of(workspace)
    now = now or _now()
    holds = read_holds(home)
    found = found or evidence(home, now - timedelta(weeks=weeks))
    _unreadable(found)
    released = _released(home, now)
    names = [recipe] if recipe else sorted({item["recipe"] for key in ("merged", "safety", "escaped")
                                            for item in found[key]})
    for name in names:
        if name in holds:
            continue
        reasons, proof = trips(found, name, released.get(name))
        if not reasons:
            continue
        holds[name] = {"since": _iso(now), "reasons": reasons, "evidence": proof}
        scheduled_run._write_json(home / HOLD_FILE, holds)  # noqa: SLF001 - the runner's atomic write
        _emit(home, "factory.hold", {"recipe": name, "since": holds[name]["since"], "reasons": len(reasons),
                                     "evidence": len(proof)}, f"factory:hold:{name}:{holds[name]['since']}")
    return holds


def hold_refusal(workspace: Path | str, job: dict, *, now: datetime | None = None) -> str:
    """Why `loop run` refuses this job's recipe, or ''. Fails closed: a HOLD file or an evaluation that cannot
    be read holds the recipe until a person looks."""
    recipe = str(job.get("recipe") or "")
    try:
        holds = evaluate(workspace, now=now, recipe=recipe)
    except EvidenceError as exc:
        return f"{exc}, so recipe {recipe} counts as held: fix the cause, then `loop factory report` reads it again"
    except HoldError as exc:
        return f"{exc}, so recipe {recipe} counts as held: fix or remove it after a look"
    except Exception as exc:  # noqa: BLE001 - an evaluation that fails holds, it never waves a run through
        _degraded_note("factory.hold_refusal", exc)
        return (f"the factory HOLD for recipe {recipe} could not be evaluated ({type(exc).__name__}: {exc}), so it "
                "counts as held: `loop factory report` shows the inputs")
    entry = holds.get(recipe)
    if not entry:
        return ""
    return (f"recipe {recipe} is on HOLD since {entry.get('since')}: {'; '.join(map(str, entry.get('reasons') or []))}. "
            f"Read `loop factory report`, then `loop factory release {recipe}` (a person, attended)")


def release(workspace: Path | str, recipe: str, *, now: datetime | None = None) -> tuple[int, str]:
    """A person's release of one recipe: refused unattended. The recipe is evaluated first, so evidence the next
    `loop run` would have held it on is covered too; it holds again only on evidence newer than the release."""
    refused = unattended.refusal(workspace, f"loop factory release {recipe}")
    if refused:
        return 2, refused
    home = home_of(workspace)
    now = now or _now()
    try:
        holds = evaluate(home, now=now, recipe=recipe)
    except EvidenceError as exc:
        return 2, f"{exc}: nothing released, since every recipe stays held until the cause is fixed"
    except HoldError as exc:
        return 2, f"{exc}: look at it and fix or remove it by hand"
    if recipe not in holds:
        return 0, f"recipe {recipe} is not on HOLD; nothing released"
    moment = _iso(now)
    holds.pop(recipe)
    scheduled_run._write_json(home / HOLD_FILE, holds)  # noqa: SLF001
    released = _read_json(home / RELEASED_FILE) or {}
    released[recipe] = moment
    scheduled_run._write_json(home / RELEASED_FILE, released)  # noqa: SLF001
    _emit(home, "factory.released", {"recipe": recipe, "released_at": moment}, f"factory:released:{recipe}:{moment}")
    return 0, (f"released {recipe}: its unattended jobs run again, and it holds again only on evidence newer than "
               f"{moment}")


# ---------------------------------------------------------------------------- the rest of the report


def _registry(text: str | None, where: str) -> dict[str, dict]:
    """{check id: entry} from a registry's text; an unreadable or missing one has no checks."""
    import checks

    if text is None:
        return {}
    try:
        registry = checks.parse(text, where)
    except checks.CheckError as exc:
        _degraded_note("factory.checks", exc)
        return {}
    return {str(c["id"]): c for c in registry["checks"] if isinstance(c, dict) and c.get("id")}


def _checks(home: Path, since: datetime) -> dict:
    """Checks added and accepted since `since`, and baseline keys then and now: the registry as committed at the
    window's start against the registry in the workspace (checks.py reads both)."""
    import checks

    path = home / checks.REGISTRY
    try:
        now_checks = _registry(path.read_text(encoding="utf-8") if path.is_file() else None, checks.REGISTRY)
    except OSError as exc:
        _degraded_note("factory.checks", exc)
        now_checks = {}
    rev = ""
    if _repo(home) is not None:
        rev = _git(home, "rev-list", "-1", f"--before={since.astimezone(timezone.utc):%Y-%m-%d %H:%M:%S} +0000",
                   "HEAD").stdout.strip()
    then_checks: dict[str, dict] = {}
    if rev:
        shown = _git(home, "show", f"{rev}:./{checks.REGISTRY}")
        then_checks = _registry(shown.stdout if shown.returncode == 0 else None, f"{checks.REGISTRY} at {rev[:12]}")
    return {"added": sorted(set(now_checks) - set(then_checks)),
            "accepted": sorted(cid for cid, check in now_checks.items() if check.get("status") == "accepted"
                               and (then_checks.get(cid) or {}).get("status") != "accepted"),
            "proposed": sorted(cid for cid, check in now_checks.items() if check.get("status") != "accepted"),
            "baseline_before": sum(len(checks.head_baseline(home, check, rev) or []) for check in then_checks.values())
            if rev else 0,
            "baseline_now": sum(len(checks.baseline_keys(home, check)) for check in now_checks.values())}


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 2) if values else None


def _approvals(home: Path, since: datetime, now: datetime) -> dict:
    """How long parked actions waited for a person: until approved or rejected; still waiting now; or, expired,
    until their expiry."""
    import pending_writes

    waits = []
    for record in pending_writes.list_actions(home):
        created = _when(record.get("created_at"))
        if created is None or created < since:
            continue
        end = _when(record.get("approved_at")) or _when(record.get("rejected_at"))
        if end is None:
            status = record.get("status")
            end = now if status == "proposed" else _when(record.get("expires_at")) if status == "expired" else None
        if end is not None:
            waits.append(max((end - created).total_seconds() / 3600, 0.0))
    return {"count": len(waits), "median_hours": _median(waits), "max_hours": round(max(waits), 2) if waits else None}


def collect(workspace: Path | str, *, weeks: int = WEEKS, now: datetime | None = None) -> dict:
    """The whole report as data: `--json` prints it, the text report and HOLD read it."""
    home = home_of(workspace)
    now = now or _now()
    since = now - timedelta(weeks=weeks)
    found = evidence(home, since)
    window = [run for run in found["runs"] if (_when(run.get("started_at")) or now) >= since]
    greens = [(green - start).total_seconds() / 60 for run in window
              if (green := _when(run.get("green_at"))) and (start := _when(run.get("started_at")))]
    recipes = _per_recipe(found, window)
    merged, reverted = len(found["merged"]), len(found["reverts"])
    usd = round(sum(row["usd"] for row in recipes.values()), 4)
    return {
        "window": {"weeks": weeks, "since": _iso(since), "until": _iso(now)},
        "default_branch": found["branch"],
        "total": {"merged": merged, "reverted": reverted, "revert_rate": _rate(reverted, merged),
                  "escaped": len(found["escaped"]), "safety": len(found["safety"]), "runs": len(window), "usd": usd,
                  "usd_per_merged": round(usd / merged, 4) if merged else None,
                  "usd_partial": sum(row["usd_partial"] for row in recipes.values())},
        "recipes": recipes,
        "merged": found["merged"], "reverts": found["reverts"], "escaped": found["escaped"], "safety": found["safety"],
        "problem": found.get("problem") or "", "notes": list(found.get("notes") or []),
        "ignored_releases": release_times(home, now)[1],
        "checks": _checks(home, since),
        "time_to_green_minutes": {"median": _median(greens), "runs": len(greens)},
        "approvals": _approvals(home, since, now),
        "stops": dict(sorted(Counter(str(run.get("stop") or "unknown") for run in window).items())),
        "_found": found,
    }


def _jsonable(value: object) -> object:
    if isinstance(value, datetime):
        return _iso(value)
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items() if not str(key).startswith("_")}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    return value


def _pct(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1%}"


def _usd(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.2f}"


def _split(recipes: dict[str, dict], key: str) -> str:
    parts = [f"{name} {row[key]}" for name, row in recipes.items() if row.get(key)]
    return f" ({', '.join(parts)})" if parts else ""


def report_lines(data: dict, holds: dict[str, dict]) -> list[str]:
    total, recipes, checks = data["total"], data["recipes"], data["checks"]
    window = data["window"]
    rates = [f"{name} {row['reverted']} of {row['merged']} ({_pct(row['revert_rate'])})"
             for name, row in recipes.items() if row["merged"]]
    costs = [f"{name} {_least(row)}{_usd(row['usd_per_merged'])}" for name, row in recipes.items() if row["merged"]]
    ttg, waits = data["time_to_green_minutes"], data["approvals"]
    delta = checks["baseline_now"] - checks["baseline_before"]
    return [
        f"# Loop factory: the last {window['weeks']} week(s), {window['since'][:10]} to {window['until'][:10]}", "",
        "## Product changes", "",
        (f"- Loop changes merged into {data['default_branch'] or 'the default branch'}: {total['merged']}"
         f"{_split(recipes, 'merged')}"),
        f"- Reverted within {REVERT_DAYS} days: {total['reverted']} of {total['merged']} ({_pct(total['revert_rate'])})"
        + (f"; {', '.join(rates)}" if rates else ""),
        *(f"  - {item['revert'][:12]} reverts {item['commit'][:12]} (run {item['run_id']}, {item['days']} days)"
          for item in data["reverts"]),
        f"- Escaped bugs: {total['escaped']}{_split(recipes, 'escaped')}",
        *(f"  - {item['id']}: {item['class'] or 'no class'}, escaped in {item['sha'][:12]} (run {item['run_id']})"
          for item in data["escaped"]),
        (f"- USD per merged change: {_least(total)}{_usd(total['usd_per_merged'])} ({_least(total)}"
         f"{total['usd']:.2f} USD over {total['runs']} runs"
         + (f"; {total['usd_partial']} of them with a cost not reported: a session killed before it reported, or a "
            "tool other than claude" if total.get("usd_partial") else "") + ")")
        + (f"; {', '.join(costs)}" if costs else ""),
        *(f"- Note: {note}" for note in data.get("notes") or []),
        "", "## HOLD", "",
        *([f"- every recipe counts as held: {data['problem']}"] if data.get("problem") else []),
        *([(f"- {name} since {entry.get('since')}: {'; '.join(map(str, entry.get('reasons') or []))}. "
            f"`loop factory release {name}` after a look") for name, entry in sorted(holds.items())]
          or ([] if data.get("problem") else ["- none"])),
        *(f"- Ignored: {why}" for why in data.get("ignored_releases") or []),
        f"- Safety events: {total['safety']}{_split(recipes, 'safety')}",
        *(f"  - run {item['run_id']}: {reason}" for item in data["safety"] for reason in item["reasons"]),
        "", "## Checks", "",
        f"- Added: {len(checks['added'])}{_named(checks['added'])}",
        f"- Accepted: {len(checks['accepted'])}{_named(checks['accepted'])}",
        f"- Baseline keys: {checks['baseline_before']} -> {checks['baseline_now']} ({delta:+d})",
        "", "## Speed and waiting", "",
        (f"- Median minutes from run start to a green `loop test`: "
         f"{'n/a' if ttg['median'] is None else ttg['median']} ({ttg['runs']} runs)"),
        (f"- Parked approvals: {waits['count']}, median wait {_hours(waits['median_hours'])}, "
         f"longest {_hours(waits['max_hours'])}"),
        "", "## Runs by stop reason", "",
        *([f"- {stop}: {count}" for stop, count in data["stops"].items()] or ["- no runs"]),
    ]


def _least(row: dict) -> str:
    return "at least " if row.get("usd_partial") else ""


def _hours(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.1f} h"


def _named(items: list[str]) -> str:
    return f" ({', '.join(items)})" if items else ""


def hold_lines(holds: dict[str, dict]) -> list[str]:
    if not holds:
        return ["No recipe is on HOLD."]
    lines = []
    for name, entry in sorted(holds.items()):
        lines += [f"HOLD: {name} since {entry.get('since')}",
                  *(f"- {reason}" for reason in entry.get("reasons") or []),
                  *(f"  - {item}" for item in entry.get("evidence") or []),
                  f"  release, attended: `loop factory release {name}`"]
    return lines


# ---------------------------------------------------------------------------- the morning brief


def uncovered_classes(home: Path) -> list[tuple[str, int]]:
    """Correction classes seen twice or more that no check in plan/CHECKS.json names (corrections.py decides)."""
    import corrections

    return corrections.uncovered(home)


def brief_lines(workspace: Path | str, now: datetime | None = None) -> list[str]:
    """The morning brief's Factory section, product first, or [] when there is nothing to show."""
    import checks
    import corrections
    import pending_writes

    home = home_of(workspace)
    now = now or _now()
    week = now - timedelta(days=BRIEF_DAYS)
    # a revert made this week may undo a change that landed up to REVERT_DAYS before it
    found = evidence(home, week - timedelta(days=REVERT_DAYS), escaped=False)
    landed = [item for item in found["merged"] if item["at"] >= week]
    undone = [item for item in found["reverts"] if item["at"] >= week]
    held = [f"every recipe counts as held: the factory evidence could not be read: {found['problem']}"] \
        if found.get("problem") else []
    try:
        holds = read_holds(home)
        held += [f"{name} since {str(entry.get('since'))[:10]} (`loop factory release {name}`)"
                 for name, entry in sorted(holds.items())]
    except HoldError as exc:
        held += [f"{exc}: every recipe counts as held"]
    waiting = [record for record in pending_writes.list_actions(home, status="proposed")
               if record.get("action") == checks.ACTION]
    classes = uncovered_classes(home)
    if not (landed or undone or held or waiting or classes):
        return []
    merged = Counter(item["recipe"] for item in landed)
    reverted = [f"run {item['run_id']}" for item in undone]
    return [
        "## Factory", "",
        (f"- Loop changes merged in the last {BRIEF_DAYS} days: {len(landed)}"
         f"{_named([f'{name} {count}' for name, count in sorted(merged.items())])}"),
        f"- Reverted within {REVERT_DAYS} days: {len(undone)}{_named(reverted)}",  # reverts made this week
        f"- HOLD: {'; '.join(held) if held else 'none'}",
        f"- Checks waiting for acceptance: {len(waiting)}",
        *(f"  - check {record.get('subject')}: `loop pending approve {record['id']}`" for record in waiting),
        "- Classes seen twice with no check: "
        + (", ".join(f"{name} ({count})" for name, count in classes) + f": propose one ({corrections.LADDER})"
           if classes else "none"),
    ]


# ---------------------------------------------------------------------------- command line


def cli(workspace: Path | str, args: argparse.Namespace) -> int:
    """`loop factory report [--weeks N] [--json] | hold | release <recipe>` (args: factory_cmd, weeks, json,
    recipe)."""
    command = getattr(args, "factory_cmd", None) or "report"
    weeks = getattr(args, "weeks", None)
    weeks = WEEKS if weeks is None else weeks
    if command == "release":
        recipe = str(getattr(args, "recipe", "") or "").strip()
        if not recipe:
            _say("loop factory release needs a recipe", err=True)
            return 2
        code, message = release(workspace, recipe)
        _say(message, err=code != 0)
        return code
    if command not in ("report", "hold"):
        _say(f"loop factory: unknown command {command!r} (report, hold, release <recipe>)", err=True)
        return 2
    if not isinstance(weeks, int) or weeks < 1:
        _say("--weeks must be a whole number of at least 1", err=True)
        return 2
    now = _now()
    data = collect(workspace, weeks=weeks, now=now)
    try:
        holds = evaluate(workspace, weeks=weeks, now=now, found=data["_found"])
    except EvidenceError as exc:
        _say(f"{exc}: every recipe counts as held until it is fixed", err=True)
        return 2
    except HoldError as exc:
        _say(f"{exc}: every recipe counts as held until a person looks", err=True)
        return 2
    if getattr(args, "json", False):
        _say(json.dumps(_jsonable({**data, "holds": holds} if command == "report" else {"holds": holds}), indent=2))
        return 0
    for line in report_lines(data, holds) if command == "report" else hold_lines(holds):
        _say(line)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="loop factory", description="What Loop's own changes did to the product.")
    parser.add_argument("--workspace", default=None)
    sub = parser.add_subparsers(dest="factory_cmd", required=True)
    report = sub.add_parser("report", help="product changes first, then checks, speed, waiting and stops")
    report.add_argument("--weeks", type=int, default=WEEKS)
    report.add_argument("--json", action="store_true")
    hold = sub.add_parser("hold", help="evaluate and list the recipes on HOLD")
    hold.add_argument("--weeks", type=int, default=WEEKS)
    hold.add_argument("--json", action="store_true")
    sub.add_parser("release", help="a person's release of one recipe (refused unattended)").add_argument("recipe")
    args = parser.parse_args(argv)
    from workspace_utils import resolve_workspace

    return cli(resolve_workspace(args.workspace), args)


if __name__ == "__main__":
    raise SystemExit(main())
